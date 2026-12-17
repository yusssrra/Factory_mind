"""Export work orders to the plant's CMMS / ERP.

CMMS_PROVIDER:
  maximo  - IBM Maximo Manage OSLC REST: POST {CMMS_URL}/maximo/api/os/mxapiwodetail (apikey header).
            Status updates via PATCH on the returned resource href (x-method-override: PATCH).
  sap_pm  - SAP S/4HANA Maintenance Order OData API (API_MAINTENANCEORDER): fetch X-CSRF-Token, then
            POST {CMMS_URL}/sap/opu/odata/sap/API_MAINTENANCEORDER/MaintenanceOrder (basic auth).
  webhook - POST the FactoryMind work-order JSON to CMMS_URL (for middleware such as n8n, MuleSoft, Power Automate).
Exports run when a work order is approved (create) and when it is completed (status/confirmation text).
Failures never block the maintenance workflow; they are logged and visible in /api/integrations/status.
"""
from __future__ import annotations

import json
import logging
from collections import deque

import httpx
from sqlmodel import Session

from app.config import settings
from app.db.models import Asset, WorkOrder

log = logging.getLogger(__name__)
_transport: httpx.BaseTransport | None = None
history: deque = deque(maxlen=50)

PRIORITY = {"urgent": "1", "high": "2", "medium": "3", "low": "4"}
MAXIMO_STATUS = {"approved": "APPR", "in_progress": "INPRG", "done": "COMP", "verified": "CLOSE", "cancelled": "CAN"}


def set_transport(t: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = t


def _client(**kw) -> httpx.Client:
    return httpx.Client(transport=_transport, timeout=20, **kw) if _transport else httpx.Client(timeout=20, **kw)


def _payload(wo: WorkOrder, asset: Asset | None) -> dict:
    return {"id": wo.id, "asset_id": wo.asset_id, "asset_name": asset.name if asset else "", "title": wo.title,
            "description": wo.description, "probable_cause": wo.probable_cause, "steps": wo.steps, "priority": wo.priority,
            "status": wo.status, "type": wo.wo_type, "due_date": wo.due_date, "assigned_to": wo.assigned_to,
            "permit_no": wo.permit_no, "resolution_notes": wo.resolution_notes, "parts_used": json.loads(wo.parts_used or "[]")}


def _maximo(wo: WorkOrder, asset: Asset | None) -> str:
    headers = {"apikey": settings.cmms_api_key, "Content-Type": "application/json", "properties": "wonum,href"}
    with _client() as c:
        if not wo.external_id:
            body = {"description": wo.title[:100], "description_longdescription": f"{wo.description}\n{wo.probable_cause}\n{wo.steps}",
                    "assetnum": wo.asset_id, "siteid": settings.cmms_plant, "wopriority": int(PRIORITY.get(wo.priority, "3")),
                    "worktype": {"preventive": "PM", "predictive": "PDM"}.get(wo.wo_type, "CM"), "status": MAXIMO_STATUS.get(wo.status, "WAPPR")}
            r = c.post(f"{settings.cmms_url.rstrip('/')}/maximo/api/os/mxapiwodetail", headers=headers, json=body)
            r.raise_for_status()
            data = r.json()
            return data.get("href") or data.get("wonum", "")
        r = c.post(wo.external_id, headers={**headers, "x-method-override": "PATCH", "patchtype": "MERGE"},
                   json={"status": MAXIMO_STATUS.get(wo.status, "INPRG"), "description_longdescription": wo.resolution_notes or wo.steps})
        r.raise_for_status()
        return wo.external_id


def _sap(wo: WorkOrder, asset: Asset | None) -> str:
    base = f"{settings.cmms_url.rstrip('/')}/sap/opu/odata/sap/API_MAINTENANCEORDER"
    with _client(auth=(settings.cmms_user, settings.cmms_password)) as c:
        tok = c.get(f"{base}/", headers={"X-CSRF-Token": "Fetch"})
        tok.raise_for_status()
        headers = {"X-CSRF-Token": tok.headers.get("x-csrf-token", ""), "Content-Type": "application/json", "Accept": "application/json"}
        if not wo.external_id:
            body = {"MaintenanceOrderDesc": wo.title[:40], "MaintenanceOrderType": "PM02" if wo.wo_type == "preventive" else "PM01",
                    "MaintenancePlanningPlant": settings.cmms_plant, "TechnicalObject": wo.asset_id,
                    "MaintPriority": PRIORITY.get(wo.priority, "3"),
                    "MaintenanceOrderLongText": f"{wo.description}\n{wo.probable_cause}\n{wo.steps}"[:4000]}
            r = c.post(f"{base}/MaintenanceOrder", headers=headers, json=body)
            r.raise_for_status()
            return r.json().get("d", {}).get("MaintenanceOrder", "")
        r = c.post(f"{base}/MaintenanceOrder('{wo.external_id}')", headers={**headers, "X-HTTP-Method": "MERGE"},
                   json={"MaintenanceOrderLongText": f"[{wo.status}] {wo.resolution_notes}"[:4000]})
        r.raise_for_status()
        return wo.external_id


def _webhook(wo: WorkOrder, asset: Asset | None) -> str:
    with _client() as c:
        r = c.post(settings.cmms_url, json={"event": f"work_order.{wo.status}", "work_order": _payload(wo, asset)},
                   headers={"Authorization": f"Bearer {settings.cmms_api_key}"} if settings.cmms_api_key else {})
        r.raise_for_status()
        try:
            return str(r.json().get("id", wo.external_id or f"WO-{wo.id}"))
        except ValueError:
            return wo.external_id or f"WO-{wo.id}"


PROVIDERS = {"maximo": _maximo, "sap_pm": _sap, "webhook": _webhook}


def export_work_order(session: Session, wo: WorkOrder) -> str | None:
    fn = PROVIDERS.get(settings.cmms_provider)
    if not fn or not settings.cmms_url:
        return None
    try:
        ext = fn(wo, session.get(Asset, wo.asset_id))
        if ext and ext != wo.external_id:
            wo.external_id = ext
            session.add(wo)
            session.commit()
        history.append({"wo": wo.id, "status": wo.status, "ok": True, "external_id": ext})
        return ext
    except Exception as e:  # never block the workflow
        log.warning("CMMS export of WO-%s failed: %s", wo.id, e)
        history.append({"wo": wo.id, "status": wo.status, "ok": False, "error": str(e)[:200]})
        return None


def status() -> dict:
    return {"provider": settings.cmms_provider or None, "url": settings.cmms_url or None, "recent": list(history)[-10:]}

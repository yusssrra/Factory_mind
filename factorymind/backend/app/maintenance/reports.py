"""Maintenance KPIs and exports.

Per asset over a period: failures, downtime, MTTR, MTBF, availability, OEE (availability x performance x quality,
for production assets with ProductionRecords), PM compliance; plant-level trend by month; exports to CSV, Excel, PDF.
"""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date, timedelta

from sqlmodel import Session, select

from app.db.models import Alert, Asset, MaintenanceLog, ProductionRecord, WorkOrder


def seed_production(session: Session, days: int = 30) -> int:
    """Simulated daily production for OEE on production assets (mill, CNC, packing conveyor)."""
    import numpy as np

    if session.exec(select(ProductionRecord)).first():
        return 0
    cfg = {"MOTOR-201": (1380, 45, 0.985), "CNC-401": (1320, 95, 0.97), "CONV-501": (1380, 4, 0.995)}
    rng = np.random.default_rng(5)
    n = 0
    for aid, (planned, cycle, q) in cfg.items():
        for i in range(days):
            d = date.today() - timedelta(days=days - i)
            run = planned * rng.uniform(0.86, 0.97)
            total = int(run * 60 / cycle * rng.uniform(0.85, 0.95))
            good = int(total * min(1, rng.normal(q, 0.006)))
            session.add(ProductionRecord(asset_id=aid, date=d.isoformat(), planned_minutes=planned, run_minutes=round(run, 1),
                                         ideal_cycle_s=cycle, total_count=total, good_count=good))
            n += 1
    session.commit()
    return n


def kpis(session: Session, start: date, end: date) -> dict:
    period_h = max((end - start).days, 1) * 24
    logs = [l for l in session.exec(select(MaintenanceLog)).all() if start.isoformat() <= l.date <= end.isoformat()]
    wos = session.exec(select(WorkOrder)).all()
    prod = [p for p in session.exec(select(ProductionRecord)).all() if start.isoformat() <= p.date <= end.isoformat()]
    rows = []
    for a in session.exec(select(Asset).order_by(Asset.id)).all():
        al = [l for l in logs if l.asset_id == a.id]
        failures = len([l for l in al if not l.issue.startswith("PM:")])
        downtime = sum(l.downtime_hours for l in al)
        p = [x for x in prod if x.asset_id == a.id]
        oee = perf = qual = avail_p = None
        if p:
            planned, run = sum(x.planned_minutes for x in p), sum(x.run_minutes for x in p)
            avail_p = run / planned if planned else None
            perf = sum(x.ideal_cycle_s * x.total_count / 60 for x in p) / run if run else None
            qual = sum(x.good_count for x in p) / max(sum(x.total_count for x in p), 1)
            oee = avail_p * perf * qual if None not in (avail_p, perf, qual) else None
        due_pm = [w for w in wos if w.asset_id == a.id and w.wo_type == "preventive" and w.due_date and start.isoformat() <= w.due_date <= end.isoformat()]
        on_time = [w for w in due_pm if w.closed_at and w.closed_at.date().isoformat() <= w.due_date]
        rows.append({
            "asset_id": a.id, "name": a.name, "criticality": a.criticality, "failures": failures,
            "downtime_hours": round(downtime, 1), "mttr_hours": round(downtime / failures, 1) if failures else None,
            "mtbf_hours": round((period_h - downtime) / failures, 0) if failures else None,
            "availability": round(1 - downtime / period_h, 4),
            "oee": round(oee, 3) if oee is not None else None, "oee_availability": round(avail_p, 3) if avail_p else None,
            "oee_performance": round(perf, 3) if perf else None, "oee_quality": round(qual, 3) if qual else None,
            "pm_due": len(due_pm), "pm_on_time": len(on_time),
            "pm_compliance": round(len(on_time) / len(due_pm), 2) if due_pm else None,
            "open_work_orders": len([w for w in wos if w.asset_id == a.id and w.status not in ("done", "verified", "cancelled")]),
        })
    by_month: dict[str, dict] = defaultdict(lambda: {"downtime_hours": 0.0, "failures": 0, "work_orders_closed": 0})
    for l in session.exec(select(MaintenanceLog)).all():
        by_month[l.date[:7]]["downtime_hours"] += l.downtime_hours
        by_month[l.date[:7]]["failures"] += 0 if l.issue.startswith("PM:") else 1
    for w in wos:
        if w.closed_at:
            by_month[w.closed_at.date().isoformat()[:7]]["work_orders_closed"] += 1
    alerts = session.exec(select(Alert)).all()
    labelled = [x for x in alerts if x.feedback]
    totals = {
        "downtime_hours": round(sum(r["downtime_hours"] for r in rows), 1),
        "failures": sum(r["failures"] for r in rows),
        "avg_availability": round(sum(r["availability"] for r in rows) / max(len(rows), 1), 4),
        "pm_compliance": (lambda d, o: round(o / d, 2) if d else None)(sum(r["pm_due"] for r in rows), sum(r["pm_on_time"] for r in rows)),
        "alert_precision": round(len([x for x in labelled if x.feedback == "confirmed"]) / len(labelled), 2) if labelled else None,
        "corrective_vs_preventive": {t: len([w for w in wos if w.wo_type == t]) for t in ("corrective", "preventive", "predictive")},
    }
    return {"start": start.isoformat(), "end": end.isoformat(), "assets": rows, "totals": totals,
            "trend": [{"month": k, **{kk: round(vv, 1) for kk, vv in v.items()}} for k, v in sorted(by_month.items())]}


COLUMNS = ["asset_id", "name", "criticality", "failures", "downtime_hours", "mttr_hours", "mtbf_hours", "availability", "oee",
           "oee_availability", "oee_performance", "oee_quality", "pm_due", "pm_on_time", "pm_compliance", "open_work_orders"]


def to_csv(data: dict) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, extrasaction="ignore")
    w.writeheader()
    w.writerows(data["assets"])
    return buf.getvalue().encode()


def to_xlsx(data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Asset KPIs"
    ws.append(COLUMNS)
    for c in ws[1]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F2937")
    for r in data["assets"]:
        ws.append([r.get(k) for k in COLUMNS])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = max(12, len(str(col[0].value)) + 2)
    t = wb.create_sheet("Totals")
    for k, v in data["totals"].items():
        t.append([k, json.dumps(v) if isinstance(v, dict) else v])
    m = wb.create_sheet("Monthly trend")
    m.append(["month", "downtime_hours", "failures", "work_orders_closed"])
    for r in data["trend"]:
        m.append([r["month"], r["downtime_hours"], r["failures"], r["work_orders_closed"]])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_pdf(data: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(A4), title="FactoryMind maintenance report")
    st = getSampleStyleSheet()
    t = data["totals"]
    fmt = lambda v, pct=False: "-" if v is None else (f"{v:.1%}" if pct else f"{v}")  # noqa: E731
    story = [Paragraph("FactoryMind - Maintenance performance report", st["Title"]),
             Paragraph(f"Period {data['start']} to {data['end']}", st["Normal"]), Spacer(1, 10),
             Paragraph(f"Downtime {t['downtime_hours']} h · failures {t['failures']} · average availability {fmt(t['avg_availability'], True)} · "
                       f"PM compliance {fmt(t['pm_compliance'], True)} · alert precision {fmt(t['alert_precision'], True)}", st["Normal"]), Spacer(1, 12)]
    head = ["Asset", "Failures", "Downtime h", "MTTR h", "MTBF h", "Availability", "OEE", "PM compliance", "Open WOs"]
    body = [[r["asset_id"], r["failures"], r["downtime_hours"], fmt(r["mttr_hours"]), fmt(r["mtbf_hours"]), fmt(r["availability"], True),
             fmt(r["oee"], True), fmt(r["pm_compliance"], True), r["open_work_orders"]] for r in data["assets"]]
    tbl = Table([head] + body, repeatRows=1)
    tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                             ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9),
                             ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f3f4f6")])]))
    story += [tbl, Spacer(1, 14), Paragraph("Monthly trend", st["Heading2"])]
    tr = Table([["Month", "Downtime h", "Failures", "WOs closed"]] + [[r["month"], r["downtime_hours"], r["failures"], r["work_orders_closed"]] for r in data["trend"]])
    tr.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e5e7eb"))]))
    story.append(tr)
    doc.build(story)
    return out.getvalue()

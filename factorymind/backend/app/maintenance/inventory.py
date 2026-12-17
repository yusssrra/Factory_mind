"""Spare-parts inventory: stock, movements, automatic reorder, purchase requests.

The knowledge graph's SparePart nodes mirror `stock` so GraphRAG answers, the cost optimiser ("not in stock, 3 d
lead time") and the troubleshooting report always reflect live stores data.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlmodel import Session, select

from app.db.models import PurchaseRequest, SparePartStock, StockMovement, User


def sync_graph(part: SparePartStock) -> None:
    from app.graph import get_graph

    g = get_graph().g
    if g.get(f"part:{part.part_no}"):
        g.upsert_node(f"part:{part.part_no}", "SparePart", stock=part.stock, cost_inr=part.cost_inr, lead_time_days=part.lead_time_days)
        g.flush()


def seed_from_ontology(session: Session, onto: dict) -> int:
    n = 0
    for pid, p in onto["spare_parts"].items():
        if session.get(SparePartStock, pid):
            continue
        session.add(SparePartStock(part_no=pid, name=p["name"], cost_inr=p["cost_inr"], stock=p["stock"],
                                   reorder_point=1 if p["cost_inr"] < 100000 else 0, reorder_qty=2 if p["cost_inr"] < 50000 else 1,
                                   lead_time_days=p["lead_time_days"]))
        n += 1
    session.commit()
    return n


def open_request(session: Session, part_no: str) -> PurchaseRequest | None:
    return session.exec(select(PurchaseRequest).where(PurchaseRequest.part_no == part_no,
                                                      PurchaseRequest.status.in_(["requested", "ordered"]))).first()


def check_reorder(session: Session, part: SparePartStock, username: str = "system", urgent: bool = False) -> PurchaseRequest | None:
    if part.stock > part.reorder_point or open_request(session, part.part_no):
        return None
    pr = PurchaseRequest(part_no=part.part_no, qty=max(part.reorder_qty, part.reorder_point + 1 - part.stock),
                         reason=f"Stock {part.stock} at/below reorder point {part.reorder_point}", created_by=username,
                         expected_date=(date.today() + timedelta(days=part.lead_time_days)).isoformat(), urgent=urgent)
    session.add(pr)
    session.commit()
    session.refresh(pr)
    from app.maintenance.notifications import notify, users_with_role

    for u in users_with_role(session, "planner", "manager"):
        notify(session, u, f"Reorder raised: {part.part_no}", f"{part.name}: {pr.qty} pcs, expected {pr.expected_date}"
               + (" (URGENT)" if urgent else ""), severity="warning" if urgent else "info", link="/inventory")
    return pr


def issue(session: Session, part_no: str, qty: int, wo_id: int | None, username: str) -> SparePartStock:
    part = session.get(SparePartStock, part_no)
    if not part:
        raise ValueError(f"Unknown part {part_no}")
    if qty > part.stock:
        raise ValueError(f"Only {part.stock} x {part_no} in stock")
    part.stock -= qty
    session.add(part)
    session.add(StockMovement(part_no=part_no, qty=-qty, reason=f"Issued to WO-{wo_id}" if wo_id else "Issued", wo_id=wo_id, username=username))
    session.commit()
    session.refresh(part)
    sync_graph(part)
    check_reorder(session, part, username)
    return part


def receive(session: Session, pr_id: int, user: User) -> PurchaseRequest:
    pr = session.get(PurchaseRequest, pr_id)
    if not pr or pr.status in ("received", "cancelled"):
        raise ValueError("Purchase request not open")
    part = session.get(SparePartStock, pr.part_no)
    part.stock += pr.qty
    pr.status = "received"
    session.add(part)
    session.add(pr)
    session.add(StockMovement(part_no=pr.part_no, qty=pr.qty, reason=f"Received PR-{pr.id}", username=user.username))
    session.commit()
    session.refresh(pr)
    sync_graph(part)
    return pr


def expedite_for_rul(session: Session, part_no: str, rul_days: float | None, username: str = "system") -> PurchaseRequest | None:
    """Raise an urgent request when a part is needed sooner than it can arrive."""
    part = session.get(SparePartStock, part_no)
    if not part or part.stock > 0 or open_request(session, part_no):
        return None
    urgent = rul_days is not None and part.lead_time_days >= rul_days
    return check_reorder(session, part, username, urgent=urgent)

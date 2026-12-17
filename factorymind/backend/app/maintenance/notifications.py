"""Notifications with routing and escalation.

Channels (each used only when configured; in-app is always on):
  in-app   - Notification rows, shown in the UI bell / inbox
  email    - SMTP (SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM)
  sms      - Twilio Messages API (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_SMS_FROM)
  whatsapp - Twilio WhatsApp (TWILIO_WHATSAPP_FROM, e.g. whatsapp:+14155238886)
  webhook  - Slack / Teams / Google Chat incoming webhook (NOTIFY_WEBHOOK_URL), JSON {"text": ...}
  push     - Web Push to subscribed browsers/phones (VAPID keys; generated automatically if not set)

Routing for alerts:
  critical -> on-shift technicians with the matching skill (SMS + WhatsApp + push) + planners (in-app + email)
  warning  -> planners (in-app + push)
Escalation (scheduler): a critical alert not acknowledged within ESCALATION_MINUTES goes to managers
(level 1), after 2x to admins / plant head (level 2).
"""
from __future__ import annotations

import json
import logging
import smtplib
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import httpx
from sqlmodel import Session, select

from app.config import settings
from app.db.models import Alert, Asset, Notification, PushSubscription, User

log = logging.getLogger(__name__)
SKILL_BY_SIGNAL = {"current_a": "electrical", "vibration_mm_s": "mechanical", "temperature_c": "mechanical",
                   "pressure_bar": "mechanical", "rpm": "electrical", "multivariate": "mechanical", "spectrum": "mechanical"}

# a transport hook so tests can capture outbound messages without network
_transport: httpx.BaseTransport | None = None


def set_transport(t: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = t


def _client() -> httpx.Client:
    return httpx.Client(transport=_transport, timeout=15) if _transport else httpx.Client(timeout=15)


# ------------------------------------------------------------------ channels
def send_email(to: str, subject: str, body: str) -> None:
    if not (settings.smtp_host and to):
        raise RuntimeError("email not configured")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
        s.starttls()
        if settings.smtp_user:
            s.login(settings.smtp_user, settings.smtp_password)
        s.send_message(msg)


def send_twilio(to: str, body: str, whatsapp: bool = False) -> None:
    sender = settings.twilio_whatsapp_from if whatsapp else settings.twilio_sms_from
    if not (settings.twilio_sid and settings.twilio_token and sender and to):
        raise RuntimeError(f"{'whatsapp' if whatsapp else 'sms'} not configured")
    with _client() as c:
        r = c.post(f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_sid}/Messages.json",
                   auth=(settings.twilio_sid, settings.twilio_token),
                   data={"From": sender, "To": f"whatsapp:{to}" if whatsapp else to, "Body": body[:1500]})
        r.raise_for_status()


def send_webhook(text: str) -> None:
    if not settings.notify_webhook_url:
        raise RuntimeError("webhook not configured")
    with _client() as c:
        c.post(settings.notify_webhook_url, json={"text": text}).raise_for_status()


def vapid_keys() -> tuple[str, str]:
    """(private PEM path or key, public key b64url). Generated once if not configured."""
    if settings.vapid_private_key and settings.vapid_public_key:
        return settings.vapid_private_key, settings.vapid_public_key
    priv_path = settings.storage_dir / "vapid_private.pem"
    pub_path = settings.storage_dir / "vapid_public.txt"
    if not priv_path.exists():
        import base64

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(ec.SECP256R1())
        priv_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
        raw = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        pub_path.write_text(base64.urlsafe_b64encode(raw).decode().rstrip("="))
    return str(priv_path), pub_path.read_text().strip()


def send_push(session: Session, username: str, title: str, body: str, link: str) -> int:
    subs = session.exec(select(PushSubscription).where(PushSubscription.username == username)).all()
    if not subs:
        raise RuntimeError("no push subscription")
    from pywebpush import WebPushException, webpush

    priv, _ = vapid_keys()
    sent = 0
    for s in subs:
        try:
            webpush({"endpoint": s.endpoint, "keys": json.loads(s.keys)}, json.dumps({"title": title, "body": body, "url": link}),
                    vapid_private_key=priv, vapid_claims={"sub": settings.vapid_subject}, timeout=10)
            sent += 1
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):
                session.delete(s)  # subscription expired
    session.commit()
    return sent


# ------------------------------------------------------------------ core
def notify(session: Session, user: User, title: str, body: str, *, severity: str = "info", link: str = "",
           channels: tuple[str, ...] = ("inapp",), alert_id: int | None = None, level: int = 0) -> Notification:
    results = []
    for ch in channels:
        if ch == "inapp":
            continue
        try:
            if ch == "email":
                send_email(user.email, f"[FactoryMind] {title}", f"{body}\n\n{link}")
            elif ch == "sms":
                send_twilio(user.phone, f"{title}: {body}")
            elif ch == "whatsapp":
                send_twilio(user.phone, f"*{title}*\n{body}", whatsapp=True)
            elif ch == "webhook":
                send_webhook(f"*{title}* ({user.full_name or user.username})\n{body}")
            elif ch == "push":
                send_push(session, user.username, title, body, link)
            results.append({"channel": ch, "status": "sent"})
        except Exception as e:  # never let a channel failure break the workflow
            results.append({"channel": ch, "status": "skipped" if "not configured" in str(e) or "no push" in str(e) else "failed",
                            "error": str(e)[:200]})
    n = Notification(recipient=user.username, title=title, body=body, severity=severity, link=link,
                     channels=json.dumps([{"channel": "inapp", "status": "sent"}] + results), alert_id=alert_id, escalation_level=level)
    session.add(n)
    session.commit()
    session.refresh(n)
    return n


def users_with_role(session: Session, *roles: str) -> list[User]:
    return session.exec(select(User).where(User.role.in_(roles), User.active == True)).all()  # noqa: E712


def on_alert(session: Session, alert: Alert) -> list[Notification]:
    from app.api.auth_routes import on_shift

    asset = session.get(Asset, alert.asset_id)
    name = f"{alert.asset_id} {asset.name if asset else ''}".strip()
    title = f"{alert.severity.upper()} alert - {name}"
    link = f"/assets/{alert.asset_id}"
    out = []
    if alert.severity == "critical":
        skill = SKILL_BY_SIGNAL.get(alert.signal, "mechanical")
        techs = [u for u in users_with_role(session, "technician") if on_shift(u) and skill in (u.skills or "")]
        techs = techs or [u for u in users_with_role(session, "technician") if on_shift(u)]
        for u in techs:
            out.append(notify(session, u, title, alert.message, severity="critical", link=link,
                              channels=("inapp", "sms", "whatsapp", "push"), alert_id=alert.id))
        for u in users_with_role(session, "planner"):
            out.append(notify(session, u, title, alert.message, severity="critical", link=link,
                              channels=("inapp", "email", "push", "webhook"), alert_id=alert.id))
    elif alert.severity == "warning":
        for u in users_with_role(session, "planner"):
            out.append(notify(session, u, title, alert.message, severity="warning", link=link, channels=("inapp", "push"), alert_id=alert.id))
    return out


def escalate(session: Session, now: datetime | None = None) -> int:
    """Escalate unacknowledged critical alerts. Called by the scheduler every minute."""
    now = now or datetime.now(UTC)
    wait = timedelta(minutes=settings.escalation_minutes)
    n = 0
    for a in session.exec(select(Alert).where(Alert.acknowledged == False, Alert.severity == "critical")).all():  # noqa: E712
        created = a.created_at if a.created_at.tzinfo else a.created_at.replace(tzinfo=UTC)
        age = now - created
        target_level = 2 if age >= 2 * wait else 1 if age >= wait else 0
        if target_level <= a.escalation_level:
            continue
        roles = ("manager",) if target_level == 1 else ("admin",)
        for u in users_with_role(session, *roles):
            notify(session, u, f"ESCALATION L{target_level}: {a.asset_id} critical alert unacknowledged for {int(age.total_seconds() // 60)} min",
                   a.message, severity="critical", link=f"/assets/{a.asset_id}",
                   channels=("inapp", "sms", "whatsapp", "email", "push", "webhook"), alert_id=a.id, level=target_level)
        a.escalation_level = target_level
        session.add(a)
        session.commit()
        n += 1
    return n


def channel_status() -> dict:
    return {
        "inapp": True,
        "email": bool(settings.smtp_host),
        "sms": bool(settings.twilio_sid and settings.twilio_sms_from),
        "whatsapp": bool(settings.twilio_sid and settings.twilio_whatsapp_from),
        "webhook": bool(settings.notify_webhook_url),
        "push": True,
    }

"""Transactional email (verification and password-reset codes).

Backends (EMAIL_BACKEND):
  smtp     real delivery (required in production)
  console  logged (development)
  file     one JSON file per message in EMAIL_OUTBOX_DIR (development / automated contract tests)
  memory   kept in MEMORY_OUTBOX (in-process tests)
"""
from __future__ import annotations

import asyncio
import json
import logging
import smtplib
import uuid
from email.message import EmailMessage
from pathlib import Path

from . import clock
from .config import Settings

log = logging.getLogger("app.email")
MEMORY_OUTBOX: list[dict] = []


def _smtp_send(s: Settings, to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        if s.smtp_starttls:
            smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)


async def send_email(s: Settings, to: str, subject: str, body: str, *, kind: str, code: str | None = None) -> None:
    record = {"id": uuid.uuid4().hex, "to": to, "subject": subject, "body": body, "kind": kind,
              "code": code, "sent_at": clock.utcnow().isoformat()}
    if s.email_backend == "smtp":
        await asyncio.to_thread(_smtp_send, s, to, subject, body)
    elif s.email_backend == "memory":
        MEMORY_OUTBOX.append(record)
    elif s.email_backend == "file":
        d = Path(s.email_outbox_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{clock.utcnow().strftime('%Y%m%dT%H%M%S%f')}_{record['id']}.json").write_text(json.dumps(record))
    else:
        log.info("EMAIL (console backend) to=%s subject=%s\n%s", to, subject, body)

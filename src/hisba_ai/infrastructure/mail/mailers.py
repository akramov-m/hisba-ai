"""``Mailer`` adapters.

``SmtpMailer`` sends through any SMTP server (Gmail: smtp.gmail.com:587, STARTTLS, an app
password). ``OutboxMailer`` writes the mail and its attachments to a folder instead; it is used
until SMTP is configured, so reports are never lost and can be checked by eye.
"""

import asyncio
import logging
import re
import smtplib
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Literal

from hisba_ai.domain.errors import DeliveryError
from hisba_ai.domain.ports import OutgoingMail

logger = logging.getLogger(__name__)

type Security = Literal["starttls", "ssl", "none"]


def build_message(mail: OutgoingMail, sender: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(mail.to)
    message["Subject"] = mail.subject
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain=sender.rsplit("@", 1)[-1].strip("> ") or None)
    message.set_content(mail.text)
    for a in mail.attachments:
        maintype, _, subtype = a.media_type.partition("/")
        message.add_attachment(
            a.content, maintype=maintype, subtype=subtype or "octet-stream", filename=a.filename
        )
    return message


@dataclass(frozen=True, slots=True)
class SmtpSettings:
    host: str
    sender: str
    port: int = 587
    username: str | None = None
    password: str | None = None
    security: Security = "starttls"
    timeout_seconds: float = 30.0


class SmtpMailer:
    def __init__(self, settings: SmtpSettings) -> None:
        self._s = settings

    async def send(self, mail: OutgoingMail) -> None:
        if not mail.to:
            raise DeliveryError("no recipients configured (HISBA_MAIL__RECIPIENTS)")
        message = build_message(mail, self._s.sender)
        await asyncio.to_thread(self._send, message)

    def _send(self, message: EmailMessage) -> None:
        s = self._s
        context = ssl.create_default_context()
        try:
            smtp: smtplib.SMTP
            if s.security == "ssl":
                smtp = smtplib.SMTP_SSL(s.host, s.port, timeout=s.timeout_seconds, context=context)
            else:
                smtp = smtplib.SMTP(s.host, s.port, timeout=s.timeout_seconds)
            with smtp:
                if s.security == "starttls":
                    smtp.starttls(context=context)
                if s.username:
                    smtp.login(s.username, s.password or "")
                smtp.send_message(message)
        except smtplib.SMTPAuthenticationError as e:
            logger.error("smtp login rejected host=%s user=%s", s.host, s.username)
            raise DeliveryError("mail server rejected the login") from e
        except (smtplib.SMTPException, OSError) as e:
            logger.warning("smtp send failed host=%s error=%s", s.host, e)
            raise DeliveryError(f"mail could not be sent: {e}") from e


class OutboxMailer:
    """Saves each mail as ``<time>-<subject>.eml`` plus its attachments, in ``directory``."""

    def __init__(self, directory: Path, sender: str) -> None:
        self._dir = directory
        self._sender = sender

    async def send(self, mail: OutgoingMail) -> None:
        await asyncio.to_thread(self._write, mail)

    def _write(self, mail: OutgoingMail) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            stem = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{_slug(mail.subject)}"
            eml = self._dir / f"{stem}.eml"
            eml.write_bytes(bytes(build_message(mail, self._sender)))
            for a in mail.attachments:
                (self._dir / a.filename).write_bytes(a.content)
        except OSError as e:
            raise DeliveryError(f"outbox is not writable: {e}") from e
        logger.info(
            "mail saved to outbox (SMTP is not configured) file=%s to=%s", eml, ",".join(mail.to)
        )


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "mail"

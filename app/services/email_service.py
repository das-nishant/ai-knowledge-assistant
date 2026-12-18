"""Lightweight SMTP email delivery with safe local-development fallback."""
from email.message import EmailMessage
import logging
import smtplib

from app.core.config import (
    SMTP_FROM,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USER,
)

logger = logging.getLogger(__name__)


def smtp_configured() -> bool:
    return bool(SMTP_HOST)


def send_email(to_email: str, subject: str, body: str) -> bool:
    """Send an email via SMTP when configured; return False in unconfigured local dev."""
    if not SMTP_HOST:
        logger.info("SMTP not configured; skipping email '%s' to %s", subject, to_email)
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    msg.set_content(body)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
        server.ehlo()
        if SMTP_PORT in (587, 25):
            try:
                server.starttls()
                server.ehlo()
            except smtplib.SMTPNotSupportedError:
                pass
        if SMTP_USER and SMTP_PASSWORD:
            server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)
    return True

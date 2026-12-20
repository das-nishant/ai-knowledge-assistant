"""Lightweight SMTP email delivery with safe local-development fallback."""
from email.message import EmailMessage
import logging
import smtplib
import ssl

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
        logger.info("SMTP is unconfigured. Skipping delivery.")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    msg.set_content(body)

    context = ssl.create_default_context()
    implicit_tls = SMTP_PORT == 465
    connection = (
        smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15, context=context)
        if implicit_tls else smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)
    )
    with connection as server:
        if not implicit_tls:
            server.starttls(context=context)
        if SMTP_USER and SMTP_PASSWORD:
            server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)
    return True

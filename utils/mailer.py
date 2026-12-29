"""Sends emails using the SMTP settings in .env."""
import logging
import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv()
log = logging.getLogger("mailer")


def email_ready():
    return all(os.getenv(name) for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


def send_email(to, subject, body):
    """True if the mail server accepted the message."""
    if not email_ready():
        return False
    message = EmailMessage()
    message["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER")
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(os.getenv("SMTP_HOST"), int(os.getenv("SMTP_PORT") or 587), timeout=15) as server:
            server.starttls()
            server.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
            server.send_message(message)
        return True
    except (smtplib.SMTPException, OSError, ValueError) as error:
        log.error("Email not sent: %s", error)
        return False
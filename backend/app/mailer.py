"""
Sends email over SMTP (Python standard library). Used for "forgot password" links.

Settings in backend/.env: SMTP_HOST, SMTP_PORT (587 = STARTTLS, 465 = SSL), SMTP_USER, SMTP_PASSWORD, SMTP_FROM.
With no SMTP_HOST nothing is sent: the message is printed in the backend log, so the flow can be tried locally.

Gmail: SMTP_HOST=smtp.gmail.com, SMTP_PORT=587, SMTP_USER=you@gmail.com and SMTP_PASSWORD = an App Password
(Google account -> Security -> 2-Step Verification -> App passwords), not the normal Gmail password.
"""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage

from app.config import get_settings


def send_email(to: str, subject: str, text: str, html: str | None = None, log=print) -> bool:
    """Send one email. Returns False (and logs why) instead of raising, so a mail problem never breaks a request."""
    s = get_settings()
    if not s.smtp_host:
        log(f"[mail] SMTP_HOST not set; not sent. To: {to} | {subject}\n{text}")
        return False
    msg = EmailMessage()
    msg["From"] = s.smtp_from or s.smtp_user
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    try:
        context = ssl.create_default_context()
        if s.smtp_port == 465:
            with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, context=context, timeout=20) as smtp:
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
                smtp.starttls(context=context)
                if s.smtp_user:
                    smtp.login(s.smtp_user, s.smtp_password)
                smtp.send_message(msg)
        log(f"[mail] sent to {to}: {subject}")
        return True
    except Exception as exc:  # wrong password, host down, ...
        log(f"[mail] could not send to {to}: {exc}")
        return False

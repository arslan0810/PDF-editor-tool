"""SMTP email sending via Python's built-in smtplib.

All sends are best-effort and non-blocking-friendly: failures are logged
but never raise into the request flow (so registration/reset still succeed
even if the mail server is down).
"""
from __future__ import annotations

import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from app.config import settings

logger = logging.getLogger("email")


def _send(to_email: str, subject: str, html_body: str) -> bool:
    if not settings.SMTP_HOST or not settings.SMTP_USER:
        logger.info("SMTP not configured; skipping email to %s (%s)", to_email, subject)
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM
    msg["To"] = to_email
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
            server.starttls()
            server.login(settings.SMTP_USER, settings.SMTP_PASS)
            server.sendmail(settings.SMTP_USER, [to_email], msg.as_string())
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to send email to %s: %s", to_email, exc)
        return False


def send_welcome_email(to_email: str, full_name: str | None) -> None:
    name = full_name or "there"
    html = f"""
    <div style="font-family: -apple-system, Segoe UI, Roboto, sans-serif; max-width: 480px; margin: auto;">
      <h2 style="color:#E03131;">Welcome to PDF Editor, {name}!</h2>
      <p>Your account has been created successfully. You can now edit, merge,
         split, compress, scan, and protect your PDFs — all in one place.</p>
      <p style="color:#888;font-size:13px;">If you didn't create this account, please ignore this email.</p>
    </div>
    """
    _send(to_email, "Welcome to PDF Editor", html)


def send_password_reset_email(to_email: str, reset_token: str) -> None:
    reset_link = f"{settings.BASE_URL.rstrip('/')}/reset-password?token={reset_token}"
    html = f"""
    <div style="font-family: -apple-system, Segoe UI, Roboto, sans-serif; max-width: 480px; margin: auto;">
      <h2 style="color:#E03131;">Reset your password</h2>
      <p>We received a request to reset your PDF Editor password.
         This link expires in {settings.RESET_TOKEN_EXPIRE_MINUTES} minutes.</p>
      <p><a href="{reset_link}"
            style="display:inline-block;padding:12px 24px;background:#E03131;color:#fff;
                   text-decoration:none;border-radius:8px;">Reset Password</a></p>
      <p style="color:#888;font-size:13px;">If you didn't request this, you can safely ignore this email.
         Your password will not change.</p>
      <p style="color:#aaa;font-size:12px;">Or paste this token into the app: <code>{reset_token}</code></p>
    </div>
    """
    _send(to_email, "Reset your PDF Editor password", html)

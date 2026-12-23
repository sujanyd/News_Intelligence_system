"""
Transactional Email Delivery Service (SMTP / STARTTLS).

Uses Python's standard library (`smtplib`, `ssl`, `email.message`) with zero paid SDK lock-in.
Compatible with Brevo, Resend SMTP, Postmark, Amazon SES, Mailgun, or custom SMTP relays.

Strict honesty guarantee:
- NEVER simulates successful delivery when SMTP is unconfigured.
- Raises EmailDeliveryNotConfiguredError when SMTP_HOST / SMTP_FROM_EMAIL are unset.
- Raises EmailDeliveryError if SMTP handshake, auth, or transmission fails.
- Never logs SMTP passwords or raw tokens.
"""

from email.message import EmailMessage
import logging
import smtplib
import ssl

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailDeliveryNotConfiguredError(RuntimeError):
    """Raised when attempting to send email without configured SMTP credentials."""


class EmailDeliveryError(RuntimeError):
    """Raised when the configured SMTP server fails to accept the message."""


def send_transactional_email(to_email: str, subject: str, text_body: str, html_body: str | None = None) -> None:
    """Send a single transactional email via configured SMTP + STARTTLS."""
    if not settings.email_provider_configured:
        raise EmailDeliveryNotConfiguredError(
            "SMTP email provider is not configured (set SMTP_HOST and SMTP_FROM_EMAIL)."
        )

    msg = EmailMessage()
    msg["From"] = settings.SMTP_FROM_EMAIL.strip()
    msg["To"] = to_email.strip()
    msg["Subject"] = subject
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    timeout = float(getattr(settings, "SMTP_TIMEOUT_SECONDS", 10))
    use_tls = bool(getattr(settings, "SMTP_USE_TLS", True))

    try:
        with smtplib.SMTP(settings.SMTP_HOST.strip(), int(settings.SMTP_PORT), timeout=timeout) as server:
            server.ehlo()
            if use_tls:
                context = ssl.create_default_context()
                server.starttls(context=context)
                server.ehlo()
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER.strip(), settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info("Transactional email accepted by SMTP host=%s subject=%s", settings.SMTP_HOST, subject)
    except Exception as exc:
        logger.error("SMTP email delivery failed host=%s error=%s", settings.SMTP_HOST, type(exc).__name__)
        from app.services.error_monitoring import capture_exception
        capture_exception(
            exc,
            service="email",
            severity="error",
            error_code="SMTP_DELIVERY_FAILED",
            context={"smtp_host": settings.SMTP_HOST, "subject": subject},
        )
        raise EmailDeliveryError(f"Email delivery failed: {type(exc).__name__}") from exc


def send_verification_email(to_email: str, display_name: str, raw_token: str) -> None:
    """Send single-use email address verification link."""
    base = settings.FRONTEND_URL.rstrip("/")
    verify_url = f"{base}/#/verify-email?token={raw_token}"
    subject = "Verify your Parallax account email"
    text_body = (
        f"Hello {display_name},\n\n"
        f"Please verify your email address for Parallax News Intelligence by opening the link below:\n"
        f"{verify_url}\n\n"
        f"This single-use link expires in {settings.EMAIL_VERIFY_TOKEN_EXPIRE_HOURS} hours.\n"
        f"If you did not create this account, you may safely ignore this message.\n"
    )
    send_transactional_email(to_email=to_email, subject=subject, text_body=text_body)


def send_password_reset_email(to_email: str, raw_token: str) -> None:
    """Send single-use password reset link."""
    base = settings.FRONTEND_URL.rstrip("/")
    reset_url = f"{base}/#/reset-password?token={raw_token}"
    subject = "Reset your Parallax password"
    text_body = (
        "A password reset was requested for your Parallax News Intelligence account.\n\n"
        f"Use this single-use link to set a new password:\n{reset_url}\n\n"
        f"This link expires in {settings.PASSWORD_RESET_TOKEN_EXPIRE_HOURS} hours and revokes all active sessions once used.\n"
        "If you did not request a password reset, you can safely ignore this message.\n"
    )
    send_transactional_email(to_email=to_email, subject=subject, text_body=text_body)

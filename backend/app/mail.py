"""Milestone emails to the approver. A failed email never changes a decision."""
import os
import smtplib
import ssl
from email.message import EmailMessage


class MailError(Exception):
    pass


class Mailer:
    """Sends through an ordinary mailbox, such as a Gmail account with an app password."""

    def __init__(self, address: str, password: str, to: str, host: str = "smtp.gmail.com", port: int = 465):
        self.address, self.password, self.to, self.host, self.port = address, password, to, host, port

    def send(self, subject: str, body: str):
        message = EmailMessage()
        message["From"] = f"Vendor Onboarding <{self.address}>"
        message["To"] = self.to
        message["Subject"] = subject
        message.set_content(body)
        try:
            with smtplib.SMTP_SSL(self.host, self.port, timeout=20, context=ssl.create_default_context()) as server:
                server.login(self.address, self.password)
                server.send_message(message)
        except smtplib.SMTPAuthenticationError:
            raise MailError("The mailbox refused the sign-in. Check EMAIL_ADDRESS and EMAIL_PASSWORD") from None
        except (OSError, smtplib.SMTPException) as error:
            raise MailError(f"Couldn't send: {type(error).__name__}") from None


def connect_mail() -> Mailer | None:
    """None until the mailbox is filled in, in backend/.env."""
    address, password, to = (os.getenv(n, "").strip() for n in ("EMAIL_ADDRESS", "EMAIL_PASSWORD", "APPROVER_EMAIL"))
    if not (address and password and to):
        return None
    return Mailer(address, password.replace(" ", ""), to, os.getenv("EMAIL_HOST") or "smtp.gmail.com")


if __name__ == "__main__":  # .venv\Scripts\python -m app.mail   sends one test email
    from .settings import Settings  # noqa: F401  (loads .env)
    mailer = connect_mail()
    if not mailer:
        print("Fill in EMAIL_ADDRESS, EMAIL_PASSWORD and APPROVER_EMAIL in backend/.env first")
    else:
        try:
            mailer.send("Vendor Onboarding test", "If you can read this, milestone emails work.")
            print("Sent. Check the approver's inbox, and the spam folder")
        except MailError as problem:
            print(problem)

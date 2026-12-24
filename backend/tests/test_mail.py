"""The mailbox connection, with a stand-in for the mail server."""
import smtplib

import pytest

from app import mail


class Server:
    problem, seen = None, []

    def __init__(self, host, port, timeout, context):
        Server.seen = [(host, port, context is not None)]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def login(self, address, password):
        if Server.problem:
            raise Server.problem
        Server.seen.append((address, password))

    def send_message(self, message):
        Server.seen.append(message)


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    Server.problem = None
    return Server


def test_sends_to_the_reviewer_over_an_encrypted_connection(server):
    mail.Mailer("from@example.com", "secret", "to@example.com").send("Subject", "Body")
    where, login, message = server.seen
    assert where == ("smtp.gmail.com", 465, True) and login == ("from@example.com", "secret")
    assert message["To"] == "to@example.com" and message.get_content().strip() == "Body"


@pytest.mark.parametrize("problem", [smtplib.SMTPAuthenticationError(535, b"secret detail"), TimeoutError()])
def test_problems_are_reported_without_secrets(server, problem):
    server.problem = problem
    with pytest.raises(mail.MailError) as caught:
        mail.Mailer("from@example.com", "secret", "to@example.com").send("Subject", "Body")
    assert "secret" not in str(caught.value)


def test_needs_all_three_settings(monkeypatch):
    for name in ("EMAIL_ADDRESS", "EMAIL_PASSWORD", "REVIEWER_EMAIL"):
        monkeypatch.setenv(name, "")
    assert mail.connect_mail() is None
    monkeypatch.setenv("EMAIL_ADDRESS", "a@example.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "abcd efgh")
    assert mail.connect_mail() is None
    monkeypatch.setenv("REVIEWER_EMAIL", "b@example.com")
    assert mail.connect_mail().password == "abcdefgh"  # Google shows app passwords with spaces

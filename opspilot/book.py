"""The office book: requests, decisions and sent emails in PostgreSQL. All SQL about them is here."""

from datetime import date
from email import message_from_string
from email.policy import default as modern
from email.utils import parseaddr

import psycopg


class Book:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    def add(self, email: str, received_on: date) -> int:
        """Write a new email down. Returns the number of the request."""
        headers = message_from_string(email, policy=modern)
        return self.conn.execute(
            "INSERT INTO requests (sender, subject, email, received_on)"
            " VALUES (%s, %s, %s, %s) RETURNING id",
            (str(headers["from"] or "unknown"), str(headers["subject"] or "no subject"),
             email, received_on)).fetchone()["id"]

    def find(self, number: int) -> dict:
        row = self.conn.execute("SELECT * FROM requests WHERE id = %s", (number,)).fetchone()
        if row is None:
            raise LookupError(f"There is no request {number}.")
        return row

    def all(self) -> list[dict]:
        return self.conn.execute("SELECT * FROM requests ORDER BY id").fetchall()

    def note(self, number: int, status: str, problem: str | None = None):
        self.conn.execute(
            "UPDATE requests SET status = %s, problem = %s, updated_at = now() WHERE id = %s",
            (status, problem, number))

    def claim(self, number: int, old: str, new: str) -> bool:
        """Change the status only if it is still the old one. If two people click at the same
        moment, the database lets only one of them win."""
        done = self.conn.execute(
            "UPDATE requests SET status = %s, updated_at = now() WHERE id = %s AND status = %s",
            (new, number, old))
        return done.rowcount == 1

    def add_decision(self, number: int, draft_no: int, answer: dict):
        """Written once per draft, also if this step has to run again after a crash."""
        self.conn.execute(
            "INSERT INTO decisions (request_id, draft_no, decision, decided_by, comment)"
            " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (request_id, draft_no) DO NOTHING",
            (number, draft_no, answer["decision"], answer["by"], answer.get("comment")))

    def decisions(self, number: int) -> list[dict]:
        return self.conn.execute(
            "SELECT * FROM decisions WHERE request_id = %s ORDER BY draft_no", (number,)).fetchall()

    def send(self, number: int, draft_no: int, subject: str, body: str):
        """Put an email in the outbox. Without an approval of exactly this draft, the database
        refuses. Running this twice sends one email."""
        approval = self.conn.execute(
            "SELECT id FROM decisions WHERE request_id = %s AND draft_no = %s AND decision = 'approve'",
            (number, draft_no)).fetchone()
        address = parseaddr(self.find(number)["sender"])[1]
        if "@" not in address:
            raise ValueError("The customer's email address is missing.")
        self.conn.execute(
            "INSERT INTO outbox (decision_id, request_id, draft_no, recipient, subject, body)"
            " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (request_id, draft_no) DO NOTHING",
            (approval and approval["id"], number, draft_no, address, subject, body))

    def add_answer(self, number: int, email: str, received_on: date):
        """Only the customer may answer. (A sender can be faked; a mail service must check that.)"""
        def address(text: str) -> str:
            return parseaddr(text)[1].lower()

        sender = str(message_from_string(email, policy=modern)["from"] or "")
        if address(sender) != address(self.find(number)["sender"]):
            raise ValueError("This answer does not come from the customer's email address.")
        self.conn.execute(
            "INSERT INTO answers (request_id, email, received_on) VALUES (%s, %s, %s)",
            (number, email, received_on))

    def answers(self, number: int) -> list[dict]:
        return self.conn.execute(
            "SELECT * FROM answers WHERE request_id = %s ORDER BY id", (number,)).fetchall()

    def sent(self, number: int) -> list[dict]:
        return self.conn.execute(
            "SELECT * FROM outbox WHERE request_id = %s ORDER BY draft_no", (number,)).fetchall()

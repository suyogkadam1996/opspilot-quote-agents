"""The office book: requests, decisions and sent emails in PostgreSQL. All SQL about them is here."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from email import message_from_string
from email.policy import default as modern
from email.utils import parseaddr

import psycopg

from .pricer import Price
from .reader import Needs


# Seconds to wait after the 1st, 2nd, ... failure. Longer each time, so that a service that is
# in trouble gets time to recover. After the last one, a person takes over.
WAITS = [10, 30, 60, 300, 900]


class Busy(Exception):
    """Another program is working on this request right now."""


class Book:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    def add(self, email: str, received_on: date, message_id: str | None = None,
            visitor: str | None = None) -> tuple[int, bool]:
        """Write a new email down. Returns its number, and False if we already had this email.

        Every email normally carries its own Message-ID. Without one, the same text on the same
        day counts as the same email.
        """
        headers = message_from_string(email, policy=modern)
        key = message_id or headers["message-id"] or f"{received_on} {email}"
        fingerprint = hashlib.sha256(str(key).strip().encode()).hexdigest()
        new = self.conn.execute(
            "INSERT INTO requests (sender, subject, email, received_on, fingerprint, visitor)"
            " VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (fingerprint) DO NOTHING RETURNING id",
            (str(headers["from"] or "unknown"), str(headers["subject"] or "no subject"),
             email, received_on, fingerprint, visitor)).fetchone()
        if new:
            return new["id"], True
        old = self.conn.execute(
            "SELECT id FROM requests WHERE fingerprint = %s", (fingerprint,)).fetchone()
        return old["id"], False

    def find(self, number: int) -> dict:
        row = self.conn.execute("SELECT * FROM requests WHERE id = %s", (number,)).fetchone()
        if row is None:
            raise LookupError(f"There is no request {number}.")
        return row

    def all(self) -> list[dict]:
        return self.conn.execute("SELECT * FROM requests ORDER BY id").fetchall()

    def of_visitor(self, visitor: str) -> list[dict]:
        """Newest first."""
        return self.conn.execute(
            "SELECT * FROM requests WHERE visitor = %s ORDER BY id DESC", (visitor,)).fetchall()

    def delete(self, number: int):
        """Remove a request and everything that belongs to it, or nothing."""
        with self.conn.transaction():
            for table in ("order_lines", "orders", "outbox", "decisions", "answers"):
                self.conn.execute(f"DELETE FROM {table} WHERE request_id = %s", (number,))
            self.conn.execute("DELETE FROM requests WHERE id = %s", (number,))

    def note(self, number: int, status: str, problem: str | None = None):
        """The work went well up to here, so the failures are forgotten."""
        self.conn.execute(
            "UPDATE requests SET status = %s, problem = %s, attempts = 0, next_try_at = NULL,"
            " updated_at = now() WHERE id = %s", (status, problem, number))

    def begin(self, number: int):
        """Count the attempt BEFORE the work, so a crash of the whole program counts too."""
        self.conn.execute(
            "UPDATE requests SET status = 'working', attempts = attempts + 1, next_try_at = NULL,"
            " updated_at = now() WHERE id = %s", (number,))

    def fail(self, number: int, problem: str, temporary: bool) -> str:
        """Plan the next try, or give the request to a person. Returns the new status."""
        attempts = self.find(number)["attempts"]
        if temporary and attempts <= len(WAITS):
            status, wait = "stopped", WAITS[attempts - 1]
        else:
            status, wait = "give to a person", None
            if temporary:
                problem = f"Failed {attempts} times. {problem}"
        self.conn.execute(
            "UPDATE requests SET status = %s, problem = %s, updated_at = now(),"
            " next_try_at = now() + make_interval(secs => %s) WHERE id = %s",
            (status, problem, wait, number))
        return status

    def due(self) -> list[dict]:
        """Requests that need work now: new ones, planned repeats, and work somebody left behind."""
        return self.conn.execute(
            "SELECT * FROM requests WHERE status IN ('new', 'working')"
            " OR (status = 'stopped' AND coalesce(next_try_at, now()) <= now()) ORDER BY id"
        ).fetchall()

    @contextmanager
    def reserved(self, number: int) -> Iterator[None]:
        """Only one program at a time may work on a request. PostgreSQL holds this lock for our
        connection and frees it by itself if our program dies."""
        if not self.conn.execute(
                "SELECT pg_try_advisory_lock(%s) AS mine", (number,)).fetchone()["mine"]:
            raise Busy(f"Somebody else is working on request {number} right now.")
        try:
            yield
        finally:
            if not self.conn.closed:
                self.conn.execute("SELECT pg_advisory_unlock(%s)", (number,))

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

    def add_order(self, number: int, draft_no: int, needs: Needs, price: Price):
        """Store the accepted quote. Running this twice makes one order."""
        new = self.conn.execute(
            "INSERT INTO orders (request_id, draft_no, deliver_by, town, delivery, net, vat, total)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (request_id) DO NOTHING",
            (number, draft_no, needs.deliver_by, needs.delivery_town, price.delivery, price.net,
             price.vat, price.total))
        if new.rowcount == 0:
            return
        for line in price.lines:
            self.conn.execute(
                "INSERT INTO order_lines VALUES (%s, %s, %s, %s, %s, %s, %s)"
                # The same product twice in one email: add the lines together.
                " ON CONFLICT (request_id, sku) DO UPDATE SET"
                " quantity = order_lines.quantity + excluded.quantity,"
                " total = order_lines.total + excluded.total",
                (number, line.product.sku, line.product.name, line.quantity, line.product.price,
                 line.discount_percent, line.total))

    def order(self, number: int) -> dict | None:
        return self.conn.execute("SELECT * FROM orders WHERE request_id = %s", (number,)).fetchone()

    def order_lines(self, number: int) -> list[dict]:
        return self.conn.execute(
            "SELECT * FROM order_lines WHERE request_id = %s ORDER BY sku", (number,)).fetchall()

    def sent(self, number: int) -> list[dict]:
        return self.conn.execute(
            "SELECT * FROM outbox WHERE request_id = %s ORDER BY draft_no", (number,)).fetchall()

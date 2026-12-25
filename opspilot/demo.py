"""The public demo: accounts, example emails, and one prepared request for each new visitor."""

import json
from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import psycopg

from .catalogue import PROJECT, load_catalogue
from .orchestrator import Orchestrator, Workers, open_orchestrator
from .pricer import calculate
from .reader import Item, Needs, check
from .replies import Reply
from .users import User
from .writer import write_email

PASSWORD = "opspilot-demo"  # public on purpose: these accounts only see sample data
ACCOUNTS = [
    User("tom@oakroom.example", "Tom", "sales"),
    User("nina@oakroom.example", "Nina", "manager"),
    User("petra@oakroom.example", "Petra", "finance"),
]


def example(name: str) -> str:
    return (PROJECT / "data" / "emails" / f"{name}.txt").read_text(encoding="utf-8")


PREPARED = """From: Paul Krüger <paul.krueger@studio-nord.example>
Subject: Furniture for two meeting rooms

Hi,

we are setting up two meeting rooms in our Berlin office. In total we need 2 white meeting
tables and 16 black office chairs by {day}. Please make us an offer.

Paul Krüger
"""


def prepare(database_url: str, visitor: str) -> int:
    """Put one finished draft on Nina's desk, so that a new visitor has something to decide.

    It takes the normal route, but the two AI answers are prepared: it costs no AI call.
    """
    today = date.today()
    by = today + timedelta(days=75)
    email = PREPARED.format(day=f"{by.day} {by:%B}")

    def read(text, *_):
        return check(Needs(
            is_quote_request=True, contact_name="Paul Krüger", deliver_by=by, delivery_town="Berlin",
            items=[Item(product="meeting table", quantity=2, details="white",
                        quote="2 white meeting tables"),
                   Item(product="office chair", quantity=16, details="black",
                        quote="16 black office chairs")]), text, today)

    def price(reading):
        with psycopg.connect(database_url) as conn:
            return calculate(reading, load_catalogue(conn), today)

    letter = json.dumps({"opening": "Thank you for your request. Two new meeting rooms sound like a great project.",
                         "closing": "We look forward to hearing from you."})
    answer = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=letter))])
    pretend_ai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: answer)))

    def write(text, reading, priced, number, comment):
        return write_email(pretend_ai, text, reading, priced, today, number, comment)

    workers = Workers(read, price, write, lambda *_: Reply(decision="other"))
    with open_orchestrator(database_url, workers) as office:
        number = arrive(office, email, visitor)
        office.run(number)
        return number


def forget_old_visits(database_url: str, days: int = 7) -> int:
    """Delete what visitors typed, a week after their last click. Returns how many requests."""
    with open_orchestrator(database_url) as office:
        old = [row["id"] for row in office.book.conn.execute(
            "SELECT id FROM requests WHERE visitor IS NOT NULL"
            " AND updated_at < now() - make_interval(days => %s)", (days,))]
        for number in old:
            office.forget(number)
    return len(old)


def arrive(office: Orchestrator, email: str, visitor: str) -> int:
    """In the demo, the same example may arrive again and again."""
    number, _ = office.receive(email, date.today(), message_id=str(uuid4()), visitor=visitor)
    return number

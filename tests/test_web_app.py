"""Tests for the web app: Streamlit runs the real pages, only the AI is a pretend one."""

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from streamlit.testing.v1 import AppTest

from opspilot.demo import ACCOUNTS, PASSWORD, prepare
from opspilot.orchestrator import open_orchestrator
from opspilot.users import save_user, sign_in

APP = str(Path(__file__).parent.parent / "ui" / "app.py")

HOTEL = {"is_quote_request": True, "company": "Hotel Seeblick", "contact_name": "Clara Weiss",
         "items": [{"product": "dining chair", "quantity": 40, "details": "oak",
                    "quote": "40 dining\nchairs in oak"},
                   {"product": "table", "quantity": 10, "details": "square", "quote": "10 square tables"}],
         "deliver_by": "2099-03-01", "delivery_place": None, "delivery_town": "Konstanz"}
CAFE = {"is_quote_request": True, "contact_name": "Jonas Berg",
        "items": [{"product": "bar stool", "quantity": None, "quote": "some bar stools"},
                  {"product": "table", "quantity": 6, "details": "small round",
                   "quote": "6 small round tables"}]}
FULL = {**CAFE, "deliver_by": "2099-03-15", "delivery_town": "Ulm", "items": [
    {"product": "bar stool", "quantity": 8, "details": "black metal", "quote": "8 bar stools in black metal"},
    CAFE["items"][1]]}


def pretend_ai(**call):
    """Answers like the real AI in our live runs."""
    system, text = call["messages"][0]["content"], call["messages"][1]["content"]
    if "You write for the sales team" in system:
        answer = {"opening": "Thank you for your email about your plans.", "closing": "We look forward to it."}
    elif "customer's reply" in system:
        answer = ({"decision": "accept", "quote": "We accept your quote"} if "We accept your quote" in text
                  else {"decision": "other", "quote": "15% off"})
    elif "Seeblick" in text:
        answer = HOTEL
    elif "Nordlicht" in text:
        answer = FULL if "in Ulm" in text else CAFE
    else:
        answer = {"is_quote_request": False}
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])


@pytest.fixture(autouse=True)
def demo(database, database_url, monkeypatch):
    for user in ACCOUNTS:
        save_user(database, user, PASSWORD)
    database.commit()
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("SENTINEL_URL", "http://not-used.example")  # so the app does not start its own
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=pretend_ai)))
    monkeypatch.setattr("opspilot.orchestrator.connect", lambda: client)
    monkeypatch.setattr("opspilot.pricing_agent.connect", lambda: client)


def click(app, label):
    button = next(b for b in app.button if label in b.label)
    button.click().run(timeout=30)
    assert not app.exception
    return app


def start(name="Tom"):
    app = AppTest.from_file(APP, default_timeout=30).run()
    return click(app, f"Sign in as {name}")


def become(app, name):
    click(app, "Sign out")
    return click(app, f"Sign in as {name}")


def page(app) -> str:
    texts = [e.value for kind in ("title", "markdown", "code", "success", "error", "warning", "info", "subheader")
             for e in getattr(app, kind)]
    return "\n".join([*texts, *(e.label for e in app.expander)])


def test_form_first_then_the_demo_accounts():
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert [t.label for t in app.text_input] == ["Email", "Password"]
    assert [b.label for b in app.button][-3:] == ["Sign in as Tom", "Sign in as Nina", "Sign in as Petra"]


def test_wrong_password_and_unknown_person(database):
    assert sign_in(database, "nina@oakroom.example", "wrong") is None
    assert sign_in(database, "nobody@oakroom.example", PASSWORD) is None
    assert sign_in(database, " Nina@oakroom.example ", PASSWORD).role == "manager"
    assert PASSWORD not in str(database.execute("SELECT * FROM users").fetchall())


def test_the_whole_story_from_email_to_order():
    app = click(start("Tom"), "A hotel")
    assert "waiting for approval" in page(app) and "6,431.36 EUR" in page(app)
    app = become(app, "Nina")
    assert "Quote · request" in page(app)
    click(app, "Approve and send")          # the newest one: the hotel
    app = become(app, "Tom")
    assert "quote sent" in page(app)
    click(app, "👍 Yes")
    app = become(app, "Nina")
    assert "Order confirmation · request" in page(app)
    click(app, "Approve and send")
    assert "📦 **Order" in page(app) and "order created" in page(app)


def test_questions_and_answer():
    app = become(click(start("Tom"), "A café"), "Nina")
    assert "Questions to the customer" in page(app)
    app = become(click(app, "Approve and send"), "Tom")
    click(app, "Send a complete answer")
    assert "1,682.66 EUR" in page(app)


def test_yes_but_goes_to_a_person():
    app = become(start("Nina"), "Nina")
    app = become(click(app, "Approve and send"), "Tom")
    click(app, "Yes, but")
    assert "give to a person" in page(app)


def test_fire_drill():
    app = start("Tom")
    app.toggle[0].set_value(True)
    click(app, "A hotel")
    assert "The finished steps are saved." in page(app)
    app.toggle[0].set_value(False)
    click(app, "Repair and continue")
    assert "waiting for approval" in page(app) and "Reader              found 2 products" in page(app)


def test_change_and_reject():
    app = start("Nina")
    comment = next(t for t in app.text_input if t.label == "Your comment")
    comment.set_value("Wish them luck")
    click(app, "Ask for a change")
    assert "Quote · request" in page(app)
    click(app, "Reject")
    assert "Nothing is waiting for you" in page(app) and "rejected" in page(app)
    # A change needs a comment. (The prepared request is gone, so look at a new one.)
    app = become(click(become(app, "Tom"), "A hotel"), "Nina")
    click(app, "Ask for a change")
    assert "Please write what should be changed" in page(app)


def test_visitors_do_not_see_each_other(database):
    first, second = click(start("Tom"), "A hotel"), start("Tom")
    assert "Chairs and tables for our breakfast room" in page(first)
    assert "breakfast room" not in page(second)
    assert first.session_state.visitor != second.session_state.visitor


def test_text_from_strangers_is_never_formatted():
    app = start("Tom")
    app.text_area[0].set_value("Look: ![x](http://evil.example/x.png) **bold**")
    click(app, "Send")
    assert not any("evil.example" in m.value for m in app.markdown)
    assert any("evil.example" in c.value for c in app.code)


def test_actions_are_limited():
    app = start("Tom")
    app.session_state.actions = 20
    click(app, "A hotel")
    assert "allows 20 AI actions" in page(app)


def test_petra_asks_the_pricing_agent(monkeypatch):
    def reader(**call):
        text = call["messages"][1]["content"]
        answer = {"is_quote_request": True, "deliver_by": "2099-03-01",
                  "delivery_town": "Hamburg" if "Hamburg" in text else None,
                  "items": [{"product": "office chair", "quantity": 12, "quote": "12 office chairs"},
                            {"product": "office desk", "quantity": 12, "quote": "12 office desks"}]}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=reader)))
    monkeypatch.setattr("opspilot.pricing_agent.connect", lambda: client)
    app = click(start("Petra"), "Ask the pricing agent")
    assert "To which town should we deliver?" in page(app)
    next(t for t in app.text_input if t.label == "Your answer").set_value("Hamburg")
    click(app, "Send the answer")
    assert "4,947.07 EUR" in page(app) and "YES, it fits. 52.93 EUR" in page(app)


def test_visitor_number_is_stored(database, database_url):
    visitor = uuid4().hex
    number = prepare(database_url, visitor)
    row = database.execute("SELECT status, visitor FROM requests WHERE id = %s", (number,)).fetchone()
    database.commit()
    assert row == ("waiting for approval", visitor)
    with open_orchestrator(database_url) as office:
        assert office.progress(number)[0]["draft"]["notes"] == []  # nothing strange for a new visitor

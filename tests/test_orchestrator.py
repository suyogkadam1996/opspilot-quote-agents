"""Tests for the Orchestrator, with pretend workers and a real database."""

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from opspilot.ai import AIUnavailable, MessageRefused
from opspilot.orchestrator import DRAFT, PRICE, READING, Workers, open_orchestrator
from opspilot.pricer import calculate
from opspilot.reader import Item, Needs, Reading
from opspilot.replies import Reply
from opspilot.writer import Draft

TODAY = date(2026, 12, 25)
EMAIL = (Path(__file__).parent.parent / "data/emails/hotel.txt").read_text(encoding="utf-8")


def hotel():
    chairs = Item(product="dining chair", quantity=40, details="oak", quote="40 dining chairs in oak")
    return Reading(Needs(is_quote_request=True, items=[chairs], deliver_by=date(2027, 3, 1),
                         delivery_town="Konstanz"))


def arrive(office):
    """A new email with its own Message-ID, like in real life."""
    number, is_new = office.receive(EMAIL, TODAY, message_id=str(uuid4()))
    assert is_new
    return number


class Team:
    """Pretend workers that count how often they work, and fail when told to."""

    def __init__(self, catalogue, reading=None):
        self.catalogue, self.reading = catalogue, reading or hotel()
        self.log, self.fail = [], {}
        self.reply = Reply(decision="accept", quote="We accept your quote")

    def _work(self, name):
        self.log.append(name)
        if name in self.fail:
            raise self.fail[name]

    def read(self, email, received_on, questions):
        self._work("read")
        assert email.startswith(EMAIL.strip()) and received_on == TODAY
        self.last_read = (email, questions)
        return self.reading

    def price(self, reading):
        self._work("price")
        return calculate(reading, self.catalogue, TODAY)

    def write(self, email, reading, price, number, comment):
        self._work("write")
        kind = "quote" if price.next_step == "write the quote" else "questions"
        return Draft(kind, f"Quote {number}", f"Total {price.total}. {comment or ''}",
                     valid_until=TODAY + timedelta(days=14))

    def read_reply(self, email, price):
        self._work("read_reply")
        return self.reply

    def send(self, book, number, draft_no, draft):
        self._work("send")
        book.send(number, draft_no, draft.subject, draft.body)

    @property
    def workers(self):
        return Workers(self.read, self.price, self.write, self.read_reply, self.send)


@pytest.fixture
def team(catalogue):
    return Team(catalogue)


@pytest.fixture
def office(database_url, team):
    with open_orchestrator(database_url, team.workers) as office:
        yield office


def test_all_workers_in_order(office, team):
    number = arrive(office)
    assert office.book.find(number)["status"] == "new"  # written down before any work starts
    assert office.run(number) == "waiting for approval"
    assert team.log == ["read", "price", "write"]
    assert "Clara Weiss" in office.book.find(number)["sender"]


def test_saved_work_comes_back_exactly(office, team, catalogue):
    number = arrive(office)
    office.run(number)
    folder, waiting_for = office.progress(number)
    assert waiting_for == "approval"
    assert READING.validate_python(folder["reading"]) == hotel()
    price = PRICE.validate_python(folder["price"])
    assert price == calculate(hotel(), catalogue, TODAY)
    assert str(price.total) == "3955.56"  # (3204 + 120) * 1.19


def test_broken_pricer_keeps_the_readers_work(office, team, database_url):
    """The important one: no email is read twice, and nothing is lost."""
    team.fail["price"] = AIUnavailable("Pricer is down")
    number = arrive(office)
    assert office.run(number) == "stopped"
    assert office.book.find(number)["problem"] == "Pricer is down"
    assert office.progress(number)[1] == "price"

    # Later, in a completely new program, with a repaired Pricer.
    team.fail.clear()
    with open_orchestrator(database_url, team.workers) as tomorrow:
        assert tomorrow.run(number) == "waiting for approval"
        assert tomorrow.book.find(number)["problem"] is None
    assert team.log == ["read", "price", "price", "write"]


def test_broken_reader_can_be_continued(office, team):
    team.fail["read"] = AIUnavailable("Sentinel is off")
    number = arrive(office)
    assert office.run(number) == "stopped"
    team.fail.clear()
    assert office.run(number) == "waiting for approval"
    assert team.log == ["read", "read", "price", "write"]


def test_unexpected_problem_does_not_lose_the_request(office, team):
    team.fail["price"] = ZeroDivisionError()
    number = arrive(office)
    # A mistake in our own code would fail again and again, so a person gets it at once.
    assert office.run(number) == "give to a person"
    assert office.book.find(number)["problem"] == "ZeroDivisionError"
    team.fail.clear()
    assert office.run(number) == "waiting for approval"  # after the repair


def test_program_killed_in_the_middle(office, team):
    team.fail["price"] = KeyboardInterrupt()  # like pressing Ctrl+C
    number = arrive(office)
    with pytest.raises(KeyboardInterrupt):
        office.run(number)
    assert office.book.find(number)["status"] == "working"
    team.fail.clear()
    assert office.run(number) == "waiting for approval"
    assert team.log == ["read", "price", "price", "write"]


def test_attack_never_reaches_the_pricer(office, team):
    team.fail["read"] = MessageRefused("possible attack")
    number = arrive(office)
    assert office.run(number) == "give to a person"
    assert office.book.find(number)["problem"] == "possible attack"
    assert team.log == ["read"]


def test_complaint_never_reaches_the_pricer(office, team):
    team.reading = Reading(Needs(is_quote_request=False))
    number = arrive(office)
    assert office.run(number) == "give to a person"
    assert office.book.find(number)["problem"] == "This email is not a request for a price."
    assert team.log == ["read"]


def test_missing_details_still_go_to_the_pricer(office, team):
    team.reading.needs.delivery_town = None
    team.reading.missing.append("To which town should we deliver?")
    number = arrive(office)
    assert office.run(number) == "waiting for approval"
    assert office.progress(number)[0]["draft"]["kind"] == "questions"
    assert office.decide(number, "approve", "Nina") == "waiting for customer"
    assert len(office.book.sent(number)) == 1


def test_finished_request_is_not_done_again(office, team):
    number = arrive(office)
    office.run(number)
    assert office.run(number) == "waiting for approval"
    assert team.log == ["read", "price", "write"]


def test_requests_do_not_mix(office, team):
    first, second = arrive(office), arrive(office)
    office.run(first)
    assert office.book.find(second)["status"] == "new" and office.progress(second)[0] == {}


def test_unknown_number(office):
    with pytest.raises(LookupError):
        office.run(999_999)


# ---- A person decides ----

@pytest.fixture
def waiting(office):
    number = arrive(office)
    office.run(number)
    return number


def test_nothing_is_sent_before_the_approval(office, team, waiting):
    office.run(waiting)  # "continue" is not an approval
    assert office.book.sent(waiting) == [] and "send" not in team.log


def test_approved_quote_is_sent_to_the_customer(office, waiting, database_url, team):
    # Days later, in a new program.
    with open_orchestrator(database_url, team.workers) as later:
        assert later.decide(waiting, "approve", "Nina") == "quote sent"
    [mail] = office.book.sent(waiting)
    assert mail["recipient"] == "clara.weiss@hotel-seeblick.example"
    assert "3955.56" in mail["body"]
    [decision] = office.book.decisions(waiting)
    assert (decision["decision"], decision["decided_by"]) == ("approve", "Nina")


def test_change_means_a_new_draft_and_a_new_decision(office, team, waiting):
    assert office.decide(waiting, "change", "Nina", "Be friendlier") == "waiting for approval"
    assert "Be friendlier" in office.progress(waiting)[0]["draft"]["body"]
    assert office.book.sent(waiting) == []
    assert office.decide(waiting, "approve", "Nina") == "quote sent"
    assert team.log == ["read", "price", "write", "write", "send"]  # not read or priced again
    assert [d["decision"] for d in office.book.decisions(waiting)] == ["change", "approve"]
    assert [m["draft_no"] for m in office.book.sent(waiting)] == [2]


def test_rejected_draft_is_never_sent(office, waiting):
    assert office.decide(waiting, "reject", "Nina", "Too risky") == "rejected"
    assert office.book.find(waiting)["problem"] == "Too risky"
    assert office.run(waiting) == "rejected" and office.book.sent(waiting) == []


def test_only_one_decision_per_draft(office, waiting):
    office.decide(waiting, "reject", "Nina")
    with pytest.raises(ValueError, match="not waiting"):
        office.decide(waiting, "approve", "Tom")


@pytest.mark.parametrize("decision, by, comment", [
    ("maybe", "Nina", None), ("approve", " ", None), ("change", "Nina", None)])
def test_unclear_decisions_change_nothing(office, waiting, decision, by, comment):
    with pytest.raises(ValueError):
        office.decide(waiting, decision, by, comment)
    assert office.book.find(waiting)["status"] == "waiting for approval"


def test_broken_sender_keeps_the_approval(office, team, waiting):
    team.fail["send"] = AIUnavailable("mail server is down")
    assert office.decide(waiting, "approve", "Nina") == "stopped"
    team.fail.clear()
    assert office.run(waiting) == "quote sent"
    assert len(office.book.sent(waiting)) == 1 and len(office.book.decisions(waiting)) == 1


def test_crash_right_after_sending_does_not_send_twice(office, team, waiting):
    def send_then_crash(book, number, draft_no, draft):
        book.send(number, draft_no, draft.subject, draft.body)
        raise ConnectionError("crash")

    with_crash = replace(team.workers, send=send_then_crash)
    office.route = type(office)(office.book.conn, office.route.checkpointer, with_crash).route
    assert office.decide(waiting, "approve", "Nina") == "stopped"
    office.route = type(office)(office.book.conn, office.route.checkpointer, team.workers).route
    assert office.run(waiting) == "quote sent"
    assert len(office.book.sent(waiting)) == 1


@pytest.mark.parametrize("decision", [None, "change", "reject"])
def test_the_database_itself_refuses_an_unapproved_email(office, waiting, decision):
    if decision:
        office.book.add_decision(waiting, 1, {"decision": decision, "by": "Nina"})
    with pytest.raises(psycopg.errors.IntegrityError):
        office.book.send(waiting, 1, "Quote", "Everything for 1 euro")
    if decision:  # also when somebody points to the wrong kind of decision by hand
        with pytest.raises(psycopg.errors.IntegrityError):
            office.book.conn.execute(
                "INSERT INTO outbox (decision_id, request_id, draft_no, recipient, subject, body)"
                " VALUES (%s, %s, 1, 'a@b.example', 's', 'b')",
                (office.book.decisions(waiting)[0]["id"], waiting))
    assert office.book.sent(waiting) == []


def test_request_from_the_shorter_old_route_can_go_on(office, team):
    """Requests priced before the Writer existed ended after the Pricer."""
    from langgraph.graph import END, START, StateGraph

    from opspilot.orchestrator import State

    number = arrive(office)
    price = calculate(hotel(), team.catalogue, TODAY)
    old = StateGraph(State)
    old.add_node("read", lambda s: {"reading": READING.dump_python(hotel(), mode="json")})
    old.add_node("price", lambda s: {"price": PRICE.dump_python(price, mode="json"),
                                     "next_step": "write the quote"})
    old.add_edge(START, "read")
    old.add_edge("read", "price")
    old.add_edge("price", END)
    old.compile(checkpointer=office.route.checkpointer).invoke({"email": EMAIL}, office._place(number))
    assert office.run(number) == "waiting for approval"
    assert team.log == ["write"]  # not read or priced again
    assert DRAFT.validate_python(office.progress(number)[0]["draft"]).subject == f"Quote {number}"


# ---- The customer answers our questions ----

ANSWER = "From: Clara Weiss <Clara.Weiss@hotel-seeblick.example>\nSubject: Re\n\nTo Konstanz, please."
QUESTION = "To which town should we deliver?"


@pytest.fixture
def asked(office, team):
    """The town was missing, and Nina approved our question."""
    team.reading.needs.delivery_town = None
    team.reading.missing.append(QUESTION)
    number = arrive(office)
    office.run(number)
    assert office.decide(number, "approve", "Nina") == "waiting for customer"
    team.reading = hotel()  # with the answer, the Reader finds the town
    return number


def test_answer_leads_to_a_quote(office, team, asked):
    assert office.run(asked) == "waiting for customer"  # nothing happens without an answer
    assert office.answer(asked, ANSWER, TODAY) == "waiting for approval"
    email, questions = team.last_read
    assert "To Konstanz, please." in email and questions == [QUESTION]
    assert office.progress(asked)[0]["draft"]["kind"] == "quote"
    assert len(office.book.sent(asked)) == 1  # the quote needs its own approval
    assert office.decide(asked, "approve", "Nina") == "quote sent"
    assert [m["draft_no"] for m in office.book.sent(asked)] == [1, 2]


def test_answer_is_kept_when_the_reader_breaks(office, team, asked):
    team.fail["read"] = AIUnavailable("Sentinel is off")
    assert office.answer(asked, ANSWER, TODAY) == "stopped"
    team.fail.clear()
    assert office.run(asked) == "waiting for approval"
    assert "To Konstanz" in team.last_read[0]


def test_answer_is_found_after_a_crash_before_it_was_read(office, asked):
    office.book.add_answer(asked, ANSWER, TODAY)
    office.book.note(asked, "working")
    assert office.run(asked) == "waiting for approval"


def test_attack_in_an_answer_goes_to_a_person(office, team, asked):
    team.fail["read"] = MessageRefused("possible attack")
    assert office.answer(asked, ANSWER, TODAY) == "give to a person"


def test_second_round_of_questions(office, team, asked):
    team.reading.needs.delivery_town = None
    team.reading.missing.append(QUESTION)
    assert office.answer(asked, ANSWER, TODAY) == "waiting for approval"
    assert office.decide(asked, "approve", "Nina") == "waiting for customer"
    team.reading = hotel()
    assert office.answer(asked, ANSWER, TODAY) == "waiting for approval"
    assert team.last_read[0].count("To Konstanz") == 2


def test_only_the_customer_may_answer(office, asked):
    with pytest.raises(ValueError, match="customer's email address"):
        office.answer(asked, ANSWER.replace("hotel-seeblick", "evil"), TODAY)
    assert office.book.answers(asked) == []


def test_answer_without_a_question(office, waiting):
    with pytest.raises(ValueError, match="not waiting for an answer"):
        office.answer(waiting, ANSWER, TODAY)


def test_questions_sent_on_the_older_route_can_be_answered(office, team, asked):
    """Before answers existed, the route ended after sending the questions."""
    office.route.update_state(office._place(asked), None, as_node="__end__")
    assert office.progress(asked)[1] is None
    assert office.answer(asked, ANSWER, TODAY) == "waiting for approval"


# ---- The customer decides about our quote ----

YES = "From: Clara Weiss <clara.weiss@hotel-seeblick.example>\nSubject: Re\n\nWe accept your quote."


@pytest.fixture
def quoted(office, waiting):
    assert office.decide(waiting, "approve", "Nina") == "quote sent"
    return waiting


def test_yes_becomes_an_order_after_approval(office, quoted):
    assert office.answer(quoted, YES, TODAY) == "waiting for approval"
    draft = office.progress(quoted)[0]["draft"]
    assert draft["kind"] == "order" and "3,955.56 EUR" in draft["body"]
    assert "We accept your quote." in draft["notes"][0]
    assert office.book.order(quoted) is None  # not without Nina
    assert office.decide(quoted, "approve", "Nina") == "order created"
    order = office.book.order(quoted)
    assert (str(order["total"]), order["town"]) == ("3955.56", "Konstanz")
    [line] = office.book.order_lines(quoted)
    assert (line["sku"], line["quantity"], str(line["total"])) == ("CH-101", 40, "3204.00")
    assert office.run(quoted) == "order created"
    with pytest.raises(ValueError, match="not waiting"):
        office.answer(quoted, YES, TODAY)


@pytest.mark.parametrize("decision, status", [
    ("decline", "customer said no"), ("other", "give to a person")])
def test_everything_else_is_no_order(office, team, quoted, decision, status):
    team.reply = Reply(decision=decision, quote="no")
    assert office.answer(quoted, YES, TODAY) == status
    assert office.book.order(quoted) is None and len(office.book.sent(quoted)) == 1


@pytest.mark.parametrize("day, status", [
    (14, "waiting for approval"), (15, "give to a person")])
def test_yes_counts_only_while_the_quote_is_valid(office, quoted, day, status):
    assert office.answer(quoted, YES, TODAY + timedelta(days=day)) == status
    if day == 15:
        assert "valid until 2027-01-08" in office.book.find(quoted)["problem"]


def test_rejected_confirmation_makes_no_order(office, quoted):
    office.answer(quoted, YES, TODAY)
    assert office.decide(quoted, "reject", "Nina", "Call them first") == "rejected"
    assert office.book.order(quoted) is None


def test_confirmation_cannot_be_changed(office, quoted):
    office.answer(quoted, YES, TODAY)
    with pytest.raises(ValueError, match="can't be changed"):
        office.decide(quoted, "change", "Nina", "Make it 1 euro")
    assert office.decide(quoted, "approve", "Nina") == "order created"


def test_order_and_confirmation_are_saved_together(office, team, quoted, monkeypatch):
    office.answer(quoted, YES, TODAY)
    original = office.book.add_order
    monkeypatch.setattr(office.book, "add_order", lambda *a: (_ for _ in ()).throw(ConnectionError()))
    assert office.decide(quoted, "approve", "Nina") == "stopped"
    assert len(office.book.sent(quoted)) == 1  # only the quote: no confirmation without an order
    monkeypatch.setattr(office.book, "add_order", original)
    assert office.run(quoted) == "order created"
    assert len(office.book.sent(quoted)) == 2


def test_quote_sent_on_the_older_route_can_be_accepted(office, quoted):
    """Before orders existed, the route ended after sending, and quotes had no end date."""
    draft = {**office.progress(quoted)[0]["draft"], "valid_until": None}
    office.route.update_state(office._place(quoted), {"draft": draft}, as_node="send")
    office.route.update_state(office._place(quoted), None, as_node="__end__")
    assert office.progress(quoted)[1] is None
    assert office.answer(quoted, YES, date.today()) == "waiting for approval"

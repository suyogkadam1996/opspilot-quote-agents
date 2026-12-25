"""Tests for the Orchestrator, with pretend workers and a real database."""

from datetime import date
from pathlib import Path

import pytest

from opspilot.ai import AIUnavailable, MessageRefused
from opspilot.orchestrator import PRICE, READING, Workers, open_orchestrator
from opspilot.pricer import calculate
from opspilot.reader import Item, Needs, Reading

TODAY = date(2026, 12, 25)
EMAIL = (Path(__file__).parent.parent / "data/emails/hotel.txt").read_text(encoding="utf-8")


def hotel():
    chairs = Item(product="dining chair", quantity=40, details="oak", quote="40 dining chairs in oak")
    return Reading(Needs(is_quote_request=True, items=[chairs], deliver_by=date(2027, 3, 1),
                         delivery_town="Konstanz"))


class Team:
    """Pretend workers that count how often they work, and fail when told to."""

    def __init__(self, catalogue, reading=None):
        self.catalogue, self.reading = catalogue, reading or hotel()
        self.log, self.fail = [], {}

    def _work(self, name):
        self.log.append(name)
        if name in self.fail:
            raise self.fail[name]

    def read(self, email, received_on):
        self._work("read")
        assert email == EMAIL and received_on == TODAY
        return self.reading

    def price(self, reading):
        self._work("price")
        return calculate(reading, self.catalogue, TODAY)


@pytest.fixture
def team(catalogue):
    return Team(catalogue)


@pytest.fixture
def office(database_url, team):
    with open_orchestrator(database_url, Workers(team.read, team.price)) as office:
        yield office


def test_all_workers_in_order(office, team):
    number = office.receive(EMAIL, TODAY)
    assert office.find(number)["status"] == "new"  # written down before any work starts
    assert office.run(number) == "write the quote"
    assert team.log == ["read", "price"]
    assert "Clara Weiss" in office.find(number)["sender"]


def test_saved_work_comes_back_exactly(office, team, catalogue):
    number = office.receive(EMAIL, TODAY)
    office.run(number)
    folder, waiting_for = office.progress(number)
    assert waiting_for is None
    assert READING.validate_python(folder["reading"]) == hotel()
    price = PRICE.validate_python(folder["price"])
    assert price == calculate(hotel(), catalogue, TODAY)
    assert str(price.total) == "3955.56"  # (3204 + 120) * 1.19


def test_broken_pricer_keeps_the_readers_work(office, team, database_url):
    """The important one: no email is read twice, and nothing is lost."""
    team.fail["price"] = AIUnavailable("Pricer is down")
    number = office.receive(EMAIL, TODAY)
    assert office.run(number) == "stopped"
    assert office.find(number)["problem"] == "Pricer is down"
    assert office.progress(number)[1] == "price"

    # Later, in a completely new program, with a repaired Pricer.
    team.fail.clear()
    with open_orchestrator(database_url, Workers(team.read, team.price)) as tomorrow:
        assert tomorrow.run(number) == "write the quote"
        assert tomorrow.find(number)["problem"] is None
    assert team.log == ["read", "price", "price"]


def test_broken_reader_can_be_continued(office, team):
    team.fail["read"] = AIUnavailable("Sentinel is off")
    number = office.receive(EMAIL, TODAY)
    assert office.run(number) == "stopped"
    team.fail.clear()
    assert office.run(number) == "write the quote"
    assert team.log == ["read", "read", "price"]


def test_unexpected_problem_does_not_lose_the_request(office, team):
    team.fail["price"] = ZeroDivisionError()
    number = office.receive(EMAIL, TODAY)
    assert office.run(number) == "stopped"
    assert office.find(number)["problem"] == "ZeroDivisionError"


def test_program_killed_in_the_middle(office, team):
    team.fail["price"] = KeyboardInterrupt()  # like pressing Ctrl+C
    number = office.receive(EMAIL, TODAY)
    with pytest.raises(KeyboardInterrupt):
        office.run(number)
    assert office.find(number)["status"] == "working"
    team.fail.clear()
    assert office.run(number) == "write the quote"
    assert team.log == ["read", "price", "price"]


def test_attack_never_reaches_the_pricer(office, team):
    team.fail["read"] = MessageRefused("possible attack")
    number = office.receive(EMAIL, TODAY)
    assert office.run(number) == "give to a person"
    assert office.find(number)["problem"] == "possible attack"
    assert team.log == ["read"]


def test_complaint_never_reaches_the_pricer(office, team):
    team.reading = Reading(Needs(is_quote_request=False))
    number = office.receive(EMAIL, TODAY)
    assert office.run(number) == "give to a person"
    assert office.find(number)["problem"] == "This email is not a request for a price."
    assert team.log == ["read"]


def test_missing_details_still_go_to_the_pricer(office, team):
    team.reading.needs.delivery_town = None
    team.reading.missing.append("To which town should we deliver?")
    assert office.run(office.receive(EMAIL, TODAY)) == "ask the customer"
    assert team.log == ["read", "price"]


def test_finished_request_is_not_done_again(office, team):
    number = office.receive(EMAIL, TODAY)
    office.run(number)
    assert office.run(number) == "write the quote"
    assert team.log == ["read", "price"]


def test_requests_do_not_mix(office, team):
    first, second = office.receive(EMAIL, TODAY), office.receive(EMAIL, TODAY)
    office.run(first)
    assert office.find(second)["status"] == "new" and office.progress(second)[0] == {}


def test_unknown_number(office):
    with pytest.raises(LookupError):
        office.run(999_999)

"""Tests for the unhappy days: repeats, double emails, crashes, and two workers at once."""

import threading
from uuid import uuid4

import pytest
from test_orchestrator import (  # noqa: F401  (office, team are fixtures)
    EMAIL,
    TODAY,
    arrive,
    office,
    team,
)

from opspilot.ai import AIUnavailable
from opspilot.book import WAITS, Busy
from opspilot.orchestrator import open_orchestrator


@pytest.fixture(autouse=True)
def nothing_else_is_due(database, office):  # noqa: F811
    office.book.conn.execute("UPDATE requests SET status = 'rejected' WHERE status IN"
                             " ('new', 'working', 'stopped')")


def time_passes(office, number):  # noqa: F811
    office.book.conn.execute(
        "UPDATE requests SET next_try_at = now() - interval '1 second' WHERE id = %s", (number,))


def test_worker_does_new_requests_by_itself(office):  # noqa: F811
    first, second = arrive(office), arrive(office)
    assert list(office.work()) == [
        (first, "waiting for approval"), (second, "waiting for approval")]
    assert list(office.work()) == []  # waiting for a person is not work


def test_worker_waits_and_then_tries_again(office, team):  # noqa: F811
    team.fail["price"] = AIUnavailable("down")
    number = arrive(office)
    assert list(office.work()) == [(number, "stopped")]
    assert list(office.work()) == []  # not at once: the pause is not over
    team.fail.clear()
    time_passes(office, number)
    assert list(office.work()) == [(number, "waiting for approval")]
    assert team.log == ["read", "price", "price", "write"]
    row = office.book.find(number)
    assert (row["attempts"], row["next_try_at"], row["problem"]) == (0, None, None)


def test_pauses_get_longer_and_then_a_person_takes_over(office, team):  # noqa: F811
    team.fail["read"] = AIUnavailable("down")
    number = arrive(office)
    for wait in WAITS:
        assert list(office.work()) == [(number, "stopped")]
        planned = office.book.conn.execute(
            "SELECT round(extract(epoch FROM next_try_at - updated_at)) AS s FROM requests"
            " WHERE id = %s", (number,)).fetchone()["s"]
        assert planned == wait
        time_passes(office, number)
    assert list(office.work()) == [(number, "give to a person")]
    assert office.book.find(number)["problem"] == "Failed 6 times. down"
    assert list(office.work()) == []
    team.fail.clear()  # repaired: a person can still continue it
    assert office.run(number) == "waiting for approval"


def test_program_that_always_crashes_does_not_go_on_forever(office, team):  # noqa: F811
    team.fail["read"] = KeyboardInterrupt()
    number = arrive(office)
    for _ in range(len(WAITS) + 1):
        with pytest.raises(KeyboardInterrupt):
            list(office.work())
    assert list(office.work()) == [(number, "give to a person")]
    assert len(team.log) == len(WAITS) + 1


def test_approved_quote_is_sent_later_when_sending_fails(office, team):  # noqa: F811
    team.fail["send"] = ConnectionError("mail server is down")
    number = arrive(office)
    office.run(number)
    assert office.decide(number, "approve", "Nina") == "stopped"
    team.fail.clear()
    time_passes(office, number)
    assert list(office.work()) == [(number, "quote sent")]
    assert len(office.book.sent(number)) == 1


def test_same_email_twice_is_one_request(office):  # noqa: F811
    email = EMAIL.replace("Subject:", f"Message-ID: <{uuid4()}@mail.example>\nSubject:")
    first, is_new = office.receive(email, TODAY)
    assert is_new
    assert office.receive(email, TODAY) == (first, False)


def test_same_text_without_message_id(office):  # noqa: F811
    email = EMAIL + str(uuid4())
    first, _ = office.receive(email, TODAY)
    assert office.receive(email, TODAY) == (first, False)
    assert office.receive(email, TODAY.replace(day=26))[1]  # another day: a new request


def test_two_programs_never_work_on_the_same_request(office, team, database_url):  # noqa: F811
    """The first program is in the middle of reading when a second one arrives."""
    started, go_on = threading.Event(), threading.Event()
    original = team.read

    def slow_read(*args):
        started.set()
        assert go_on.wait(5)
        return original(*args)

    team.read = slow_read
    number, result = arrive(office), []

    def first_program():
        with open_orchestrator(database_url, team.workers) as other:
            result.append(other.run(number))

    thread = threading.Thread(target=first_program)
    thread.start()
    assert started.wait(5)
    try:
        assert list(office.work()) == []
        with pytest.raises(Busy):
            office.run(number)
    finally:
        go_on.set()
        thread.join()
    assert result == ["waiting for approval"] and team.log == ["read", "price", "write"]


def test_two_people_decide_at_the_same_moment(office, team, database_url):  # noqa: F811
    number = arrive(office)
    office.run(number)
    results, both = [], threading.Barrier(2)

    def click(decision, name):
        with open_orchestrator(database_url, team.workers) as own:
            both.wait()
            try:
                results.append(own.decide(number, decision, name))
            except (Busy, ValueError):
                results.append("too late")

    clicks = [threading.Thread(target=click, args=a) for a in [("approve", "Nina"), ("reject", "Tom")]]
    [c.start() for c in clicks]
    [c.join() for c in clicks]
    assert results.count("too late") == 1
    assert len(office.book.decisions(number)) == 1

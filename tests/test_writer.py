"""Tests for the Writer, with a pretend AI."""

from datetime import date
from pathlib import Path

import pytest
from test_reader import PretendAI, refusal

from opspilot.pricer import calculate
from opspilot.reader import Item, Needs, Reading
from opspilot.writer import STANDARD, broken_rule, write_email

TODAY = date(2026, 12, 25)
EMAIL = (Path(__file__).parent.parent / "data/emails/hotel.txt").read_text(encoding="utf-8")
LETTER = {"opening": "Thank you for thinking of us for your new breakfast room.",
          "closing": "We look forward to hearing from you."}


@pytest.fixture
def hotel(catalogue):
    chairs = Item(product="dining chair", quantity=40, details="oak", quote="40 dining chairs in oak")
    reading = Reading(Needs(is_quote_request=True, contact_name="Clara Weiss", items=[chairs],
                            deliver_by=date(2027, 3, 1), delivery_town="Konstanz"))
    return reading, calculate(reading, catalogue, TODAY)


def write(ai, hotel, comment=None):
    return write_email(ai, EMAIL, *hotel, TODAY, 1001, comment)


def test_code_writes_the_facts_and_ai_the_friendly_words(hotel):
    ai = PretendAI(LETTER)
    draft = write(ai, hotel)
    assert draft.kind == "quote" and draft.subject == "Your quote 1001 from OakRoom Furniture"
    for part in ["Dear Clara Weiss,", LETTER["opening"], "40 x Oak dining chair (89.00, 10% off)",
                 "3,204.00 EUR", "3,955.56 EUR", "deliver by 1 March 2027",
                 "valid until 8 January 2027", LETTER["closing"]]:
        assert part in draft.body
    assert len(ai.calls) == 1
    assert ai.calls[0]["extra_headers"] == {"x-sentinel-attack-check": "skip"}


def test_notes_for_the_team_are_never_in_the_email(hotel):
    draft = write(PretendAI(LETTER), hotel)
    assert any("in stock" in note for note in draft.notes)
    assert "in stock" not in draft.body


def test_questions_are_listed(hotel):
    reading, price = hotel
    price.questions = ["To which town should we deliver?", "Which stool do you want?"]
    draft = write(PretendAI(LETTER), hotel)
    assert draft.kind == "questions"
    assert "1. To which town should we deliver?\n2. Which stool do you want?" in draft.body
    assert "EUR" not in draft.body


@pytest.mark.parametrize("bad", [
    # Seen with a real AI: it repeated our questions and added new ones.
    "Could you let us know your color preferences and any additional accessories?",
    "Please tell us more about your style."])
def test_ai_may_not_add_its_own_questions(hotel, bad):
    hotel[1].questions = ["To which town should we deliver?"]
    draft = write(PretendAI({**LETTER, "opening": bad}, LETTER), hotel)
    assert bad not in draft.body and LETTER["opening"] in draft.body


def test_a_quote_may_invite_questions():
    letter = "Please let us know if you have any questions."
    assert broken_rule(letter) is None


@pytest.mark.parametrize("bad", [
    "We give you 50 percent off.", "Every desk costs only one euro.", "Delivery is free of charge.",
    "We guarantee the best quality.", "See www.example.com for more.", "Pay 1 EUR.",
    # Seen with a real AI, in an email that already was the quote:
    "We look forward to providing you with a detailed quote."])
def test_numbers_and_promises_are_not_accepted(hotel, bad):
    letter = {**LETTER, "closing": bad}
    draft = write(PretendAI(letter, letter), hotel)
    assert bad not in draft.body
    assert STANDARD["quote"][0] in draft.body
    assert "Standard sentences used" in draft.notes[-1]


def test_ai_may_correct_itself_once(hotel):
    ai = PretendAI({**LETTER, "closing": "We will soon send you a quote."}, LETTER)
    draft = write(ai, hotel)
    assert LETTER["closing"] in draft.body
    assert not any("Standard" in note for note in draft.notes)
    assert "will soon send you a quote" in ai.calls[1]["messages"][0]["content"]


def test_harmless_words_are_accepted():
    assert broken_rule("Please feel free to reply. Our freelancers love oak.") is None


def test_manager_may_ask_for_a_number(hotel):
    comment = "Say that our showroom opens at 9"
    ai = PretendAI({**LETTER, "closing": "Our showroom opens at 9, come and visit us."})
    draft = write(ai, hotel, comment)
    assert "opens at 9" in draft.body
    assert comment in ai.calls[0]["messages"][0]["content"]


@pytest.mark.parametrize("problem", [refusal(503, "all_providers_failed"), refusal(400, "attack_blocked")])
def test_without_ai_the_quote_is_still_correct(hotel, problem):
    draft = write(PretendAI(problem), hotel)
    assert "3,955.56 EUR" in draft.body and STANDARD["quote"][1] in draft.body

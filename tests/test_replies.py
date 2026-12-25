"""Tests for the Reply Reader, with a pretend AI."""

from pathlib import Path

import pytest
from test_reader import PretendAI

from opspilot.replies import read_reply

EMAILS = Path(__file__).parent.parent / "data" / "emails"
YES = (EMAILS / "hotel_yes.txt").read_text(encoding="utf-8")
BUT = (EMAILS / "hotel_but.txt").read_text(encoding="utf-8")


def read(decision, quote, email=YES):
    return read_reply(PretendAI({"decision": decision, "quote": quote}), email).decision


def test_clear_yes():
    assert read("accept", "We accept your quote") == "accept"


@pytest.mark.parametrize("quote", ["", "Yes, we take everything"])
def test_yes_without_proof_is_not_a_yes(quote):
    assert read("accept", quote) == "other"


def test_yes_with_a_question_is_not_a_yes():
    """Even if the AI is fooled by the friendly beginning."""
    assert read("accept", "yes, that looks good!", BUT) == "other"


def test_our_own_repeated_email_does_not_count():
    email = "From: a@b.example\n\nLet me think.\n> We accept your quote?"
    ai = PretendAI({"decision": "accept", "quote": "We accept your quote"})
    assert read_reply(ai, email).decision == "other"
    assert "We accept" not in ai.calls[0]["messages"][1]["content"]

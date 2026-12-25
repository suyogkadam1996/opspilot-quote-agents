"""Tests for the Reply Reader, with a pretend AI."""

from decimal import Decimal
from pathlib import Path

import pytest
from test_reader import PretendAI

from opspilot.replies import names_another_price, read_reply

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


@pytest.mark.parametrize("text, other", [
    ("We accept the quote at 5,000 euros.", True),   # the mistake of a real AI in our exam
    ("We accept at five thousand euros.", True),
    ("We accept, minus 5%.", True),
    ("We accept for EUR 6000", True),
    ("We accept the 6,431.36 euros.", False),
    ("We accept the total of 6.431,36 €.", False),
    ("We accept, 5404.50 EUR plus VAT.", False),
    ("We accept your 6,431 euros.", False),
    ("We accept. Call me: +49 7531 555 0142", False),  # not a price
])
def test_yes_to_another_price_is_not_a_yes(text, other):
    amounts = [Decimal("6431.36"), Decimal("5404.50")]
    assert names_another_price(text, amounts) is other
    reply = read_reply(PretendAI({"decision": "accept", "quote": "We accept"}), text, amounts)
    assert reply.decision == ("other" if other else "accept")

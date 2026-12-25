"""Tests for the Reader. A pretend AI gives prepared answers, so they are free and repeatable."""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx2  # comes with the openai package
import openai
import pytest

from opspilot.ai import AIUnavailable, MessageRefused, connect
from opspilot.reader import read_email

TODAY = date(2026, 12, 25)
EMAILS = Path(__file__).parent.parent / "data" / "emails"
HOTEL = (EMAILS / "hotel.txt").read_text(encoding="utf-8")
CAFE = (EMAILS / "cafe.txt").read_text(encoding="utf-8")

CHAIRS = {"product": "dining chair", "quantity": 40, "details": "oak",
          "quote": "40 dining chairs in oak"}
TABLES = {"product": "square table", "quantity": 10, "details": None, "quote": "10 square tables"}
HOTEL_ANSWER = {
    "is_quote_request": True, "company": "Hotel Seeblick", "contact_name": "Clara Weiss",
    "items": [CHAIRS, TABLES], "deliver_by": "2027-03-01", "delivery_place": "Hotel Seeblick",
    "delivery_town": "Konstanz",
}


class PretendAI:
    """Looks like the OpenAI client. Gives the prepared answers one by one."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **call):
        self.calls.append({**call, "messages": list(call["messages"])})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def refusal(status, code):
    """An error as Sentinel sends it."""
    kind = {400: openai.BadRequestError, 401: openai.AuthenticationError,
            503: openai.InternalServerError}[status]
    response = httpx2.Response(status, request=httpx2.Request("POST", "http://sentinel"))
    return kind("no", response=response, body={"code": code, "message": "no"})


def read(answer, email=HOTEL):
    return read_email(PretendAI(answer), email, TODAY)


def test_complete_email_goes_to_the_price_step():
    reading = read(HOTEL_ANSWER)
    assert [(i.quantity, i.product) for i in reading.needs.items] == [
        (40, "dining chair"), (10, "square table")]
    assert reading.needs.deliver_by == date(2027, 3, 1)
    assert reading.missing == [] and reading.to_check == []
    assert reading.next_step == "calculate the price"


def test_missing_details_become_questions():
    reading = read({
        "is_quote_request": True, "contact_name": "Jonas",
        "items": [
            {"product": "bar stool", "quantity": None, "quote": "some bar stools"},
            {"product": "round table", "quantity": 6, "quote": "6 small round tables"},
        ],
    }, CAFE)
    assert reading.next_step == "ask the customer"
    assert len(reading.missing) == 3  # how many stools, which date, which place
    assert "bar stool" in reading.missing[0]


def test_invented_product_is_removed():
    sofa = {"product": "sofa", "quantity": 2, "quote": "2 leather sofas"}
    reading = read({**HOTEL_ANSWER, "items": [CHAIRS, sofa]})
    assert [i.product for i in reading.needs.items] == ["dining chair"]
    assert "sofa" in reading.to_check[0]


def test_invented_product_with_a_real_sentence_is_removed():
    """A real sentence is not enough: it could be about anything."""
    sofa = {"product": "leather sofa", "quantity": 2, "quote": "What would that cost"}
    reading = read({**HOTEL_ANSWER, "items": [CHAIRS, sofa]})
    assert [i.product for i in reading.needs.items] == ["dining chair"]
    assert reading.to_check == ["Removed 'leather sofa': the email does not mention it."]


def test_wrong_sentence_is_shown_to_a_person():
    """Seen with a real AI: right product and number, but it copied another sentence."""
    chairs = {**CHAIRS, "quote": "What would that cost, including delivery\nto the hotel?"}
    reading = read({**HOTEL_ANSWER, "items": [chairs]})
    assert reading.needs.items[0].quantity == 40
    assert reading.to_check == ["40 x dining chair: please compare the number with the email."]


@pytest.mark.parametrize("product, words", [
    ("bar stool", "5 barstools"), ("shelf", "5 white shelves"), ("bench", "5 benches")])
def test_other_forms_of_a_word_are_recognised(product, words):
    item = {"product": product, "quantity": 5, "quote": words}
    reading = read({**HOTEL_ANSWER, "items": [item]}, f"We need {words} in Konstanz.")
    assert reading.needs.items and reading.to_check == []


def test_only_invented_products_means_we_ask():
    sofa = {"product": "sofa", "quantity": 2, "quote": "2 leather sofas"}
    assert read({**HOTEL_ANSWER, "items": [sofa]}).next_step == "ask the customer"


def test_worked_out_number_is_shown_to_a_person():
    email = "Two rooms with 10 chairs each, please."
    chairs = {"product": "chair", "quantity": 20, "quote": "two rooms with 10 chairs each"}
    reading = read({**HOTEL_ANSWER, "items": [chairs]}, email)
    assert reading.needs.items[0].quantity == 20
    assert "20 x chair" in reading.to_check[0]


@pytest.mark.parametrize("town", [None, "Hamburg"])
def test_missing_or_invented_town_is_asked(town):
    reading = read({**HOTEL_ANSWER, "delivery_town": town})
    assert reading.needs.delivery_town is None
    assert reading.missing == ["To which town should we deliver?"]


def test_wrong_year_is_corrected():
    """Seen with a real AI: on 25 December 2026 it read "15 March" as 15 March 2026."""
    reading = read({**HOTEL_ANSWER, "deliver_by": "2026-03-01"})
    assert reading.needs.deliver_by == date(2027, 3, 1)
    assert reading.missing == [] and "no year" in reading.to_check[0]


@pytest.mark.parametrize("words, found", [
    ("by 1 March 2026", "2026-03-01"),    # the customer wrote the year
    ("by 01.03.26", "2026-03-01"),
    ("by 20 December", "2026-12-20"),     # five days ago: next year is hardly what they mean
    ("by 29 February", "2024-02-29"),     # does not exist in 2027
])
def test_date_that_is_really_over_is_asked_again(words, found):
    email = HOTEL.replace("by 1 March", words)
    reading = read({**HOTEL_ANSWER, "deliver_by": found}, email)
    assert reading.needs.deliver_by is None
    assert reading.missing == ["By which date do you need the delivery?"]


def test_complaint_goes_to_a_person():
    reading = read({"is_quote_request": False}, (EMAILS / "complaint.txt").read_text())
    assert reading.next_step == "give to a person"
    assert reading.missing == []


@pytest.mark.parametrize("bad", [
    "Sure! Here is the list you wanted.",
    {**HOTEL_ANSWER, "items": [{**CHAIRS, "quantity": -40}]},
    {**HOTEL_ANSWER, "items": [{**CHAIRS, "product": " "}]},
])
def test_bad_answer_gets_one_more_try(bad):
    ai = PretendAI(bad, HOTEL_ANSWER)
    assert read_email(ai, HOTEL, TODAY).next_step == "calculate the price"
    assert "Problem with your answer" in ai.calls[1]["messages"][-1]["content"]
    # The email was checked for attacks with the first question.
    assert ai.calls[0]["extra_headers"] == {}
    assert ai.calls[1]["extra_headers"] == {"x-sentinel-attack-check": "skip"}


def test_two_bad_answers_stop_the_reader():
    with pytest.raises(AIUnavailable):
        read_email(PretendAI("no", "still no"), HOTEL, TODAY)


def test_rejected_request_is_tried_again_with_the_attack_check():
    ai = PretendAI(refusal(400, "json_validate_failed"), HOTEL_ANSWER)
    assert read_email(ai, HOTEL, TODAY).next_step == "calculate the price"
    assert ai.calls[1]["extra_headers"] == {}


def test_attack_is_never_asked_twice():
    ai = PretendAI(refusal(400, "attack_blocked"), HOTEL_ANSWER)
    with pytest.raises(MessageRefused):
        read_email(ai, (EMAILS / "attack.txt").read_text(), TODAY)
    assert len(ai.calls) == 1


@pytest.mark.parametrize("problem", [
    refusal(401, "invalid_api_key"), refusal(503, "all_providers_failed"),
    openai.APIConnectionError(request=httpx2.Request("POST", "http://sentinel")),
])
def test_no_ai_gives_a_clear_error(problem):
    with pytest.raises(AIUnavailable):
        read_email(PretendAI(problem), HOTEL, TODAY)


def test_email_is_kept_apart_from_our_instructions():
    ai = PretendAI(HOTEL_ANSWER)
    read_email(ai, HOTEL, TODAY)
    system, user = ai.calls[0]["messages"]
    assert user["content"] == HOTEL
    assert "Clara" not in system["content"] and "2026-12-25" in system["content"]


def test_answer_is_read_together_with_our_questions():
    ai = PretendAI({
        "is_quote_request": True, "deliver_by": "2027-03-15", "delivery_town": "Ulm",
        "items": [{"product": "bar stool", "quantity": 8, "details": "black metal",
                   "quote": "8 bar stools in black metal"},
                  {"product": "table", "quantity": 6, "details": "small round",
                   "quote": "6 small round tables"}]})
    both = CAFE + (EMAILS / "cafe_answer.txt").read_text(encoding="utf-8")
    reading = read_email(ai, both, TODAY, ["To which town should we deliver?"])
    assert reading.missing == [] and reading.to_check == []
    system, user = ai.calls[0]["messages"]
    assert "- To which town should we deliver?" in system["content"] and user["content"] == both


def test_without_settings_it_says_what_to_do(monkeypatch):
    monkeypatch.setattr("opspilot.ai.load_dotenv", lambda: None)
    monkeypatch.delenv("SENTINEL_URL", raising=False)
    with pytest.raises(AIUnavailable, match="start_sentinel.sh"):
        connect()

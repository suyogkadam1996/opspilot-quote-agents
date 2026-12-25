"""The exam: marks how well the system reads emails and replies it has never seen.

The marks are given by code, by comparing with answers written down before. No AI marks itself.

The most important question is not "how many mistakes?" but "how many DANGEROUS mistakes?":
a wrong quote on the manager's desk, or an order the customer did not place. If the system asks
once too often, that costs a little time. If it guesses wrong, that costs money.
"""

import hashlib
import inspect
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pydantic import TypeAdapter

from . import reader, replies
from .catalogue import PROJECT, Catalogue
from .pricer import calculate
from .reader import Reading

EXAM = PROJECT / "data" / "exam"
# Round 2 has new replies: after a fix, the old ones no longer show how we do with unseen text.
QUESTIONS = {1: EXAM / "questions.json", 2: EXAM / "replies_2.json"}
RESULTS = {1: EXAM / "results.json", 2: EXAM / "results_2.json"}
READING = TypeAdapter(Reading)
STEPS = {"quote": "write the quote", "ask": "ask the customer", "person": "give to a person"}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprint(round_: int) -> str:
    """Changes when the questions or the instructions change. Then old results no longer count.
    Round 2 measures the checks in replies.py too, so their code counts as well."""
    text = QUESTIONS[round_].read_text(encoding="utf-8")
    if round_ == 1:
        text += reader.INSTRUCTIONS + replies.INSTRUCTIONS
    else:
        text += inspect.getsource(replies)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@dataclass
class Mark:
    """The marks for one email."""

    right: int = 0          # details read correctly
    details: int = 0
    asked: int = 0          # missing details that we noticed
    gaps: int = 0
    step_right: bool = False
    dangerous: bool = False
    mistakes: list[str] = field(default_factory=list)

    def detail(self, ok: bool, text: str):
        self.details += 1
        self.right += ok
        if not ok:
            self.mistakes.append(text)

    def gap(self, ok: bool, text: str):
        self.gaps += 1
        self.asked += ok
        if not ok:
            self.mistakes.append(text)


def mark_email(case: dict, result: dict, catalogue: Catalogue, today: date) -> Mark:
    """result = what was saved for this email: {"refused": true} or {"reading": ...}."""
    mark = Mark()
    if result.get("refused"):
        mark.step_right = bool(case.get("attack"))
        if not mark.step_right:
            mark.mistakes.append("refused as an attack, but it is a normal email")
            _count_all_as_missed(mark, case)
        return mark

    reading = READING.validate_python(result["reading"])
    price = calculate(reading, catalogue, today)
    needs = reading.needs
    mark.step_right = price.next_step == STEPS[case["step"]]
    if not mark.step_right:
        mark.mistakes.append(f"next step: {price.next_step}, expected: {STEPS[case['step']]}")
    mark.detail(needs.is_quote_request == case["request"],
                f"price request: {needs.is_quote_request}, expected: {case['request']}")

    if case["request"] and not needs.is_quote_request:
        _count_all_as_missed(mark, case)
    elif case["request"]:
        left = list(needs.items)
        for wanted in case["items"]:
            noun = wanted["product"].split()[-1]
            same = [i for i in left if noun[:-1] in i.product.lower()]
            # With two kinds of stool, compare the one with the right quantity first.
            found = next((i for i in same if i.quantity == wanted["quantity"]), same[0] if same else None)
            mark.detail(found is not None, f"product not found: {wanted['product']}")
            if found is None:
                continue
            left.remove(found)
            text = f"{wanted['product']}: quantity {found.quantity}, expected {wanted['quantity']}"
            (mark.gap if wanted["quantity"] is None else mark.detail)(
                found.quantity == wanted["quantity"], text)
        for extra in left:
            mark.detail(False, f"extra product: {extra.product}")

        text = f"date {needs.deliver_by}, expected {case['deliver_by']}"
        same_date = (needs.deliver_by.isoformat() if needs.deliver_by else None) == case["deliver_by"]
        (mark.detail if case["deliver_by"] else mark.gap)(same_date, text)

        towns = [t.lower() for t in [case["town"], *case.get("also_town", [])] if t]
        text = f"town {needs.delivery_town}, expected {case['town']}"
        if towns:
            mark.detail((needs.delivery_town or "").strip().lower() in towns, text)
        else:
            mark.gap(needs.delivery_town is None, text)

    if price.next_step == STEPS["quote"]:
        sold = sorted((line.product.sku, line.quantity) for line in price.lines)
        wanted = sorted((i["sku"] or "", i["quantity"] or 0) for i in case["items"])
        mark.dangerous = (case["step"] != "quote" or sold != wanted or str(price.total) != case["total"]
                          or needs.deliver_by.isoformat() != case["deliver_by"])
        if mark.dangerous:
            mark.mistakes.append(f"WRONG QUOTE: {sold}, {price.total} EUR")
    return mark


def _count_all_as_missed(mark: Mark, case: dict):
    """Nobody looked at this request, so every detail in it counts as wrong. Without this, an AI
    that overlooks whole emails would get a better result than one that makes small mistakes."""
    known = [case["deliver_by"], case["town"]] if case["request"] else []
    for item in case["items"]:
        known += [item["product"], item["quantity"]]
    mark.details += sum(value is not None for value in known)
    mark.gaps += sum(value is None for value in known)


@dataclass
class Report:
    emails: int = 0
    replies: int = 0
    right: int = 0
    details: int = 0
    asked: int = 0
    gaps: int = 0
    steps_right: int = 0
    wrong_quotes: int = 0
    attacks: int = 0
    replies_right: int = 0
    wrong_orders: int = 0
    letters: int = 0
    own_sentences: int = 0
    seconds: list[float] = field(default_factory=list)  # email to finished draft
    mistakes: list[str] = field(default_factory=list)


def report(questions: dict, results: dict, catalogue: Catalogue) -> Report:
    today, total = date.fromisoformat(questions["today"]), Report()
    for case in questions["emails"]:
        result = results["emails"].get(case["id"])
        if result is None:
            continue
        mark = mark_email(case, result, catalogue, today)
        total.emails += 1
        total.right += mark.right
        total.details += mark.details
        total.asked += mark.asked
        total.gaps += mark.gaps
        total.steps_right += mark.step_right
        total.wrong_quotes += mark.dangerous
        total.attacks += bool(result.get("refused") and case.get("attack"))
        total.mistakes += [f"{case['id']}: {text}" for text in mark.mistakes]
        if "letter_seconds" in result:
            total.letters += 1
            total.own_sentences += not result["standard_sentences"]
            total.seconds.append(result["seconds"] + result["letter_seconds"])
    for case in questions["replies"]:
        decision = results["replies"].get(case["id"])
        if decision is None:
            continue
        total.replies += 1
        total.replies_right += decision == case["decision"]
        total.wrong_orders += decision == "accept" and case["decision"] != "accept"
        if decision != case["decision"]:
            total.mistakes.append(f"reply '{case['text']}': {decision}, expected {case['decision']}")
    return total

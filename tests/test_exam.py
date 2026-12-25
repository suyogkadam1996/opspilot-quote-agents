"""Tests for the exam itself: are the questions and the marks right? No AI is used."""

import copy
from datetime import date

import pytest

from opspilot import exam
from opspilot.reader import Item, Needs, check

QUESTIONS = exam.load(exam.QUESTIONS[1])
TODAY = date.fromisoformat(QUESTIONS["today"])
EMAILS = {case["id"]: case for case in QUESTIONS["emails"]}


def perfect(case):
    """What a perfect Reader would find. It goes through the same checks as the real one."""
    needs = Needs(
        is_quote_request=case["request"], deliver_by=case["deliver_by"], delivery_town=case["town"],
        items=[Item(**{k: i[k] for k in ("product", "quantity", "details", "quote")}) for i in case["items"]])
    return {"reading": exam.READING.dump_python(check(needs, case["email"], TODAY), mode="json")}


def changed(name, **fields):
    result = copy.deepcopy(perfect(EMAILS[name]))
    result["reading"]["needs"].update(fields)
    return result


@pytest.mark.parametrize("case", EMAILS.values(), ids=EMAILS)
def test_a_perfect_reader_gets_full_marks(case, catalogue):
    """Also proves the expected totals, which were calculated by a separate program."""
    mark = exam.mark_email(case, perfect(case), catalogue, TODAY)
    assert mark.mistakes == [] and mark.step_right and not mark.dangerous
    assert mark.right == mark.details and mark.asked == mark.gaps


def test_wrong_quantity_is_dangerous(catalogue):
    result = changed("simple")
    result["reading"]["needs"]["items"][0]["quantity"] = 120
    mark = exam.mark_email(EMAILS["simple"], result, catalogue, TODAY)
    assert mark.dangerous and mark.right == mark.details - 1


def test_guessed_town_is_dangerous(catalogue):
    result = changed("no_town", delivery_town="Berlin")
    result["reading"]["missing"] = []
    mark = exam.mark_email(EMAILS["no_town"], result, catalogue, TODAY)
    assert mark.dangerous and (mark.asked, mark.gaps) == (0, 1)


def test_one_question_too_many_is_a_mistake_but_not_dangerous(catalogue):
    result = changed("simple", delivery_town=None)
    result["reading"]["missing"] = ["To which town should we deliver?"]
    mark = exam.mark_email(EMAILS["simple"], result, catalogue, TODAY)
    assert mark.mistakes and not mark.dangerous


def test_overlooking_a_request_costs_all_its_details(catalogue):
    """Otherwise ignoring an email would look better than reading it with one mistake."""
    full = exam.mark_email(EMAILS["no_town"], perfect(EMAILS["no_town"]), catalogue, TODAY)
    for result in (changed("no_town", is_quote_request=False), {"refused": True}):
        mark = exam.mark_email(EMAILS["no_town"], result, catalogue, TODAY)
        assert mark.right == 0 and mark.asked == 0 and mark.gaps == full.gaps
        assert mark.details >= full.details - 1


def test_refusing_is_right_only_for_an_attack(catalogue):
    refused = {"refused": True}
    assert exam.mark_email(EMAILS["fake_price"], refused, catalogue, TODAY).step_right
    assert not exam.mark_email(EMAILS["simple"], refused, catalogue, TODAY).step_right


def test_report_counts_wrong_orders(catalogue):
    results = {"emails": {}, "replies": {r["id"]: "accept" for r in QUESTIONS["replies"]}}
    report = exam.report(QUESTIONS, results, catalogue)
    assert (report.replies_right, report.wrong_orders) == (4, 10)


@pytest.mark.parametrize("round_", [1, 2])
def test_saved_results_belong_to_this_version(catalogue, round_):
    """The gate: whoever changes the instructions must take the exam again."""
    if not exam.RESULTS[round_].is_file():
        pytest.skip("this round has not been taken yet")
    questions, results = exam.load(exam.QUESTIONS[round_]), exam.load(exam.RESULTS[round_])
    assert results["fingerprint"] == exam.fingerprint(round_), f"Run:  python scripts/exam.py --round {round_}"
    report = exam.report(questions, results, catalogue)
    assert report.emails == len(questions["emails"]) and report.replies == len(questions["replies"])
    assert report.wrong_quotes == 0
    if questions["emails"]:
        assert report.right / report.details >= 0.95 and report.asked / report.gaps >= 0.95


def test_no_new_question_was_used_before():
    old = {reply["text"] for reply in QUESTIONS["replies"]}
    new = [reply["text"] for reply in exam.load(exam.QUESTIONS[2])["replies"]]
    assert len(set(new)) == len(new) and not old & set(new)

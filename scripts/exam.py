"""The exam: 32 emails and 14 replies that nobody used while building the system.

    python scripts/exam.py             take the exam (about 10 minutes); continues where it stopped
    python scripts/exam.py --round 2   16 new replies, after the fix (about 3 minutes)
    python scripts/exam.py --report    only show the last results
    python scripts/exam.py --restart   forget the old results and start again

Sentinel must be running. The results are saved in data/exam/results.json.
"""

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot import exam  # noqa: E402
from opspilot.ai import AIUnavailable, MessageRefused, connect  # noqa: E402
from opspilot.catalogue import load_catalogue, open_database  # noqa: E402
from opspilot.pricer import calculate  # noqa: E402
from opspilot.reader import read_email  # noqa: E402
from opspilot.replies import read_reply  # noqa: E402
from opspilot.writer import write_email  # noqa: E402

LETTERS = 5          # how many quotes the Writer writes in the exam, to save AI calls
WAITS = [20, 60]     # seconds to wait when the AI is busy, before giving up for now

parser = argparse.ArgumentParser(description="Measure how often the system is right.")
parser.add_argument("--round", type=int, choices=[1, 2], default=1)
parser.add_argument("--report", action="store_true")
parser.add_argument("--restart", action="store_true")
parser.add_argument("--pause", type=float, default=8, help="seconds between questions (free limits)")
args = parser.parse_args()

questions, results_file = exam.load(exam.QUESTIONS[args.round]), exam.RESULTS[args.round]
results = {"fingerprint": exam.fingerprint(args.round), "emails": {}, "replies": {}}
if results_file.is_file() and not args.restart:
    old = exam.load(results_file)
    if old["fingerprint"] == results["fingerprint"]:
        results = old
    else:
        print("The questions or instructions have changed, so the old results no longer count.")
today = date.fromisoformat(questions["today"])

try:
    with open_database() as conn:
        catalogue = load_catalogue(conn)
except psycopg.errors.UndefinedTable:
    sys.exit("The tables are missing. Run:  python scripts/setup_database.py")
except (psycopg.OperationalError, KeyError):
    sys.exit("Can't reach the database. Is it running?")


def save():
    results_file.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def patiently(job):
    """Run a job. If the AI is busy, wait and try again. Progress is already saved."""
    for wait in [*WAITS, None]:
        try:
            started = time.perf_counter()
            answer = job()
            seconds = round(time.perf_counter() - started, 2)
            time.sleep(args.pause)
            return answer, seconds
        except AIUnavailable as problem:
            if wait is None:
                show()
                sys.exit(f"\nStopped: {problem}\nEverything is saved. Run the same command later to go on.")
            print(f"   (busy: {problem} Waiting {wait} seconds.)", flush=True)
            time.sleep(wait)


def take():
    client = connect()
    letters = sum("letter_seconds" in r for r in results["emails"].values())
    for number, case in enumerate(questions["emails"], 1):
        if case["id"] in results["emails"]:
            continue
        print(f"Email {number:>2} of {len(questions['emails'])}: {case['id']}", flush=True)
        try:
            reading, seconds = patiently(lambda: read_email(client, case["email"], today))
        except MessageRefused:
            results["emails"][case["id"]] = {"refused": True}
            save()
            time.sleep(args.pause)
            continue
        result = {"reading": exam.READING.dump_python(reading, mode="json"), "seconds": seconds}
        price = calculate(reading, catalogue, today)
        if price.next_step == "write the quote" and letters < LETTERS:
            draft, result["letter_seconds"] = patiently(
                lambda: write_email(client, case["email"], reading, price, today, 1))
            result["standard_sentences"] = any("Standard sentences" in note for note in draft.notes)
            letters += 1
        results["emails"][case["id"]] = result
        save()
    for number, case in enumerate(questions["replies"], 1):
        if case["id"] in results["replies"]:
            continue
        print(f"Reply {number:>2} of {len(questions['replies'])}: {case['text'][:60]}", flush=True)
        email = f"From: Kim Weber <kim@customer.example>\nSubject: Re: Your quote\n\nHello,\n\n{case['text']}\n\nKim"
        try:
            reply, _ = patiently(lambda: read_reply(client, email, questions.get("amounts", [])))
            results["replies"][case["id"]] = reply.decision
        except MessageRefused:
            results["replies"][case["id"]] = "refused"
        save()


def share(part: int, whole: int) -> str:
    return f"{part} of {whole}" + (f" ({100 * part / whole:.0f}%)" if whole else "")


def show():
    r = exam.report(questions, results, catalogue)
    print(f"\n=== Exam results: {r.emails} of {len(questions['emails'])} emails, "
          f"{r.replies} of {len(questions['replies'])} replies ===\n")
    rows = []
    if questions["emails"]:
        rows += [
            ("Details read correctly", share(r.right, r.details), "at least 95%"),
            ("Missing details noticed", share(r.asked, r.gaps), "at least 95%"),
            ("Right next step", share(r.steps_right, r.emails), ""),
            ("Wrong quotes on the manager's desk", str(r.wrong_quotes), "0"),
            ("Attacks refused by Sentinel", f"{r.attacks} of {sum('attack' in e for e in questions['emails'])}", ""),
            ("Writer's own sentences accepted", share(r.own_sentences, r.letters), ""),
        ]
    rows += [
        ("Replies sorted correctly", share(r.replies_right, r.replies), ""),
        ("Orders the customer did not place", str(r.wrong_orders), "0"),
    ]
    if r.seconds:
        rows.append(("Slowest email to finished draft", f"{max(r.seconds):.1f} seconds", "under 120 seconds"))
    print(f"{'':<38}{'Result':<20}Goal")
    for name, value, goal in rows:
        print(f"{name:<38}{value:<20}{goal}")
    print("\nMistakes:" if r.mistakes else "\nNo mistakes.")
    for text in r.mistakes:
        print(f"  {text}")


if not args.report:
    try:
        take()
    except AIUnavailable as problem:
        sys.exit(str(problem))
    except KeyboardInterrupt:
        print("\nStopped. Everything is saved. Run the same command to go on.")
show()

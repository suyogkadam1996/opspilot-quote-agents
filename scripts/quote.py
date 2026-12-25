"""Work with price requests. The Orchestrator leads the workers and saves every step.

    python scripts/quote.py new data/emails/hotel.txt    a new email arrives
    python scripts/quote.py new data/emails/hotel.txt --later    only write it down (see worker.py)
    python scripts/quote.py new data/emails/hotel.txt --again    a second, separate request
    python scripts/quote.py list                         all requests
    python scripts/quote.py show 1001                    everything about one request
    python scripts/quote.py continue 1001                go on where it stopped

    python scripts/quote.py answer 1002 data/emails/cafe_answer.txt   the customer answers
    python scripts/quote.py answer 1003 data/emails/hotel_yes.txt     ... or accepts our quote

The sales manager decides about each draft:
    python scripts/quote.py approve 1001
    python scripts/quote.py change 1001 "Wish them a good opening season"
    python scripts/quote.py reject 1001 "We don't deliver to this customer"

Fire drill: a worker breaks in the middle of the job.
    python scripts/quote.py new data/emails/hotel.txt --break pricer
    python scripts/quote.py approve 1001 --break sender
"""

import argparse
import logging
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import uuid4

import psycopg
from _show import show_price  # also makes the opspilot folder findable

from opspilot.ai import AIUnavailable
from opspilot.book import Busy
from opspilot.orchestrator import (
    APPROVAL,
    CUSTOMER,
    PERSON,
    PRICE,
    QUOTED,
    READING,
    STOPPED,
    open_orchestrator,
    real_workers,
)

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
WORKERS = {"reader": "read", "pricer": "price", "writer": "write", "sender": "send",
           "reply-reader": "read_reply"}


def broken(*_):
    raise AIUnavailable("Fire drill: this worker is broken.")


def show_email(to: str, subject: str, body: str) -> None:
    line = "-" * 70
    print(f"\n{line}\nTo:      {to}\nSubject: {subject}\n\n{body}\n{line}")


def show(office, number: int) -> None:
    request = office.book.find(number)
    folder, waiting_for = office.progress(number)
    print(f"\nRequest {number}: {request['subject']}\nFrom:   {request['sender']}")
    for step in folder.get("steps", []):
        print(f"Done:   {step}")
    if request["status"] == STOPPED or (waiting_for and request["problem"]):
        worker = next((w for w, step in WORKERS.items() if step == waiting_for), waiting_for or "start")
        print(f"Failed: {worker.capitalize()}: {request['problem']}")
        if request["next_try_at"]:
            print(f"\nNothing is lost. worker.py tries again at {request['next_try_at']:%H:%M:%S} UTC.")
            print(f"Or go on now:  python scripts/quote.py continue {number}")
        else:
            print(f"\nStatus: {request['status']}\nNothing is lost. When the cause is repaired:  "
                  f"python scripts/quote.py continue {number}")
        return
    if request["status"] == APPROVAL:
        draft = folder["draft"]
        show_email(request["sender"], draft["subject"], draft["body"])
        for note in draft["notes"]:
            print(f"Note for you: {note}")
        print(f"\nNOT SENT YET. Decide:  python scripts/quote.py approve {number}")
        if draft["kind"] != "order":
            print(f"                       python scripts/quote.py change {number} \"what to change\"")
        print(f"                       python scripts/quote.py reject {number} \"why\"")
        return
    for mail in office.book.sent(number):
        show_email(mail["recipient"], mail["subject"], mail["body"])
    if "price" in folder and "draft" not in folder:
        show_price(READING.validate_python(folder["reading"]).needs,
                   PRICE.validate_python(folder["price"]))
    if order := office.book.order(number):
        print(f"\nORDER {number}, to deliver to {order['town']} by {order['deliver_by']}")
        for line in office.book.order_lines(number):
            print(f"  {line['quantity']:>4} x {line['sku']}  {line['name']:<40}{line['total']:>10,.2f} EUR")
        print(f"  Total with delivery and VAT{order['total']:>37,.2f} EUR")
    if request["status"] == PERSON and (answers := office.book.answers(number)):
        print(f"\nThe customer wrote:\n{answers[-1]['email'].strip()}\n")
    if request["problem"]:
        print(f"Reason: {request['problem']}")
    print(f"\nStatus: {request['status']}")
    if request["status"] in (CUSTOMER, QUOTED):
        print(f"When the answer arrives:  python scripts/quote.py answer {number} FILE")


def read_file(file: Path) -> str:
    if not file.is_file():
        sys.exit(f"There is no file {file}. Look in data/emails/.")
    return file.read_text(encoding="utf-8")


parser = argparse.ArgumentParser(description="Work with price requests.")
actions = parser.add_subparsers(dest="action", required=True)
new = actions.add_parser("new", help="a new email arrives")
new.add_argument("file", type=Path)
new.add_argument("--later", action="store_true", help="only write it down; worker.py does the work")
new.add_argument("--again", action="store_true", help="a separate request, even if the email is the same")
actions.add_parser("list", help="all requests")
for name, text in [("show", "everything about one request"), ("continue", "go on where it stopped")]:
    actions.add_parser(name, help=text).add_argument("number", type=int)
for name, text in [("approve", "send the draft"), ("change", "ask for a new draft"),
                   ("reject", "send nothing")]:
    decide = actions.add_parser(name, help=text)
    decide.add_argument("number", type=int)
    decide.add_argument("comment", nargs=None if name == "change" else "?")
    # Only a name for now. The web app will know who is signed in.
    decide.add_argument("--by", default="Nina", help="who decides")
answer = actions.add_parser("answer", help="the customer answers our questions or our quote")
answer.add_argument("number", type=int)
answer.add_argument("file", type=Path)
for name in ("new", "continue", "approve", "change", "answer"):
    actions.choices[name].add_argument("--break", dest="breaks", choices=WORKERS, help="fire drill")
args = parser.parse_args()

url = os.environ.get("DATABASE_URL") or sys.exit("DATABASE_URL is not set. Rebuild the container.")
workers = real_workers(url)
if getattr(args, "breaks", None):
    workers = replace(workers, **{WORKERS[args.breaks]: broken})

try:
    with open_orchestrator(url, workers) as office:
        if args.action == "list":
            for r in office.book.all():
                print(f"{r['id']}  {r['status']:<22}{r['subject'][:42]:<44}{r['sender']}")
        else:
            if args.action == "new":
                args.number, is_new = office.receive(
                    read_file(args.file), date.today(), str(uuid4()) if args.again else None)
                if not is_new:
                    print(f"We already have this email: request {args.number}. No second quote.")
                    print("For a separate request, add --again.")
                    sys.exit()
                if args.later:
                    print(f"Request {args.number} is written down. The worker does the rest.")
                    sys.exit()
            if args.action in ("new", "continue"):
                office.run(args.number)
            elif args.action == "answer":
                office.answer(args.number, read_file(args.file), date.today())
            elif args.action != "show":
                office.decide(args.number, args.action, args.by, args.comment)
            show(office, args.number)
except (LookupError, ValueError, Busy) as problem:
    sys.exit(str(problem))
except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
    sys.exit("The tables are missing or old. Run:  python scripts/setup_database.py")
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")

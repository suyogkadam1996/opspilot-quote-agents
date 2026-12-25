"""Work with price requests. The Orchestrator leads the workers and saves every step.

    python scripts/quote.py new data/emails/hotel.txt    a new email arrives
    python scripts/quote.py list                         all requests
    python scripts/quote.py show 1001                    everything about one request
    python scripts/quote.py continue 1001                go on where it stopped

Fire drill: the Pricer breaks in the middle of the job.
    python scripts/quote.py new data/emails/hotel.txt --break pricer
"""

import argparse
import logging
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import psycopg
from _show import show_price  # also makes the opspilot folder findable

from opspilot.ai import AIUnavailable
from opspilot.orchestrator import PRICE, READING, STOPPED, open_orchestrator, real_workers

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


def broken(*_):
    raise AIUnavailable("Fire drill: this worker is broken.")


def show(office, number: int) -> None:
    request = office.find(number)
    folder, waiting_for = office.progress(number)
    print(f"\nRequest {number}: {request['subject']}\nFrom:   {request['sender']}")
    for step in folder.get("steps", []):
        print(f"Done:   {step}")
    if request["status"] == STOPPED:
        worker = {"read": "Reader", "price": "Pricer"}.get(waiting_for, "start")
        print(f"Failed: {worker}: {request['problem']}")
        print(f"\nNothing is lost. Go on with:  python scripts/quote.py continue {number}")
        return
    if "price" in folder:
        show_price(READING.validate_python(folder["reading"]).needs,
                   PRICE.validate_python(folder["price"]))
    elif request["problem"]:
        print(f"Reason: {request['problem']}")
    print(f"\nNext step: {request['status']}")


parser = argparse.ArgumentParser(description="Work with price requests.")
actions = parser.add_subparsers(dest="action", required=True)
new = actions.add_parser("new", help="a new email arrives")
new.add_argument("file", type=Path)
new.add_argument("--break", dest="breaks", choices=["reader", "pricer"], help="fire drill")
actions.add_parser("list", help="all requests")
for name, text in [("show", "everything about one request"), ("continue", "go on where it stopped")]:
    actions.add_parser(name, help=text).add_argument("number", type=int)
args = parser.parse_args()

url = os.environ.get("DATABASE_URL") or sys.exit("DATABASE_URL is not set. Rebuild the container.")
workers = real_workers(url)
if getattr(args, "breaks", None):
    workers = replace(workers, **{{"reader": "read", "pricer": "price"}[args.breaks]: broken})

try:
    with open_orchestrator(url, workers) as office:
        if args.action == "list":
            for r in office.all():
                print(f"{r['id']}  {r['status']:<18}{r['subject'][:44]:<46}{r['sender']}")
        else:
            if args.action == "new":
                if not args.file.is_file():
                    sys.exit(f"There is no file {args.file}. Look in data/emails/.")
                args.number = office.receive(args.file.read_text(encoding="utf-8"), date.today())
            if args.action != "show":
                office.run(args.number)
            show(office, args.number)
except LookupError as problem:
    sys.exit(str(problem))
except psycopg.errors.UndefinedTable:
    sys.exit("The tables are missing. Run:  python scripts/setup_database.py")
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")

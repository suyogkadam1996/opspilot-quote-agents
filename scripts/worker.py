"""The worker: does all waiting work by itself, and tries again after problems.

    python scripts/worker.py          runs until you press Ctrl+C
    python scripts/worker.py --once   does what is due now, then stops

You can start two of them. They never work on the same request at the same time.
"""

import argparse
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.orchestrator import open_orchestrator  # noqa: E402

LOOK_EVERY = 2  # seconds

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
parser = argparse.ArgumentParser(description="Do all waiting work.")
parser.add_argument("--once", action="store_true", help="do what is due now, then stop")
once = parser.parse_args().once
url = os.environ.get("DATABASE_URL") or sys.exit("DATABASE_URL is not set. Rebuild the container.")


def say(text: str) -> None:
    print(f"{datetime.now():%H:%M:%S}  {text}", flush=True)


def work_until_stopped() -> None:
    with open_orchestrator(url) as office:
        while True:
            for number, status in office.work():
                request = office.book.find(number)
                problem = f": {request['problem']}" if request["problem"] else ""
                say(f"Request {number}: {status}{problem}")
                if request["next_try_at"]:
                    now = datetime.now(request["next_try_at"].tzinfo)
                    wait = max(0, round((request["next_try_at"] - now).total_seconds()))
                    say(f"              next try in {wait} seconds")
            if once:
                return
            time.sleep(LOOK_EVERY)


say("The worker is looking for work." + ("" if once else " Stop it with Ctrl+C."))
try:
    while True:
        try:
            work_until_stopped()
            break
        except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
            sys.exit("The tables are missing or old. Run:  python scripts/setup_database.py")
        except psycopg.OperationalError:
            if once:
                sys.exit("Can't reach the database. Is it running?")
            say("The database does not answer. Trying again in 5 seconds.")
            time.sleep(5)
except KeyboardInterrupt:
    say("Stopped. Everything is saved.")

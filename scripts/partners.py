"""Keys for agents of other teams that may ask our Pricer.

    python scripts/partners.py create finance     show a new key (an old one stops working)
    python scripts/partners.py disable finance
"""

import argparse
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.catalogue import open_database  # noqa: E402
from opspilot.partners import create_partner, disable_partner  # noqa: E402

parser = argparse.ArgumentParser(description="Keys for agents of other teams.")
parser.add_argument("action", choices=["create", "disable"])
parser.add_argument("name")
args = parser.parse_args()
try:
    with open_database() as conn:
        if args.action == "disable":
            print("Done." if disable_partner(conn, args.name) else f"There is no partner {args.name}.")
        else:
            key = create_partner(conn, args.name)
            print("Copy this line now. The key is shown only once:\n")
            print(f"export PRICING_AGENT_KEY={key}\n")
except psycopg.errors.UndefinedTable:
    sys.exit("The tables are missing or old. Run:  python scripts/setup_database.py")
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")

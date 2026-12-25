"""Create the tables and load the shop's products and prices.

    python scripts/setup_database.py
    python scripts/setup_database.py --demo     also the demo accounts for the web app

Run it again after changing a file in data/shop/. The web app does the same when it starts.
"""

import argparse
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.demo import ACCOUNTS  # noqa: E402
from opspilot.setup import prepare_database  # noqa: E402

parser = argparse.ArgumentParser(description="Create the tables and load the products.")
parser.add_argument("--demo", action="store_true")
args = parser.parse_args()
url = os.environ.get("DATABASE_URL") or sys.exit("DATABASE_URL is not set. Rebuild the container.")
try:
    shop = prepare_database(url, args.demo)
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")
except psycopg.Error as problem:
    sys.exit(f"Nothing was changed, because of a mistake in data/shop/: {problem}")
print(f"Ready: {len(shop.products)} products, {len(shop.discounts)} discounts, "
      f"{len(shop.delivery)} delivery towns.")
if args.demo:
    print(f"Demo accounts: {', '.join(user.name for user in ACCOUNTS)}.")

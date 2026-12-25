"""Create the tables and load the shop's products and prices.

    python scripts/setup_database.py
    python scripts/setup_database.py --demo            also the demo accounts for the web app
    python scripts/setup_database.py --demo --cloud    asks for the address of an online database

Run it again after changing a file in data/shop/.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.catalogue import create_tables, fill_from_files, load_catalogue, open_database  # noqa: E402
from opspilot.demo import ACCOUNTS, PASSWORD  # noqa: E402
from opspilot.orchestrator import create_progress_tables  # noqa: E402
from opspilot.users import save_user  # noqa: E402

parser = argparse.ArgumentParser(description="Create the tables and load the products.")
parser.add_argument("--demo", action="store_true")
parser.add_argument("--cloud", action="store_true")
args = parser.parse_args()
if args.cloud:
    # Hidden while typing, because the address contains the password.
    os.environ["DATABASE_URL"] = getpass.getpass("Paste the database address (you won't see it): ").strip()

try:
    with open_database() as conn:
        create_tables(conn)
        fill_from_files(conn)
        shop = load_catalogue(conn)
        if args.demo:
            for user in ACCOUNTS:
                save_user(conn, user, PASSWORD)
    create_progress_tables(os.environ["DATABASE_URL"])
except KeyError as problem:
    sys.exit(f"{problem} is missing. In a codespace, rebuild the container.")
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")
except psycopg.Error as problem:
    sys.exit(f"Nothing was changed, because of a mistake in data/shop/: {problem}")
print(f"Ready: {len(shop.products)} products, {len(shop.discounts)} discounts, "
      f"{len(shop.delivery)} delivery towns.")
if args.demo:
    print(f"Demo accounts: {', '.join(user.name for user in ACCOUNTS)}.")

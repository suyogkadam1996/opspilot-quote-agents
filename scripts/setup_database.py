"""Create the tables and load the shop's products and prices.

    python scripts/setup_database.py

Run it again after changing a file in data/shop/.
"""

import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.catalogue import create_tables, fill_from_files, load_catalogue, open_database  # noqa: E402
from opspilot.orchestrator import create_progress_tables  # noqa: E402

try:
    with open_database() as conn:
        create_tables(conn)
        fill_from_files(conn)
        shop = load_catalogue(conn)
    create_progress_tables(os.environ["DATABASE_URL"])
except KeyError as problem:
    sys.exit(f"{problem} is missing. In a codespace, rebuild the container.")
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")
except psycopg.Error as problem:
    sys.exit(f"Nothing was changed, because of a mistake in data/shop/: {problem}")
print(f"Ready: {len(shop.products)} products, {len(shop.discounts)} discounts, "
      f"{len(shop.delivery)} delivery towns.")

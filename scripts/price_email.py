"""Try the first two workers on one email. Nothing is saved; quote.py does the real work.

    python scripts/price_email.py data/emails/hotel.txt
"""

import sys
from datetime import date
from pathlib import Path

import psycopg
from _show import show_price  # also makes the opspilot folder findable

from opspilot.ai import AIUnavailable, MessageRefused, connect  # noqa: E402
from opspilot.catalogue import load_catalogue, open_database  # noqa: E402
from opspilot.pricer import calculate  # noqa: E402
from opspilot.reader import read_email  # noqa: E402

if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
    sys.exit("Which email?  python scripts/price_email.py data/emails/hotel.txt")
email, today = Path(sys.argv[1]).read_text(encoding="utf-8"), date.today()

try:
    with open_database() as conn:
        catalogue = load_catalogue(conn)
except KeyError as problem:
    sys.exit(f"{problem} is missing. In a codespace, rebuild the container.")
except psycopg.errors.UndefinedTable:
    sys.exit("There is no catalogue yet. Run:  python scripts/setup_database.py")
except psycopg.OperationalError:
    sys.exit("Can't reach the database. Is it running?")

try:
    reading = read_email(connect(), email, today)
except MessageRefused as problem:
    sys.exit(f"{problem}\nNext step:  give to a person")
except AIUnavailable as problem:
    sys.exit(f"The Reader can't work now. {problem}")
price = calculate(reading, catalogue, today)

show_price(reading.needs, price)
print(f"\nNext step: {price.next_step}")

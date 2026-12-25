"""Read one email and calculate its price: worker 1, then worker 2.

    python scripts/price_email.py data/emails/hotel.txt
"""

import sys
from datetime import date
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.ai import AIUnavailable, MessageRefused, connect  # noqa: E402
from opspilot.catalogue import load_catalogue, open_database  # noqa: E402
from opspilot.pricer import VAT_PERCENT, calculate  # noqa: E402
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


def row(text: str, amount) -> None:
    print(f"{text:<52}{amount:>12,.2f} EUR")


needs = reading.needs
print(f"\nCustomer: {needs.contact_name or '?'}, {needs.company or '?'}\n")
for line in price.lines:
    discount = f" (-{line.discount_percent.normalize():f}%)" if line.discount_percent else ""
    row(f"{line.quantity} x {line.product.name} at {line.product.price}{discount}", line.total)
if price.next_step == "write the quote":
    row(f"Delivery to {needs.delivery_town}", price.delivery)
    row("Without tax", price.net)
    row(f"VAT {VAT_PERCENT}%", price.vat)
    row("TOTAL", price.total)
elif price.lines:
    print("No total yet: something is still open.")
print()
for title, texts in [("Ask", price.questions), ("Problem", price.problems), ("Note", price.notes)]:
    for text in texts:
        print(f"{title + ':':<10}{text}")
print(f"\nNext step: {price.next_step}")

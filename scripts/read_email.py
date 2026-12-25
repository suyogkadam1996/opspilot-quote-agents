"""Try the Reader on one email.

    python scripts/read_email.py data/emails/hotel.txt
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.ai import AIUnavailable, MessageRefused, connect  # noqa: E402
from opspilot.reader import read_email  # noqa: E402

if len(sys.argv) != 2:
    sys.exit("Which email?  python scripts/read_email.py data/emails/hotel.txt")
path = Path(sys.argv[1])
if not path.is_file():
    sys.exit(f"There is no file {path}. Look in data/emails/.")
email = path.read_text(encoding="utf-8")

print(f"--- The email ---\n{email.strip()}\n\n--- What the Reader found ---")
try:
    reading = read_email(connect(), email, date.today())
except MessageRefused as problem:
    sys.exit(f"{problem}\nNext step:  give to a person")
except AIUnavailable as problem:
    sys.exit(f"The Reader can't work now. {problem}")

needs = reading.needs
if needs.is_quote_request:
    print(f"Customer:   {needs.contact_name or '?'}, {needs.company or '?'}")
    for item in needs.items:
        print(f"Product:    {item.quantity or '?'} x {item.product}" + (f" ({item.details})" if item.details else ""))
    print(f"Deliver by: {needs.deliver_by or '?'}")
    print(f"Deliver to: {needs.delivery_place or '?'}")
else:
    print("This is not a request for a price.")
for question in reading.missing:
    print(f"Missing:    {question}")
for note in reading.to_check:
    print(f"Check:      {note}")
print(f"\nNext step:  {reading.next_step}")

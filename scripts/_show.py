"""Shared by the scripts: prints a price the way a person wants to read it."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from opspilot.pricer import VAT_PERCENT, Price  # noqa: E402
from opspilot.reader import Needs  # noqa: E402


def row(text: str, amount) -> None:
    print(f"{text:<52}{amount:>12,.2f} EUR")


def show_price(needs: Needs, price: Price) -> None:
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

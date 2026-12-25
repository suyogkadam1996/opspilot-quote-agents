"""Worker 2, the Pricer: finds each product in the catalogue and calculates the price.

There is no AI in this file, on purpose. An AI can get a sum wrong and still sound sure,
and a trick email could talk it into a lower price. Code gives the same result every time.

Three things can happen:
  everything is clear       -> "write the quote", with exact prices
  a detail is missing       -> "ask the customer"; all questions are collected first, so the
                               customer gets one email and not three
  our rules can't decide    -> "give to a person", for example an unknown town
"""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from .catalogue import Catalogue, Product
from .reader import Item, Reading

VAT_PERCENT = Decimal(19)  # German sales tax
PACKING_DAYS = 5           # from "in stock" to "delivered"
SAME_TYPE = {"couch": "sofa", "bookcase": "shelf", "bookshelf": "shelf", "barstool": "stool",
             "shelves": "shelf", "bookshelves": "shelf", "benches": "bench", "couches": "sofa"}
SMALL_WORDS = {"a", "an", "and", "in", "of", "or", "the", "for", "with", "made", "cm", "x", "colour",
               "color", "new", "size", "sized"}
SAME_TAG = {"café": "cafe", "wood": "wooden", "sit-stand": "standing", "big": "large"}


@dataclass(frozen=True)
class Line:
    """One row of the quote."""

    product: Product
    quantity: int
    discount_percent: Decimal
    total: Decimal
    ready_on: date


@dataclass
class Price:
    """What the Pricer hands to the next worker."""

    lines: list[Line] = field(default_factory=list)
    delivery: Decimal | None = None
    questions: list[str] = field(default_factory=list)  # for the customer
    problems: list[str] = field(default_factory=list)   # only a person can decide
    notes: list[str] = field(default_factory=list)      # good to know for our team

    @property
    def next_step(self) -> str:
        if self.problems:
            return "give to a person"
        return "ask the customer" if self.questions else "write the quote"

    @property
    def net(self) -> Decimal:
        return sum((line.total for line in self.lines), Decimal(0)) + (self.delivery or 0)

    @property
    def vat(self) -> Decimal:
        return cents(self.net * VAT_PERCENT / 100)

    @property
    def total(self) -> Decimal:
        return self.net + self.vat


def cents(amount: Decimal) -> Decimal:
    """Round to cents the way shops do: half a cent goes up."""
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate(reading: Reading, catalogue: Catalogue, today: date) -> Price:
    """The whole job, from the Reader's list to a finished price."""
    needs = reading.needs
    price = Price(questions=list(reading.missing), notes=list(reading.to_check))
    if not needs.is_quote_request:
        price.problems.append("This email is not a request for a price.")
        return price

    for item in needs.items:
        product = find_product(item, catalogue, price)
        if product and item.quantity:
            price.lines.append(make_line(product, item.quantity, catalogue, today))

    for line in price.lines:
        if needs.deliver_by and line.ready_on > needs.deliver_by:
            price.problems.append(
                f"{line.quantity} x {line.product.name} can be delivered from {line.ready_on}, "
                f"but the customer needs them by {needs.deliver_by}.")
        elif line.quantity > line.product.stock:
            price.notes.append(
                f"Only {line.product.stock} x {line.product.name} in stock. "
                f"The rest must be made; ready on {line.ready_on}.")

    if needs.delivery_town:
        price.delivery = catalogue.delivery.get(needs.delivery_town.strip().lower())
        if price.delivery is None:
            price.problems.append(f"No delivery price for {needs.delivery_town}.")
    return price


def make_line(product: Product, quantity: int, catalogue: Catalogue, today: date) -> Line:
    percent = next((p for minimum, p in catalogue.discounts if quantity >= minimum), Decimal(0))
    total = cents(product.price * quantity * (100 - percent) / 100)
    days = PACKING_DAYS + (0 if quantity <= product.stock else product.lead_days)
    return Line(product, quantity, percent, total, today + timedelta(days=days))


def find_product(item: Item, catalogue: Catalogue, price: Price) -> Product | None:
    """Find the ONE product the customer means. If that is not clear, add a question."""
    types = {p.type for p in catalogue.products}
    kind = _type_of(item.product, types)
    if kind is None:
        price.problems.append(f"Not in our catalogue: {item.product}.")
        return None

    all_tags = {tag for p in catalogue.products for tag in p.tags}
    wanted = _tags(f"{item.product} {item.details or ''}", all_tags)
    same_type = [p for p in catalogue.products if p.type == kind]
    # A product fits only if it has EVERY property the customer named.
    fits = [p for p in same_type if wanted <= p.tags]

    if len(fits) > 1:
        # Still open? Look at the customer's exact words: the Reader may have shortened
        # "dining chairs in oak" to "chair, oak".
        exact = _tags(item.quote, all_tags)
        narrowed = [p for p in fits if exact <= p.tags]
        if len(narrowed) == 1:
            fits = narrowed
            price.notes.append(f"Chose {fits[0].name} because of the words '{' '.join(item.quote.split())}'.")

    if len(fits) == 1:
        unknown = _unknown_words(item.details, fits[0], all_tags)
        if unknown:
            price.notes.append(f"{fits[0].name}: please check the wish '{' '.join(unknown)}'.")
        return fits[0]
    if fits:
        price.questions.append(f"Which {kind} do you want: {_names(fits)}?")
    else:
        asked = " ".join(filter(None, [item.product, item.details]))
        price.questions.append(
            f"We don't have exactly this: {asked}. Would one of these fit: {_names(same_type)}?")
    return None


def _type_of(text: str, types: set[str]) -> str | None:
    """The LAST type word counts: a "desk chair" is a chair."""
    found = None
    for word in _words(text):
        for form in (word, word.removesuffix("s")):
            form = SAME_TYPE.get(form, form)
            if form in types:
                found = form
    return found


def _tags(text: str, all_tags: set[str]) -> set[str]:
    words = _words(text)
    words += [part for word in words if "-" in word for part in word.split("-")]  # height-adjustable
    return {SAME_TAG.get(word, word) for word in words} & all_tags


def _unknown_words(text: str | None, product: Product, all_tags: set[str]) -> list[str]:
    """Wishes the catalogue has no word for. We can't check them, so a person should see them."""
    known = all_tags | SMALL_WORDS | set(_words(product.name)) | {product.type, product.type + "s"}
    return [word for word in _words(text or "") if SAME_TAG.get(word, word) not in known]


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text.lower())


def _names(products: list[Product]) -> str:
    return ", ".join(p.name for p in products)

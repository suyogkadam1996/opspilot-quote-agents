"""Tests for the Pricer. No AI is involved. Expected amounts were worked out by hand."""

import shutil
from datetime import date
from decimal import Decimal

import psycopg
import pytest

from opspilot.catalogue import SHOP_FILES, create_tables, fill_from_files, load_catalogue
from opspilot.pricer import calculate, cents
from opspilot.reader import Item, Needs, Reading

TODAY = date(2026, 12, 25)
# As the real AI returned it: "dining" is only in the exact words.
CHAIRS = Item(product="chair", quantity=40, details="oak", quote="40 dining chairs in oak")
TABLES = Item(product="table", quantity=10, details="square", quote="10 square tables")


def ask(catalogue, *items, by=date(2027, 3, 1), town="Konstanz", missing=()):
    needs = Needs(is_quote_request=True, items=items, deliver_by=by, delivery_town=town)
    return calculate(Reading(needs, missing=list(missing)), catalogue, TODAY)


def one(catalogue, product, quantity=1, details=None, quote=None, **more):
    item = Item(product=product, quantity=quantity, details=details, quote=quote or product)
    return ask(catalogue, item, **more)


def test_hotel_total(catalogue):
    price = ask(catalogue, CHAIRS, TABLES)
    assert [line.product.sku for line in price.lines] == ["CH-101", "TB-101"]
    assert [line.total for line in price.lines] == [Decimal("3204.00"), Decimal("2080.50")]
    assert price.delivery == Decimal("120.00")
    assert price.net == Decimal("5404.50")
    assert price.vat == Decimal("1026.86")    # 1026.855 rounded up
    assert price.total == Decimal("6431.36")
    assert price.next_step == "write the quote"
    assert any("Only 25 x Oak dining chair in stock" in note for note in price.notes)


@pytest.mark.parametrize("quantity, percent", [
    (9, 0), (10, 5), (24, 5), (25, 10), (49, 10), (50, 15), (500, 15)])
def test_discount_borders(catalogue, quantity, percent):
    price = one(catalogue, "stackable chair", quantity)
    assert price.lines[0].discount_percent == percent


def test_half_a_cent_goes_up():
    assert cents(Decimal("0.125")) == Decimal("0.13")
    assert cents(Decimal("0.135")) == Decimal("0.14")


@pytest.mark.parametrize("product, details, sku", [
    ("dining chair", "oak", "CH-101"),
    ("bar stool", "black metal", "ST-102"),
    ("table", "small round", "TB-102"),
    ("café table", None, "TB-102"),
    ("Couch", "leather", "SF-102"),
    ("desk chair", "office", "CH-201"),
    ("standing desks", None, "DK-102"),
    ("desk", "height-adjustable", "DK-102"),
    ("bookshelves", None, "SH-101"),
])
def test_finds_the_right_product(catalogue, product, details, sku):
    price = one(catalogue, product, details=details)
    assert [line.product.sku for line in price.lines] == [sku]


def test_several_products_fit_so_we_ask(catalogue):
    price = one(catalogue, "bar stool", None, quote="some bar stools", town=None,
                missing=["How many?", "Which town?"])
    assert price.next_step == "ask the customer"
    # Everything in one email: the Reader's questions and ours.
    assert price.questions[:2] == ["How many?", "Which town?"]
    assert "Beech bar stool, Black metal bar stool" in price.questions[2]


def test_wrong_material_is_never_sold_silently(catalogue):
    price = one(catalogue, "bar stool", 5, details="oak")
    assert price.lines == []
    assert "We don't have exactly this: bar stool oak" in price.questions[0]


def test_unknown_wish_is_shown_to_our_team(catalogue):
    price = one(catalogue, "dining chair", details="oak, foldable")
    assert price.lines[0].product.sku == "CH-101"
    assert price.notes == ["Oak dining chair: please check the wish 'foldable'."]


def test_unknown_product_and_town_go_to_a_person(catalogue):
    assert one(catalogue, "swimming pool").problems == ["Not in our catalogue: swimming pool."]
    price = one(catalogue, "dining chair", details="oak", town="Paris")
    assert price.next_step == "give to a person"
    assert price.problems == ["No delivery price for Paris."]


def test_too_late_goes_to_a_person(catalogue):
    # 40 chairs: 25 in stock, so 35 days to make the rest + 5 days = 3 February.
    assert ask(catalogue, CHAIRS, by=date(2027, 2, 3)).next_step == "write the quote"
    late = ask(catalogue, CHAIRS, by=date(2027, 2, 2))
    assert late.next_step == "give to a person"
    assert "from 2027-02-03" in late.problems[0]


def test_complaint_gets_no_price(catalogue):
    price = calculate(Reading(Needs(is_quote_request=False)), catalogue, TODAY)
    assert price.next_step == "give to a person" and price.lines == []


def test_a_mistake_in_a_file_keeps_the_old_prices(database, tmp_path):
    before = load_catalogue(database)
    folder = shutil.copytree(SHOP_FILES, tmp_path / "shop")
    products = folder / "products.csv"
    products.write_text(products.read_text(encoding="utf-8").replace("89.00", "-89.00"),
                        encoding="utf-8")
    with pytest.raises(psycopg.errors.CheckViolation), database.transaction():
        fill_from_files(database, folder)
    assert load_catalogue(database) == before


def test_setup_can_run_twice(database):
    create_tables(database)
    fill_from_files(database)
    database.commit()  # an open change would keep the tables locked for the next tests
    assert len(load_catalogue(database).products) == 19

"""Tests for the online start-up. The real start of Sentinel is rehearsed by hand, not here."""

import pytest

from opspilot.demo import forget_old_visits, prepare
from opspilot.gateway import direct_address, other_database
from opspilot.orchestrator import open_orchestrator

NEON = "postgresql://me:se-pooler.cret@ep-cool-sun-123{}.us-east-2.aws.neon.tech/neondb?sslmode=require"


def test_neon_is_always_used_directly():
    """The password in this example contains "-pooler." too, and must not change."""
    assert direct_address(NEON.format("-pooler")) == NEON.format("")
    assert direct_address(NEON.format("")) == NEON.format("")


@pytest.mark.parametrize("url", ["postgresql://a:b@db:5432/opspilot", "postgresql://a:b@my-pooler.example/x", ""])
def test_other_addresses_stay_as_they_are(url):
    assert direct_address(url) == url


def test_other_database_keeps_the_settings():
    assert other_database(NEON.format(""), "sentinel") == NEON.format("").replace("/neondb?", "/sentinel?")


def test_old_visits_are_forgotten_completely(database, database_url):
    old, new = prepare(database_url, "old-visitor"), prepare(database_url, "new-visitor")
    with open_orchestrator(database_url) as office:
        office.decide(old, "approve", "Nina")
        office.book.conn.execute(
            "UPDATE requests SET updated_at = now() - interval '8 days' WHERE id = %s", (old,))
        assert forget_old_visits(database_url) == 1
        with pytest.raises(LookupError):
            office.book.find(old)
        assert office.progress(old)[0] == {} and office.book.sent(old) == []
        assert office.book.find(new)["status"] == "waiting for approval"

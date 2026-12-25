"""Keys for the agents of other teams."""

import hashlib
import secrets

import psycopg


def _scramble(key: str) -> str:
    # A plain hash is enough here: these keys are long and random, not chosen by people.
    return hashlib.sha256(key.encode()).hexdigest()


def create_partner(conn: psycopg.Connection, name: str) -> str:
    """Add a partner, or give an existing one a new key. The key is shown only this once."""
    key = f"op-{secrets.token_urlsafe(32)}"
    conn.execute(
        "INSERT INTO partners (name, key_hash) VALUES (%s, %s)"
        " ON CONFLICT (name) DO UPDATE SET key_hash = excluded.key_hash, active = true",
        (name, _scramble(key)))
    return key


def find_partner(conn: psycopg.Connection, key: str) -> str | None:
    row = conn.execute("SELECT name FROM partners WHERE key_hash = %s AND active",
                       (_scramble(key),)).fetchone()
    return row[0] if row else None


def disable_partner(conn: psycopg.Connection, name: str) -> bool:
    return conn.execute(
        "UPDATE partners SET active = false WHERE name = %s", (name,)).rowcount == 1

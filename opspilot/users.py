"""Sign-in for the web app.

People choose passwords that can be guessed, so they get scrypt: a hash that is slow on purpose,
with a random "salt" per person.
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass

import psycopg

_COST = {"n": 2**14, "r": 8, "p": 1}  # about 50 ms and 16 MB per check


@dataclass(frozen=True)
class User:
    email: str
    name: str
    role: str  # "sales", "manager" or "finance"


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_COST)
    return "$".join([base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


# Checked when the email is unknown, so an unknown email takes as long as a wrong password.
_NOBODY = hash_password(secrets.token_hex())


def save_user(conn: psycopg.Connection, user: User, password: str):
    conn.execute(
        "INSERT INTO users (email, name, role, password_hash) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (email) DO UPDATE SET name = excluded.name, role = excluded.role,"
        " password_hash = excluded.password_hash",
        (user.email, user.name, user.role, hash_password(password)))


def sign_in(conn: psycopg.Connection, email: str, password: str) -> User | None:
    row = conn.execute("SELECT email, name, role, password_hash FROM users WHERE email = %s",
                       (email.strip().lower(),)).fetchone()
    salt, digest = (row[3] if row else _NOBODY).split("$")
    found = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), **_COST)
    if hmac.compare_digest(found, base64.b64decode(digest)) and row:
        return User(*row[:3])
    return None

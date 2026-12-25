"""Shared by the tests: a fresh database, separate from the one you work with."""

import os

import psycopg
import pytest

from opspilot.catalogue import create_tables, fill_from_files, load_catalogue


@pytest.fixture(scope="session")
def database():
    main = os.environ["DATABASE_URL"]
    with psycopg.connect(main, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS opspilot_test WITH (FORCE)")
        conn.execute("CREATE DATABASE opspilot_test")
    with psycopg.connect(main.rpartition("/")[0] + "/opspilot_test") as conn:
        create_tables(conn)
        fill_from_files(conn)
        conn.commit()
        yield conn


@pytest.fixture(scope="session")
def catalogue(database):
    return load_catalogue(database)

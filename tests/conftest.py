"""Shared by the tests: a fresh database, separate from the one you work with."""

import os

import psycopg
import pytest

from opspilot.catalogue import create_tables, fill_from_files, load_catalogue
from opspilot.orchestrator import create_progress_tables


@pytest.fixture(scope="session")
def database_url():
    main = os.environ["DATABASE_URL"]
    with psycopg.connect(main, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS opspilot_test WITH (FORCE)")
        conn.execute("CREATE DATABASE opspilot_test")
    return main.rpartition("/")[0] + "/opspilot_test"


@pytest.fixture(scope="session")
def database(database_url):
    create_progress_tables(database_url)
    with psycopg.connect(database_url) as conn:
        create_tables(conn)
        fill_from_files(conn)
        conn.commit()
        yield conn


@pytest.fixture(scope="session")
def catalogue(database):
    return load_catalogue(database)

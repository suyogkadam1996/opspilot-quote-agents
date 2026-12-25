"""Prepares a database: tables, products and prices, and the demo accounts. Safe to run again."""

import psycopg

from .catalogue import Catalogue, create_tables, fill_from_files, load_catalogue
from .demo import ACCOUNTS, PASSWORD
from .orchestrator import create_progress_tables
from .users import save_user


def prepare_database(database_url: str, demo: bool) -> Catalogue:
    with psycopg.connect(database_url) as conn:
        create_tables(conn)
        fill_from_files(conn)
        shop = load_catalogue(conn)
        if demo:
            for user in ACCOUNTS:
                save_user(conn, user, PASSWORD)
    create_progress_tables(database_url)
    return shop

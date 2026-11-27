"""Small synchronous database dependency; no in-memory fallback."""

import os

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()


def get_connection():
    url = os.getenv(
        "DATABASE_URL", "postgresql://ais:ais_local_only@127.0.0.1:5433/ais"
    )
    with psycopg.connect(url, connect_timeout=3, row_factory=dict_row) as connection:
        yield connection

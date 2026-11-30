"""Локальное хранилище курсов валют"""

import sqlite3
import logging
from pathlib import Path
from datetime import date
from decimal import Decimal
from contextlib import closing

from prime.cbr import get_rate

log = logging.getLogger(__name__)

PATH = Path("data/hw4_rates.sqlite")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fx_rates (
    on_date TEXT NOT NULL,
    currency TEXT NOT NULL,
    cbr_date TEXT NOT NULL,
    rate TEXT NOT NULL,
    PRIMARY KEY (on_date, currency));
"""


def connect(path=PATH):
    """Подключение к локальной базе."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    return connection


def read_rate(day, currency, path=PATH):
    """Получение сохранённого курса."""
    with closing(connect(path)) as connection:
        row = connection.execute(
            """
            SELECT cbr_date, rate
            FROM fx_rates
            WHERE on_date = ? AND currency = ?
            """,
            (str(day), currency)).fetchone()
    if row is None:
        return None
    return date.fromisoformat(row[0]), Decimal(row[1])


def save_rate(day, currency, cbr_date, rate, path=PATH):
    """Сохранение или обновление курса."""
    with closing(connect(path)) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO fx_rates
                    (on_date, currency, cbr_date, rate)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (on_date, currency) DO UPDATE SET
                    cbr_date = excluded.cbr_date,
                    rate = excluded.rate
                """,
                (str(day), currency, str(cbr_date), str(rate)))


def cached_rate(day, currency, path=PATH):
    """Получение курса из базы или API ЦБ."""
    saved = read_rate(day, currency, path)
    if saved is not None:
        log.info("%s %s: курс взят из SQLite", day, currency)
        return saved
    log.info("%s %s: запрос к API ЦБ", day, currency)
    cbr_date, rate = get_rate(day, currency)
    save_rate(day, currency, cbr_date, rate, path)
    return cbr_date, rate


def count_rates(path=PATH):
    """Количество сохранённых курсов."""
    with closing(connect(path)) as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM fx_rates").fetchone()[0]


def refresh_rate(day, currency, path=PATH):
    """Принудительное обновление сохранённого курса."""
    log.info("%s %s: принудительное обновление курса", day, currency)
    cbr_date, rate = get_rate(day, currency)
    save_rate(day, currency, cbr_date, rate, path)
    return cbr_date, rate
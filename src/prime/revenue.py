"""Расчет дневной выручки ПРАЙМ"""

from datetime import date, datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import text


def variant_settings(variant):
    """Определение периода и валюты по номеру варианта."""
    if variant < 1:
        raise ValueError("Номер варианта должен быть положительным")
    start = date(2025, 4, 7) + timedelta(days=variant - 1)
    end = start + timedelta(days=7)
    currency = ["USD", "CNY", "JPY"][(variant - 1) % 3]
    return start, end, currency


def postgres_daily(connection, start, end):
    """Расчет дневных показателей в PostgreSQL"""
    sql = text("""
        SELECT
            CAST(paid_at AT TIME ZONE 'UTC' AS date) AS day,
            COUNT(*) AS attempts,
            COUNT(*) FILTER (WHERE status = 'success') AS successful,
            CAST(COALESCE(SUM(amount) FILTER
                (WHERE status = 'success'), 0) * 100 AS bigint)
                AS revenue_kopecks
        FROM prime.payments
        WHERE paid_at >= :start AND paid_at < :end
        GROUP BY 1
        ORDER BY 1
    """)
    params = {
        "start": datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc),
        "end": datetime.combine(end, datetime.min.time(), tzinfo=timezone.utc)}
    return connection.execute(sql, params).fetchall()


def daily_frame(rows, start, end):
    """Формирование таблицы со всеми днями периода."""
    values = {
        pd.Timestamp(day).date(): (int(attempts), int(successful), int(revenue))
        for day, attempts, successful, revenue in rows}
    result = []
    for i in range((end - start).days):
        day = start + timedelta(days=i)
        attempts, successful, revenue = values.get(day, (0, 0, 0))
        result.append({
            "day": day,
            "attempts": attempts,
            "successful": successful,
            "revenue_kopecks": revenue})
    return pd.DataFrame(result)


def clickhouse_daily(client, start, end):
    """Расчет дневных показателей в ClickHouse"""
    sql = """
        SELECT
            toDate(paid_at, 'UTC') AS day,
            count(*) AS attempts,
            countIf(status = 'success') AS successful,
            toInt64(sumIf(amount, status = 'success') * 100)
                AS revenue_kopecks
        FROM prime.payments
        WHERE paid_at >= toDateTime({start:String}, 'UTC')
          AND paid_at < toDateTime({end:String}, 'UTC')
        GROUP BY day
        ORDER BY day
    """
    params = {
        "start": f"{start} 00:00:00",
        "end": f"{end} 00:00:00"}
    return client.query(sql, parameters=params).result_rows


def compare_daily(postgres, clickhouse):
    """Сверка дневных показателей двух баз"""
    columns = ["attempts", "successful", "revenue_kopecks"]
    pg = postgres.set_index("day")
    ch = clickhouse.set_index("day")
    if not pg.index.equals(ch.index):
        raise ValueError("Даты в двух базах не совпадают")
    for day in pg.index:
        for column in columns:
            if pg.loc[day, column] != ch.loc[day, column]:
                raise ValueError(
                    f"Расхождение за {day}: {column}. "
                    f"PostgreSQL: {pg.loc[day, column]}, "
                    f"ClickHouse: {ch.loc[day, column]}")
    print("Все дневные показатели PostgreSQL и ClickHouse совпадают")
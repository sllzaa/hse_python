"""Недельный отчет по выручке ПРАЙМ"""

import argparse
import logging
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd
from datetime import date

from prime.config import get_engine
from prime.revenue import variant_settings, postgres_daily, daily_frame
from prime.store import cached_rate, refresh_rate, PATH
from prime.cbr import RateError

log = logging.getLogger(__name__)


def build_report(daily, currency, path=PATH, refresh_day=None):
    """Добавление курсов и валютной выручки к дневным показателям."""
    result = []
    for row in daily.itertuples(index=False):
        revenue_rub = Decimal(int(row.revenue_kopecks)) / Decimal(100)
        revenue_rub = revenue_rub.quantize(Decimal("0.01"))
        record = {
            "day": row.day,
            "attempts": row.attempts,
            "successful": row.successful,
            "revenue_kopecks": row.revenue_kopecks,
            "revenue_rub": revenue_rub,
            "currency": currency,
            "cbr_date": None,
            "rate": None,
            "revenue_foreign": None,
            "rate_error": ""}
        try:
            if row.day == refresh_day:
                cbr_date, rate = refresh_rate(row.day, currency, path)
            else:
                cbr_date, rate = cached_rate(row.day, currency, path)
            record["cbr_date"] = cbr_date
            record["rate"] = rate
            record["revenue_foreign"] = (revenue_rub / rate).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP)
        except RateError as error:
            record["rate_error"] = str(error)
            log.warning("%s: курс недоступен — %s", row.day, error)
        result.append(record)
    return pd.DataFrame(result)


def weekly_report(variant, path=PATH, refresh_day=None):
    """Получение недельной выручки и курсов валют."""
    start, end, currency = variant_settings(variant)
    engine = get_engine()
    try:
        with engine.connect() as connection:
            rows = postgres_daily(connection, start, end)
    finally:
        engine.dispose()
    daily = daily_frame(rows, start, end)
    return build_report(daily, currency, path, refresh_day)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Недельный отчёт по выручке ПРАЙМ")
    parser.add_argument("--variant", type=int, required=True)
    parser.add_argument("--cache", type=Path, default=PATH)
    parser.add_argument("--refresh-date", type=date.fromisoformat)
    args = parser.parse_args(argv)
    start, end, _ = variant_settings(args.variant)
    if args.refresh_date is not None:
        if not start <= args.refresh_date < end:
            parser.error("Дата обновления должна входить в период отчёта")
    Path("logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler("logs/hw4.log", encoding="utf-8"),
            logging.StreamHandler()])
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    try:
        report = weekly_report(args.variant, args.cache, args.refresh_date)
    except Exception as error:
        log.error("Ошибка формирования отчёта: %s", type(error).__name__)
        return 1
    print(f"\nНедельный отчёт. Вариант {args.variant}\n")
    display = report.astype(object).where(report.notna(), "")
    print(display.to_string(index=False))
    print("\nВсего дней:", len(report))
    print("Выручка в рублях:", report["revenue_rub"].sum())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
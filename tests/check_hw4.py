"""Четыре обязательные проверки ДЗ-4"""

import logging
from pathlib import Path
from datetime import timedelta
from tempfile import TemporaryDirectory
from collections import Counter
from unittest.mock import patch

import pandas as pd
import requests
import requests_mock
import argparse

from prime.config import get_engine
from prime.revenue import variant_settings, postgres_daily, daily_frame
from prime.report import build_report
from prime.store import count_rates
from prime.cbr import URL


def run_test(daily, currency, path, failed_day, status=None):
    """Формирование отчёта с подсчётом HTTP-запросов."""
    with requests_mock.Mocker(real_http=True) as api:
        if status is not None:
            day = failed_day.strftime("%d/%m/%Y")
            api.get(f"{URL}?date_req={day}", status_code=status)
        with patch("prime.cbr.requests.get", wraps=requests.get) as get:
            report = build_report(daily, currency, path)
            calls = Counter(
                call.kwargs["params"]["date_req"]
                for call in get.call_args_list)
    return report, calls


def show_result(title, report, calls, path):
    """Вывод результатов проверки."""
    print(f"\n{title}")
    print("Всего запросов:", sum(calls.values()))
    print("Запросы по датам:", dict(calls))
    print("Записей в SQLite:", count_rates(path))
    print("Дней в отчёте:", len(report))
    print("Выручка в рублях:", report["revenue_rub"].sum())
    print(report[
        ["day", "revenue_rub", "rate", "revenue_foreign", "rate_error"]].to_string(index=False))


def check_rubles(report, daily):
    """Проверка сохранности рублёвых показателей."""
    assert len(report) == 7
    assert report["day"].tolist() == daily["day"].tolist()
    for column in ["attempts", "successful", "revenue_kopecks"]:
        assert report[column].tolist() == daily[column].tolist()


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", type=int, required=True)
    args = parser.parse_args()
    start, end, currency = variant_settings(args.variant)
    failed_day = start + timedelta(days=3)
    failed_key = failed_day.strftime("%d/%m/%Y")
    engine = get_engine()
    try:
        with engine.connect() as connection:
            rows = postgres_daily(connection, start, end)
    finally:
        engine.dispose()
    daily = daily_frame(rows, start, end)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "test_503.sqlite"
        path403 = Path(folder) / "test_403.sqlite"
        # Тест 1. Ошибка 503
        report1, calls1 = run_test(
            daily, currency, path, failed_day, 503)
        show_result("ТЕСТ 1: ошибка 503", report1, calls1, path)
        check_rubles(report1, daily)
        assert calls1[failed_key] == 3
        assert sum(calls1.values()) == 9
        assert count_rates(path) == 6
        missing = report1[report1["revenue_foreign"].isna()]
        assert missing["day"].tolist() == [failed_day]
        assert missing["rate_error"].iloc[0] == "HTTP 503"
        print("ТЕСТ 1 ПРОЙДЕН")
        # Тест 2. Восстановление после сбоя
        report2, calls2 = run_test(
            daily, currency, path, failed_day)
        show_result("ТЕСТ 2: восстановление", report2, calls2, path)
        check_rubles(report2, daily)
        assert calls2 == Counter({failed_key: 1})
        assert count_rates(path) == 7
        assert report2["revenue_foreign"].notna().all()
        print("ТЕСТ 2 ПРОЙДЕН")
        # Тест 3. Повторный запуск
        report3, calls3 = run_test(
            daily, currency, path, failed_day)
        show_result("ТЕСТ 3: повторный запуск", report3, calls3, path)
        check_rubles(report3, daily)
        assert sum(calls3.values()) == 0
        assert count_rates(path) == 7
        pd.testing.assert_frame_equal(report2, report3)
        print("ТЕСТ 3 ПРОЙДЕН")
        # Тест 4. Ошибка 403
        report4, calls4 = run_test(
            daily, currency, path403, failed_day, 403)
        show_result("ТЕСТ 4: ошибка 403", report4, calls4, path403)
        check_rubles(report4, daily)
        assert calls4[failed_key] == 1
        assert sum(calls4.values()) == 7
        assert count_rates(path403) == 6
        missing = report4[report4["revenue_foreign"].isna()]
        assert missing["day"].tolist() == [failed_day]
        assert missing["rate_error"].iloc[0] == "HTTP 403"
        print("ТЕСТ 4 ПРОЙДЕН")
    print("\nВСЕ ЧЕТЫРЕ ТЕСТА ПРОЙДЕНЫ")


if __name__ == "__main__":
    main()
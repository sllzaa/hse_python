"""Проверка обновления исправленного курса ЦБ"""

import argparse
import logging
import xml.etree.ElementTree as ET

from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import requests_mock

from prime.revenue import variant_settings
from prime.report import weekly_report, main as report_main
from prime.store import count_rates
from prime.cbr import fetch_xml, URL


def corrected_xml(content, currency):
    """Создание тестовой копии XML с исправленным курсом."""
    root = ET.fromstring(content)
    for valute in root.iter("Valute"):
        if valute.findtext("CharCode") == currency:
            nominal = Decimal(valute.findtext("Nominal"))
            value = Decimal(
                valute.findtext("Value").replace(",", "."))
            new_value = value + Decimal("1")
            new_rate = new_value / nominal
            valute.find("Value").text = format(
                new_value, "f").replace(".", ",")
            unit = valute.find("VunitRate")
            if unit is None:
                unit = ET.SubElement(valute, "VunitRate")
            unit.text = format(
                new_rate, "f").replace(".", ",")
            return ET.tostring(
                root, encoding="utf-8", xml_declaration=True), new_rate
    raise ValueError("Валюта не найдена в XML")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", type=int, required=True)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s")
    start, end, currency = variant_settings(args.variant)
    day = start + timedelta(days=3)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "refresh_test.sqlite"
        # Отчет до исправления курса
        before = weekly_report(args.variant, path)
        assert before["rate"].notna().all()
        count_before = count_rates(path)
        # Получаем настоящий XML и изменяем его копию
        original = fetch_xml(day)
        modified, new_rate = corrected_xml(original, currency)
        # Подменяем ответ ЦБ и запускаем команду обновления
        with requests_mock.Mocker() as api:
            api.get(
                f"{URL}?date_req={day.strftime('%d/%m/%Y')}",
                content=modified)
            exit_code = report_main([
                "--variant", str(args.variant),
                "--cache", str(path),
                "--refresh-date", str(day)])
            assert exit_code == 0
            assert api.call_count == 1
            after = weekly_report(args.variant, path)
            assert api.call_count == 1
        count_after = count_rates(path)
        old_row = before[before["day"] == day].iloc[0]
        new_row = after[after["day"] == day].iloc[0]
        # Проверяем исправленный курс
        assert new_row["rate"] == new_rate
        assert old_row["rate"] != new_row["rate"]
        # Проверяем изменение валютной выручки
        assert old_row["revenue_foreign"] != new_row["revenue_foreign"]
        # Проверяем отсутствие дубликатов
        assert count_before == count_after == 7
        # Проверяем сохранность рублевых показателей
        columns = [
            "day", "attempts", "successful",
            "revenue_kopecks", "revenue_rub"]
        pd.testing.assert_frame_equal(
            before[columns], after[columns])
        # Проверяем остальные шесть дней
        pd.testing.assert_frame_equal(
            before[before["day"] != day],
            after[after["day"] != day])
        print("\nРЕЗУЛЬТАТ ПРОВЕРКИ ОБНОВЛЕНИЯ")
        print("Вариант:", args.variant)
        print("Дата обновления:", day)
        print("Валюта:", currency)
        print("Курс до:", old_row["rate"])
        print("Курс после:", new_row["rate"])
        print("Валютная выручка до:", old_row["revenue_foreign"])
        print("Валютная выручка после:", new_row["revenue_foreign"])
        print("Записей до:", count_before)
        print("Записей после:", count_after)
        print("Запросов при обновлении: 1")
        print("Рублёвые показатели не изменились")
        print("Остальные шесть дней не изменились")
    print("\nТЕСТ ОБНОВЛЕНИЯ КУРСА ПРОЙДЕН")


if __name__ == "__main__":
    main()
"""Получение курсов валют Банка России"""

import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal, InvalidOperation

import requests

log = logging.getLogger(__name__)

URL = "https://www.cbr.ru/scripts/XML_daily.asp"
TIMEOUT = (3, 10)
ATTEMPTS = 3


class RateError(Exception):
    """Не удалось получить корректный курс валюты."""


def fetch_xml(day):
    """Получение XML с повторными попытками."""
    params = {"date_req": day.strftime("%d/%m/%Y")}
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = requests.get(URL, params=params, timeout=TIMEOUT)
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError) as error:
            reason = type(error).__name__
        except requests.exceptions.RequestException as error:
            reason = type(error).__name__
            log.error("%s: %s", day, reason)
            raise RateError(reason) from None
        else:
            if response.status_code == 200:
                return response.content
            reason = f"HTTP {response.status_code}"
            if response.status_code != 429 and not 500 <= response.status_code < 600:
                log.error("%s: %s", day, reason)
                raise RateError(reason)
        log.warning(
            "%s: попытка %d из %d, %s",
            day, attempt, ATTEMPTS, reason)
        if attempt == ATTEMPTS:
            raise RateError(reason)
        time.sleep(2 ** (attempt - 1))


def parse_rate(content, currency):
    """Извлечение даты действия и курса за единицу валюты."""
    root = ET.fromstring(content)
    cbr_date = datetime.strptime(root.get("Date"), "%d.%m.%Y").date()
    for valute in root.iter("Valute"):
        if valute.findtext("CharCode") == currency:
            unit_rate = valute.findtext("VunitRate")
            if unit_rate:
                rate = Decimal(unit_rate.replace(",", "."))
            else:
                value = Decimal(valute.findtext("Value").replace(",", "."))
                nominal = Decimal(valute.findtext("Nominal"))
                rate = value / nominal
            if not rate.is_finite() or rate <= 0:
                raise RateError("Некорректное значение курса")
            return cbr_date, rate
    raise RateError(f"Валюта {currency} отсутствует в ответе ЦБ")


def get_rate(day, currency):
    """Получение курса валюты на заданный день."""
    content = fetch_xml(day)
    try:
        return parse_rate(content, currency)
    except (ET.ParseError, ValueError, TypeError, AttributeError,
            InvalidOperation, ArithmeticError, RateError) as error:
        log.error("%s: ошибка обработки курса %s", day, currency)
        raise RateError("Некорректный ответ ЦБ") from error
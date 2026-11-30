"""Сравнение производительности PostgreSQL и ClickHouse"""

import argparse
import json
import logging
import platform
import subprocess
import sys
import time

from datetime import timedelta
from pathlib import Path
from statistics import median

from prime.config import get_engine, get_clickhouse_client
from prime.revenue import (
    variant_settings,
    postgres_daily,
    clickhouse_daily,
    daily_frame,
    compare_daily
)

log = logging.getLogger(__name__)


def peak_mib():
    """Пиковая резидентная память процесса в МиБ."""
    if sys.platform == "win32":
        import psutil
        return psutil.Process().memory_info().peak_wset / 2**20
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (2**20 if sys.platform == "darwin" else 2**10)


def measure(query, repeats):
    """Разогрев и измерение времени выполнения запроса."""
    query()
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        rows = query()
        elapsed = (time.perf_counter() - started) * 1000
        times.append(elapsed)
    return {
        "times_ms": times,
        "median_ms": median(times),
        "peak_mib": peak_mib(),
        "rows": [
            [day.isoformat(), int(attempts), int(successful), int(revenue)]
            for day, attempts, successful, revenue in rows]}


def benchmark(backend, start, end, repeats):
    """Замеры для одной базы данных."""
    if backend == "postgres":
        engine = get_engine()
        try:
            with engine.connect() as connection:
                return measure(
                    lambda: postgres_daily(connection, start, end),
                    repeats)
        finally:
            engine.dispose()
    client = get_clickhouse_client()
    try:
        return measure(
            lambda: clickhouse_daily(client, start, end),
            repeats)
    finally:
        client.close()


def run_process(backend, variant, days, repeats):
    """Запуск замеров в отдельном процессе Python."""
    command = [
        sys.executable, "-m", "prime.benchmark",
        "--backend", backend,
        "--variant", str(variant),
        "--days", str(days),
        "--repeats", str(repeats)]
    result = subprocess.run(
        command,
        capture_output=False,
        stdout=subprocess.PIPE,
        text=True,
        check=True)

    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(
        description="Сравнение PostgreSQL и ClickHouse")
    parser.add_argument("--variant", type=int, required=True)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--backend", choices=["postgres", "clickhouse"])
    args = parser.parse_args()
    if args.days < 1:
        parser.error("Количество дней должно быть положительным")
    if args.repeats < 3:
        parser.error("Необходимо минимум три повтора")
    Path("logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler("logs/hw4.log", encoding="utf-8"),
            logging.StreamHandler()])

    logging.getLogger("urllib3").setLevel(logging.WARNING)

    start, _, currency = variant_settings(args.variant)
    end = start + timedelta(days=args.days)

    try:
        if args.backend:
            result = benchmark(args.backend, start, end, args.repeats)
            print(json.dumps(result))
            return 0
        pg = run_process(
            "postgres", args.variant, args.days, args.repeats)
        ch = run_process(
            "clickhouse", args.variant, args.days, args.repeats)
        pg_daily = daily_frame(pg["rows"], start, end)
        ch_daily = daily_frame(ch["rows"], start, end)
        try:
            compare_daily(pg_daily, ch_daily)
        except ValueError as error:
            log.error("%s", error)
            return 1
        print("\nСРАВНЕНИЕ БАЗ ДАННЫХ")
        print("Вариант:", args.variant)
        print("Начало периода:", start)
        print("Конец периода:", end - timedelta(days=1))
        print("Количество дней:", args.days)
        print("Количество платежей:", pg_daily["attempts"].sum())
        print("Количество повторов:", args.repeats)
        print("ОС:", platform.platform())
        print("Python:", platform.python_version())
        for name, result in [
            ("PostgreSQL", pg),
            ("ClickHouse", ch)]:
            print(f"\n{name}")
            print("Замеры, мс:", [
                round(value, 2) for value in result["times_ms"]])
            print("Медиана, мс:", round(result["median_ms"], 2))
            print("Пик памяти, МиБ:", round(result["peak_mib"], 2))
        return 0

    except Exception as error:
        log.error(
            "Ошибка сравнения (%s): %s",
            args.backend or "главный процесс",
            type(error).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
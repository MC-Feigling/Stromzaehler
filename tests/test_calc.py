from datetime import date, timedelta

import pytest

from app.calc import Reading, Tariff, daily_rates, year_stats


def test_linear_distribution_and_year_total():
    rs = [Reading(date(2024, 12, 31), 1000), Reading(date(2025, 12, 31), 4650)]
    s = year_stats(rs, [Tariff(date(2020, 1, 1), 30, 10, 100)], 2025, date(2026, 3, 1))
    assert s["total"] == 3650 and s["complete"] and not s["is_forecast"]
    assert s["months"][0]["actual"] == 310
    assert s["cost"] == pytest.approx(3650 * 0.30 + 120)
    assert s["payment"] == 1200


def test_meter_replacement():
    rs = [Reading(date(2026, 1, 1), 500), Reading(date(2026, 1, 11), 30, old_end=570, new_start=0)]
    assert sum(daily_rates(rs).values()) == pytest.approx(100)


def test_forecast_uses_previous_year_scaled():
    # Vorjahr: erstes Halbjahr 10/Tag, zweites 20/Tag; dieses Jahr 10 % mehr
    rs = [Reading(date(2024, 12, 31), 0), Reading(date(2025, 6, 30), 1810),
          Reading(date(2025, 12, 31), 5490), Reading(date(2026, 6, 30), 5490 + 1991)]
    s = year_stats(rs, [], 2026, date(2026, 7, 1))
    assert s["method"]["factor"] == 1.1
    assert s["total"] == pytest.approx(5490 * 1.1)
    assert s["months"][11]["forecast"] == pytest.approx(31 * 22)


def test_forecast_without_history_uses_average():
    rs = [Reading(date(2026, 3, 1), 0), Reading(date(2026, 3, 1) + timedelta(20), 200)]
    s = year_stats(rs, [], 2026, date(2026, 3, 21))
    assert s["total"] == 3650 and s["actual"] == 200


def test_new_year_without_readings_is_forecast_from_last_year():
    rs = [Reading(date(2025, 12, 31), 0), Reading(date(2026, 12, 31), 3650)]
    s = year_stats(rs, [], 2027, date(2027, 1, 1))
    assert s["actual"] is None and s["total"] == 3650


def test_leap_year_and_no_data():
    rs = [Reading(date(2022, 12, 31), 0), Reading(date(2023, 12, 31), 365)]
    assert year_stats(rs, [], 2024, date(2024, 1, 1))["total"] == 366
    assert year_stats([], [], 2026, date(2026, 5, 1))["total"] is None

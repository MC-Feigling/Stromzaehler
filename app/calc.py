"""Verbrauchsberechnung und Hochrechnung (reine Funktionen, ohne DB/HTTP).

Konvention: Eine Ablesung am Tag d beschreibt den Stand am Ende dieses Tages.
Der Verbrauch zwischen zwei Ablesungen wird gleichmäßig auf die Tage nach der
ersten bis einschließlich der zweiten verteilt. Der Verbrauch des Jahres J ist
damit Stand(31.12.J) - Stand(31.12.J-1).
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

ONE_DAY = timedelta(days=1)


@dataclass
class Reading:
    date: date
    value: float
    # Nur bei Zählerwechsel: Endstand des alten und Anfangsstand des neuen Zählers
    old_end: float | None = None
    new_start: float | None = None


@dataclass
class Tariff:
    valid_from: date
    price_ct: float  # Arbeitspreis in ct je Einheit
    base_eur: float = 0.0  # Grundpreis je Monat
    payment_eur: float = 0.0  # Abschlag je Monat


def consumption_between(prev: Reading, cur: Reading) -> float:
    if cur.old_end is not None:
        return (cur.old_end - prev.value) + (cur.value - (cur.new_start or 0.0))
    return cur.value - prev.value


def daily_rates(readings: list[Reading]) -> dict[date, float]:
    rs = sorted(readings, key=lambda r: r.date)
    rates: dict[date, float] = {}
    for prev, cur in zip(rs, rs[1:]):
        days = (cur.date - prev.date).days
        if days <= 0:
            continue
        rate = consumption_between(prev, cur) / days
        for i in range(1, days + 1):
            rates[prev.date + timedelta(i)] = rate
    return rates


def year_before(d: date) -> date:
    if d.month == 2 and d.day == 29:
        return date(d.year - 1, 2, 28)
    return d.replace(year=d.year - 1)


def days_of_year(year: int):
    d = date(year, 1, 1)
    while d.year == year:
        yield d
        d += ONE_DAY


def tariff_for(tariffs: list[Tariff], d: date) -> Tariff | None:
    """Letzter Tarif mit valid_from <= d; davor gilt der älteste."""
    if not tariffs:
        return None
    current = tariffs[0]
    for t in tariffs:
        if t.valid_from <= d:
            current = t
    return current


def forecast(rates: dict[date, float], year: int):
    """Schätzt die Tage des Jahres ohne Messwerte.

    Saisonal: Tagesverbrauch des Vorjahres, skaliert mit dem Verhältnis
    "bisher dieses Jahr / gleicher Zeitraum Vorjahr". Ohne Vorjahreswert für
    einen Tag: Durchschnitt der letzten (max.) 365 gemessenen Tage.
    """
    year_days = list(days_of_year(year))
    missing = [d for d in year_days if d not in rates]
    if not missing or not rates:
        return {}, None

    recent = [rates[d] for d in sorted(rates)[-365:]]
    average = sum(recent) / len(recent)

    overlap = [d for d in year_days if d in rates and year_before(d) in rates]
    factor = 1.0
    if len(overlap) >= 30:
        prev_sum = sum(rates[year_before(d)] for d in overlap)
        if prev_sum > 0:
            factor = sum(rates[d] for d in overlap) / prev_sum
            factor = min(max(factor, 0.5), 1.5)  # Ausreißer begrenzen

    result, seasonal = {}, 0
    for d in missing:
        ref = year_before(d)
        if ref in rates:
            result[d] = rates[ref] * factor
            seasonal += 1
        else:
            result[d] = average

    method = {
        "seasonal_days": seasonal,
        "average_days": len(missing) - seasonal,
        "factor": round(factor, 3),
        "average_per_day": round(average, 3),
    }
    return result, method


def year_stats(readings: list[Reading], tariffs: list[Tariff], year: int, today: date):
    rates = daily_rates(readings)
    tariffs = sorted(tariffs, key=lambda t: t.valid_from)
    predicted, method = ({}, None)
    if year >= today.year:
        predicted, method = forecast(rates, year)

    months = []
    for m in range(1, 13):
        n = calendar.monthrange(year, m)[1]
        actual = fcst = cost = payment = 0.0
        actual_days = fcst_days = 0
        for day in range(1, n + 1):
            d = date(year, m, day)
            if d in rates:
                value = rates[d]
                actual += value
                actual_days += 1
            elif d in predicted:
                value = predicted[d]
                fcst += value
                fcst_days += 1
            else:
                continue
            t = tariff_for(tariffs, d)
            if t:
                cost += value * t.price_ct / 100 + t.base_eur / n
                payment += t.payment_eur / n
        months.append({
            "month": m,
            "actual": round(actual, 2) if actual_days else None,
            "forecast": round(fcst, 2) if fcst_days else None,
            "days": actual_days + fcst_days,
            "days_in_month": n,
            "cost": round(cost, 2),
            "payment": round(payment, 2),
        })

    total_days = 366 if calendar.isleap(year) else 365
    covered = sum(x["days"] for x in months)
    actual_sum = sum(x["actual"] or 0 for x in months)
    total = actual_sum + sum(x["forecast"] or 0 for x in months)
    actual_days = sum(1 for d in days_of_year(year) if d in rates)
    cost = sum(x["cost"] for x in months)
    payment = sum(x["payment"] for x in months)
    return {
        "year": year,
        "months": months,
        "actual": round(actual_sum, 2) if actual_days else None,
        "actual_days": actual_days,
        "total": round(total, 2) if covered else None,
        "complete": covered == total_days,
        "is_forecast": bool(predicted),
        "method": method,
        "cost": round(cost, 2) if tariffs and covered else None,
        "payment": round(payment, 2) if tariffs and covered else None,
    }

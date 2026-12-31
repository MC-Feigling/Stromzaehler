"""Import von CSV und Excel (.xlsx), tolerant gegenüber Exporten aus Oracle APEX."""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import date, datetime

import openpyxl

MAX_ROWS = 20000

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "mär": 3, "mrz": 3, "apr": 4, "may": 5, "mai": 5,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "okt": 10, "nov": 11,
    "dec": 12, "dez": 12,
}
DATE_HEADERS = ("datum", "date", "ablesedatum", "abgelesen", "tag", "zeitpunkt")
VALUE_HEADERS = ("stand", "zählerstand", "zaehlerstand", "zählerstände", "wert", "value", "kwh")
NOTE_HEADERS = ("notiz", "bemerkung", "kommentar", "note", "comment")


def parse_date(text: str) -> date:
    s = text.strip()
    if m := re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?$", s):
        return date(int(m[1]), int(m[2]), int(m[3]))
    if m := re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?:[ ,].*)?$", s):
        y = int(m[3])
        return date(y + 2000 if y < 100 else y, int(m[2]), int(m[1]))
    if m := re.match(r"^(\d{1,2})[-\s./]([A-Za-zä]{3})[A-Za-zä]*\.?[-\s./](\d{4}|\d{2})(?:\s.*)?$", s):
        month = MONTHS.get(m[2].lower())
        if month:
            y = int(m[3])
            return date(y + 2000 if y < 100 else y, month, int(m[1]))
    if m := re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s.*)?$", s):
        return datetime.strptime(f"{m[1]}/{m[2]}/{m[3]}", "%m/%d/%Y").date()
    raise ValueError(f"Datum nicht erkannt: {text!r}")


def parse_number(text: str, german: bool) -> float:
    s = re.sub(r"(?i)kwh|\s|'", "", text)
    if "," in s and "." in s:
        thousands = "." if s.rfind(",") > s.rfind(".") else ","
        s = s.replace(thousands, "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif s.count(".") > 1 or (german and re.match(r"^\d{1,3}\.\d{3}$", s)):
        s = s.replace(".", "")
    value = float(s)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"Ungültiger Zählerstand: {text!r}")
    return value


def parse_csv(text: str):
    """Liefert (Zeilen, Fehler). Zeilen: (date, value, note, old_end, new_start)."""
    text = text.lstrip("\ufeff")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], ["Die Datei ist leer."]
    delimiter = max(";\t,", key=lines[0].count)
    table = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter))
    return parse_table(table, german=delimiter == ";")


def parse_xlsx(content: bytes):
    """Wie parse_csv, liest das erste Tabellenblatt einer Excel-Datei."""
    def text(cell) -> str:
        if cell is None:
            return ""
        if isinstance(cell, (datetime, date)):
            return cell.strftime("%Y-%m-%d")
        return str(cell)

    try:
        book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet = book.worksheets[0]
        table = []
        for row in sheet.iter_rows(values_only=True):
            if any(c not in (None, "") for c in row):
                table.append([text(c) for c in row])
            if len(table) > MAX_ROWS:
                return [], [f"Mehr als {MAX_ROWS} Zeilen."]
        book.close()
    except Exception:  # openpyxl wirft je nach Defekt sehr verschiedene Fehler
        return [], ["Die Excel-Datei konnte nicht gelesen werden."]
    if not table:
        return [], ["Die Datei ist leer."]
    return parse_table(table, german=False)


def parse_table(table: list[list[str]], german: bool):

    header = [c.strip().lower() for c in table[0]]

    def find(names):
        for i, h in enumerate(header):
            if h in names:
                return i
        for i, h in enumerate(header):
            if any(n in h for n in names):
                return i
        return None

    date_col, value_col, note_col = find(DATE_HEADERS), find(VALUE_HEADERS), find(NOTE_HEADERS)
    end_col, start_col = find(("endstand alt",)), find(("anfangsstand neu",))
    try:
        parse_date(table[0][0])
        has_header = False
    except (ValueError, IndexError):
        has_header = True
    if not has_header:
        date_col, value_col, note_col = 0, 1, 2
        end_col = start_col = None
    elif date_col is None or value_col is None:
        return [], [f"Spalten für Datum und Zählerstand nicht gefunden. Kopfzeile: {', '.join(table[0])}"]

    rows, errors, seen = [], [], set()
    for number, cells in enumerate(table[1:] if has_header else table, start=2 if has_header else 1):
        try:
            day = parse_date(cells[date_col])
            value = parse_number(cells[value_col], german=german)
            old_end = new_start = None
            if end_col is not None and end_col < len(cells) and cells[end_col].strip():
                old_end = parse_number(cells[end_col], german=german)
                raw = cells[start_col].strip() if start_col is not None and start_col < len(cells) else ""
                new_start = parse_number(raw or "0", german=german)
        except (ValueError, IndexError) as exc:
            errors.append(f"Zeile {number}: {exc}")
            continue
        if day in seen:
            errors.append(f"Zeile {number}: Datum {day:%d.%m.%Y} kommt doppelt vor")
            continue
        seen.add(day)
        note = cells[note_col].strip() if note_col is not None and note_col < len(cells) else ""
        rows.append((day, value, note[:500], old_end, new_start))
    rows.sort(key=lambda r: r[0])
    return rows, errors

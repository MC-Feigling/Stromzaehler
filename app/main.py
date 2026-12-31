"""HTTP-API und Auslieferung der Oberfläche."""
from __future__ import annotations

import base64
import binascii
import csv
import hmac
import io
import math
import os
import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

from flask import Flask, Response, abort, g, jsonify, request

from .calc import Reading, Tariff, year_stats
from .importer import parse_csv, parse_xlsx

SCHEMA = """
CREATE TABLE IF NOT EXISTS meters (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    number TEXT NOT NULL DEFAULT '',
    unit TEXT NOT NULL DEFAULT 'kWh',
    kind TEXT NOT NULL DEFAULT 'bezug' CHECK (kind IN ('bezug', 'einspeisung'))
);
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY,
    meter_id INTEGER NOT NULL REFERENCES meters(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    value REAL NOT NULL,
    old_end REAL,
    new_start REAL,
    note TEXT NOT NULL DEFAULT '',
    UNIQUE (meter_id, date)
);
CREATE TABLE IF NOT EXISTS tariffs (
    id INTEGER PRIMARY KEY,
    meter_id INTEGER NOT NULL REFERENCES meters(id) ON DELETE CASCADE,
    valid_from TEXT NOT NULL,
    price_ct REAL NOT NULL,
    base_eur REAL NOT NULL DEFAULT 0,
    payment_eur REAL NOT NULL DEFAULT 0,
    UNIQUE (meter_id, valid_from)
);
"""


def create_app(db_path: str | None = None, password: str | None = None) -> Flask:
    app = Flask(__name__, static_folder="static", static_url_path="")
    app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024
    db_path = db_path or os.environ.get("DB_PATH", "/data/stromzaehler.db")
    password = password if password is not None else os.environ.get("APP_PASSWORD", "")
    user = os.environ.get("APP_USER", "admin")
    tz = ZoneInfo(os.environ.get("TZ") or "Europe/Berlin")

    def today() -> date:
        return app.config.get("TODAY") or datetime.now(tz).date()

    def db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = sqlite3.connect(db_path, timeout=10)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.execute("PRAGMA journal_mode = WAL")
        con.executescript(SCHEMA)
        if not con.execute("SELECT 1 FROM meters").fetchone():
            con.execute("INSERT INTO meters (name) VALUES ('Strom')")
    con.close()

    @app.teardown_appcontext
    def close(_exc):
        if "db" in g:
            g.pop("db").close()

    @app.before_request
    def guard():
        if request.path == "/healthz":
            return None
        if password:
            auth = request.authorization
            if not (auth and auth.type == "basic"
                    and hmac.compare_digest((auth.username or "").encode(), user.encode())
                    and hmac.compare_digest((auth.password or "").encode(), password.encode())):
                return Response("Anmeldung erforderlich", 401,
                                {"WWW-Authenticate": 'Basic realm="Stromzaehler", charset="UTF-8"'})
        # CSRF-Schutz: fremde Seiten können diesen Header nicht ohne CORS setzen
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("X-Requested-With") != "app":
            return jsonify(error="Header X-Requested-With fehlt"), 403
        return None

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def json_error(err):
        return jsonify(error=err.description), err.code

    # ---------- Eingaben prüfen ----------
    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            abort(400, "JSON-Objekt erwartet")
        return data

    def number(data, key, required=True, default=None):
        raw = data.get(key)
        if raw in (None, ""):
            if required:
                abort(400, f"Feld '{key}' fehlt")
            return default
        try:
            value = float(raw)
        except (TypeError, ValueError):
            abort(400, f"Feld '{key}' ist keine Zahl")
        if not math.isfinite(value) or value < 0:
            abort(400, f"Feld '{key}' muss eine Zahl ≥ 0 sein")
        return value

    def iso_date(data, key) -> str:
        try:
            return date.fromisoformat(str(data.get(key, ""))).isoformat()
        except ValueError:
            abort(400, f"Feld '{key}' ist kein gültiges Datum")

    def meter_or_404(meter_id):
        row = db().execute("SELECT * FROM meters WHERE id = ?", (meter_id,)).fetchone()
        if not row:
            abort(404, "Zähler nicht gefunden")
        return row

    def reading_rows(meter_id):
        return db().execute("SELECT * FROM readings WHERE meter_id = ? ORDER BY date", (meter_id,)).fetchall()

    # ---------- Zähler ----------
    def meter_fields(data):
        name = str(data.get("name", "")).strip()[:80]
        if not name:
            abort(400, "Name fehlt")
        kind = data.get("kind", "bezug")
        if kind not in ("bezug", "einspeisung"):
            abort(400, "Unbekannte Art")
        return (name, str(data.get("number", "")).strip()[:80],
                str(data.get("unit", "kWh")).strip()[:10] or "kWh", kind)

    @app.get("/api/meters")
    def meters():
        rows = db().execute("SELECT * FROM meters ORDER BY id").fetchall()
        return jsonify(today=today().isoformat(), meters=[dict(r) for r in rows])

    @app.post("/api/meters")
    def add_meter():
        with db():
            cur = db().execute("INSERT INTO meters (name, number, unit, kind) VALUES (?,?,?,?)",
                               meter_fields(body()))
        return jsonify(id=cur.lastrowid), 201

    @app.put("/api/meters/<int:meter_id>")
    def edit_meter(meter_id):
        meter_or_404(meter_id)
        with db():
            db().execute("UPDATE meters SET name=?, number=?, unit=?, kind=? WHERE id=?",
                         (*meter_fields(body()), meter_id))
        return jsonify(ok=True)

    @app.delete("/api/meters/<int:meter_id>")
    def delete_meter(meter_id):
        meter_or_404(meter_id)
        with db():
            db().execute("DELETE FROM meters WHERE id=?", (meter_id,))
        return jsonify(ok=True)

    # ---------- Ablesungen ----------
    def reading_fields(data):
        replaced = data.get("old_end") not in (None, "")
        return {
            "date": iso_date(data, "date"),
            "value": number(data, "value"),
            "old_end": number(data, "old_end") if replaced else None,
            "new_start": number(data, "new_start", required=False, default=0.0) if replaced else None,
            "note": str(data.get("note", "")).strip()[:500],
        }

    def plausibility(meter_id, f, ignore_id=None) -> list[str]:
        others = [r for r in reading_rows(meter_id) if r["id"] != ignore_id]
        before = next((r for r in reversed(others) if r["date"] < f["date"]), None)
        after = next((r for r in others if r["date"] > f["date"]), None)
        warnings = []
        if f["date"] > today().isoformat():
            warnings.append("Das Datum liegt in der Zukunft.")
        if f["old_end"] is not None:
            if before and f["old_end"] < before["value"]:
                warnings.append("Endstand des alten Zählers ist kleiner als die vorherige Ablesung.")
            if f["value"] < f["new_start"]:
                warnings.append("Stand ist kleiner als der Anfangsstand des neuen Zählers.")
        elif before and f["value"] < before["value"]:
            warnings.append(f"Stand ist kleiner als die vorherige Ablesung ({before['value']:g}).")
        if after and after["old_end"] is None and f["value"] > after["value"]:
            warnings.append(f"Stand ist größer als die folgende Ablesung ({after['value']:g}).")
        return warnings

    def save_reading(meter_id, reading_id=None):
        data = body()
        f = reading_fields(data)
        warnings = plausibility(meter_id, f, reading_id)
        if warnings and not data.get("force"):
            return jsonify(error=" ".join(warnings), confirm=True), 409
        values = (f["date"], f["value"], f["old_end"], f["new_start"], f["note"])
        try:
            with db():
                if reading_id is None:
                    cur = db().execute(
                        "INSERT INTO readings (date, value, old_end, new_start, note, meter_id) VALUES (?,?,?,?,?,?)",
                        (*values, meter_id))
                    return jsonify(id=cur.lastrowid), 201
                db().execute("UPDATE readings SET date=?, value=?, old_end=?, new_start=?, note=? WHERE id=?",
                             (*values, reading_id))
                return jsonify(id=reading_id)
        except sqlite3.IntegrityError:
            return jsonify(error="Für dieses Datum gibt es schon eine Ablesung."), 409

    @app.get("/api/meters/<int:meter_id>/readings")
    def readings(meter_id):
        meter_or_404(meter_id)
        result, prev = [], None
        for row in reading_rows(meter_id):
            item = dict(row)
            cur = to_reading(row)
            if prev:
                days = (cur.date - prev.date).days
                used = (cur.value - prev.value if cur.old_end is None
                        else cur.old_end - prev.value + cur.value - cur.new_start)
                item.update(days=days, used=round(used, 2), per_day=round(used / days, 2))
            result.append(item)
            prev = cur
        return jsonify(result[::-1])

    @app.post("/api/meters/<int:meter_id>/readings")
    def add_reading(meter_id):
        meter_or_404(meter_id)
        return save_reading(meter_id)

    @app.put("/api/readings/<int:reading_id>")
    def edit_reading(reading_id):
        row = db().execute("SELECT meter_id FROM readings WHERE id=?", (reading_id,)).fetchone()
        if not row:
            abort(404, "Ablesung nicht gefunden")
        return save_reading(row["meter_id"], reading_id)

    @app.delete("/api/readings/<int:reading_id>")
    def delete_reading(reading_id):
        with db():
            if not db().execute("DELETE FROM readings WHERE id=?", (reading_id,)).rowcount:
                abort(404, "Ablesung nicht gefunden")
        return jsonify(ok=True)

    # ---------- Tarife ----------
    @app.get("/api/meters/<int:meter_id>/tariffs")
    def tariffs(meter_id):
        meter_or_404(meter_id)
        rows = db().execute("SELECT * FROM tariffs WHERE meter_id=? ORDER BY valid_from DESC", (meter_id,))
        return jsonify([dict(r) for r in rows])

    @app.post("/api/meters/<int:meter_id>/tariffs")
    def add_tariff(meter_id):
        """Legt einen Tarif an; gleiches Gültigkeitsdatum überschreibt."""
        meter_or_404(meter_id)
        data = body()
        values = (meter_id, iso_date(data, "valid_from"), number(data, "price_ct"),
                  number(data, "base_eur", False, 0.0), number(data, "payment_eur", False, 0.0))
        with db():
            db().execute(
                "INSERT INTO tariffs (meter_id, valid_from, price_ct, base_eur, payment_eur) VALUES (?,?,?,?,?) "
                "ON CONFLICT (meter_id, valid_from) DO UPDATE SET price_ct=excluded.price_ct, "
                "base_eur=excluded.base_eur, payment_eur=excluded.payment_eur", values)
        return jsonify(ok=True), 201

    @app.delete("/api/tariffs/<int:tariff_id>")
    def delete_tariff(tariff_id):
        with db():
            db().execute("DELETE FROM tariffs WHERE id=?", (tariff_id,))
        return jsonify(ok=True)

    # ---------- Auswertung ----------
    @app.get("/api/meters/<int:meter_id>/stats")
    def stats(meter_id):
        meter_or_404(meter_id)
        now = today()
        year = request.args.get("year", now.year, type=int)
        if not 1990 <= year <= now.year:
            abort(400, "Ungültiges Jahr")
        rs = [to_reading(r) for r in reading_rows(meter_id)]
        ts = [Tariff(date.fromisoformat(r["valid_from"]), r["price_ct"], r["base_eur"], r["payment_eur"])
              for r in db().execute("SELECT * FROM tariffs WHERE meter_id=?", (meter_id,))]
        first = rs[0].date.year if rs else now.year
        return jsonify(
            current=year_stats(rs, ts, year, now),
            previous=year_stats(rs, ts, year - 1, now),
            years=list(range(now.year, min(first, now.year) - 1, -1)),
            last_reading=rs[-1].date.isoformat() if rs else None,
        )

    # ---------- Import / Export ----------
    @app.post("/api/meters/<int:meter_id>/import")
    def import_csv(meter_id):
        meter_or_404(meter_id)
        data = body()
        if "xlsx" in data:
            try:
                content = base64.b64decode(str(data["xlsx"]), validate=True)
            except binascii.Error:
                abort(400, "Ungültige Datei")
            rows, errors = parse_xlsx(content)
        else:
            rows, errors = parse_csv(str(data.get("csv", "")))
        existing = {r["date"] for r in reading_rows(meter_id)}
        new = [r for r in rows if r[0].isoformat() not in existing]
        if not data.get("dry_run"):
            with db():
                db().executemany("INSERT INTO readings (meter_id, date, value, note, old_end, new_start) "
                                 "VALUES (?,?,?,?,?,?)",
                                 [(meter_id, d.isoformat(), v, n, e, s) for d, v, n, e, s in new])
        return jsonify(
            count=len(new), skipped=len(rows) - len(new), errors=errors[:20], error_count=len(errors),
            preview=[{"date": d.isoformat(), "value": v} for d, v, *_ in (new[:3] + new[3:][-3:])],
            decreasing=sum(1 for a, b in zip(rows, rows[1:]) if b[3] is None and b[1] < a[1]),
        )

    @app.get("/api/meters/<int:meter_id>/export.csv")
    def export_csv(meter_id):
        meter_or_404(meter_id)
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
        writer.writerow(["Datum", "Zählerstand", "Notiz", "Endstand alt", "Anfangsstand neu"])

        def num(v):
            return "" if v is None else f"{v:.3f}".rstrip("0").rstrip(".").replace(".", ",")

        for r in reading_rows(meter_id):
            note = r["note"]
            if note[:1] in ("=", "+", "-", "@"):  # keine Formeln in Excel ausführen
                note = "'" + note
            writer.writerow([date.fromisoformat(r["date"]).strftime("%d.%m.%Y"), num(r["value"]), note,
                             num(r["old_end"]), num(r["new_start"])])
        return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=zaehler-{meter_id}.csv"})

    @app.get("/healthz")
    def healthz():
        db().execute("SELECT 1")
        return "ok"

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    return app


def to_reading(row) -> Reading:
    return Reading(date.fromisoformat(row["date"]), row["value"], row["old_end"], row["new_start"])


if __name__ == "__main__":
    from waitress import serve

    serve(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))

import base64
import io
from datetime import date, datetime

import openpyxl
import pytest

from app.importer import parse_csv
from app.main import create_app

H = {"X-Requested-With": "app"}


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "t.db"), password="")
    app.config["TODAY"] = date(2026, 6, 1)
    return app.test_client()


def add(client, day, value, **extra):
    return client.post("/api/meters/1/readings", json={"date": day, "value": value, **extra}, headers=H)


def test_reading_flow_and_plausibility(client):
    assert add(client, "2025-12-31", 100).status_code == 201
    low = add(client, "2026-01-31", 50)
    assert low.status_code == 409 and low.json["confirm"]
    assert add(client, "2026-01-31", 410).status_code == 201
    assert add(client, "2026-01-31", 410, force=True).status_code == 409
    assert client.get("/api/meters/1/readings").json[0]["per_day"] == 10
    assert client.get("/api/meters/1/stats").json["current"]["total"] == 3650


def test_validation_and_csrf(client):
    assert client.post("/api/meters/1/readings", json={"date": "2026-01-01", "value": 1}).status_code == 403
    assert add(client, "kaputt", 1).status_code == 400
    assert add(client, "2026-01-01", "nan").status_code == 400
    assert client.get("/api/meters/99/stats").status_code == 404


def test_password(tmp_path):
    c = create_app(str(tmp_path / "p.db"), password="geheim").test_client()
    assert c.get("/").status_code == 401
    assert c.get("/", auth=("admin", "geheim")).status_code == 200
    assert c.get("/healthz").status_code == 200


def test_import_export_roundtrip(client):
    text = "Ablesedatum;Zählerstand;Bemerkung\n01.01.2026;12.345;Start\n15.01.2026;12.480,5;\nxx;1;\n"
    url = "/api/meters/1/import"
    preview = client.post(url, json={"csv": text, "dry_run": True}, headers=H).json
    assert (preview["count"], preview["error_count"]) == (2, 1)
    assert client.get("/api/meters/1/readings").json == []
    client.post(url, json={"csv": text}, headers=H)
    assert client.post(url, json={"csv": text}, headers=H).json["skipped"] == 2
    add(client, "2026-02-01", 20, old_end=12600, new_start=0)
    exported = client.get("/api/meters/1/export.csv").get_data(as_text=True)
    rows, errors = parse_csv(exported)
    assert not errors and [r[1] for r in rows] == [12345, 12480.5, 20] and rows[2][3] == 12600


@pytest.mark.parametrize("text", [
    '"DATUM","STAND"\n"2026-01-05T00:00:00Z","100.5"\n',
    "Datum;Wert\n05-JAN-26;100,5\n",
    "05.01.2026;100,5\n",
])
def test_import_formats(text):
    rows, errors = parse_csv(text)
    assert not errors and rows[0][:2] == (date(2026, 1, 5), 100.5)


def test_xlsx_import(client):
    book = openpyxl.Workbook()
    book.active.append(["ID", "DATUM", "ZAEHLERSTAND", "DIFFERENZ"])
    book.active.append([2, datetime(2026, 1, 15), 250, 150])
    book.active.append([1, datetime(2026, 1, 1), 100, 100])
    out = io.BytesIO()
    book.save(out)
    url = "/api/meters/1/import"
    payload = {"xlsx": base64.b64encode(out.getvalue()).decode()}
    assert client.post(url, json=payload, headers=H).json["count"] == 2
    assert client.get("/api/meters/1/readings").json[0]["used"] == 150
    broken = client.post(url, json={"xlsx": base64.b64encode(b"kaputt").decode()}, headers=H).json
    assert broken["count"] == 0 and broken["errors"]

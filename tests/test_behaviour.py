import io
import sqlite3
from datetime import date, timedelta

import openpyxl
import pytest
from conftest import basic_auth

import config
import db
import init_db
import send_notifications
from customers import parse_date


def future_date():
    return (config.today_in_uae() + timedelta(days=30)).isoformat()


def test_add_list_delete_customer(client):
    record = {"name": "O'Brien <b>", "visa_type": "work", "expiry_date": future_date()}
    assert client.post("/api/customers", json=record, headers=basic_auth()).status_code == 201
    assert client.post("/api/customers", json=record, headers=basic_auth()).status_code == 409
    [customer] = client.get("/api/customers", headers=basic_auth()).get_json()
    assert customer["customer_name"] == record["name"]
    url = f"/api/customers/{customer['id']}"
    assert client.delete(url, headers=basic_auth()).status_code == 200


def test_invalid_customers_rejected(client):
    for body in ([1], {"name": 1, "visa_type": "x", "expiry_date": future_date()}):
        assert client.post("/api/customers", json=body, headers=basic_auth()).status_code == 400
    past = {"customer_name": "A", "visa_type": "x", "expiry_date": "2000-01-01"}
    response = client.post("/api/commit-import", json={"data": [past]}, headers=basic_auth())
    assert response.get_json() == {"success": True, "imported": 0, "skipped": 1}


def test_import_leaves_blank_cells_empty(client):
    book = openpyxl.Workbook()
    book.active.append(["Customer Name", "Visa Type", "Visa expiry date", "CC", "phone"])
    book.active.append(["A", "work", future_date(), None, None])
    book.active.append(["B", "work", future_date(), 971, 501234567])
    book.active.append(["C", None, future_date(), 971, 501234567])
    upload = io.BytesIO()
    book.save(upload)
    upload.seek(0)
    result = client.post(
        "/api/import-excel",
        data={"excel-file": (upload, "c.xlsx")},
        headers=basic_auth(),
    ).get_json()
    first, second = result["data_to_preview"]
    assert (first["country_code"], first["phone_number"]) == (None, None)
    assert (second["country_code"], second["phone_number"]) == ("971", "501234567")
    assert "Missing Visa Type" in result["errors"][0]


def test_today_filter_uses_uae_date(client, db_path):
    # 22:00 UTC yesterday is already today in Dubai.
    yesterday = config.today_in_uae() - timedelta(days=1)
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO send_logs (sent_at) VALUES (?)", (f"{yesterday} 22:00:00",))
    url = "/api/informed-customers?filter=today"
    [log] = client.get(url, headers=basic_auth()).get_json()
    assert log["sent_at"].startswith(f"{config.today_in_uae()} 02:00:00")


def test_reminder_sent_once_and_only_with_a_phone_number(db_path, monkeypatch):
    today = config.today_in_uae().isoformat()
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO customers (customer_name, visa_type, visa_expiry_date, country_code,"
            " phone_number) VALUES (?, 'work', ?, '971', ?)",
            [("A", today, "501234567"), ("B", today, None)],
        )
    calls = []

    class Created:
        status_code = 201

    def fake_post(url, **kwargs):
        calls.append(kwargs)
        return Created()

    monkeypatch.setattr(config, "WAHA_API_KEY", "test-key")
    monkeypatch.setattr(send_notifications.requests, "post", fake_post)
    monkeypatch.setattr(send_notifications.time, "sleep", lambda seconds: None)
    send_notifications.main()
    send_notifications.main()

    assert len(calls) == 1
    assert calls[0]["headers"]["X-Api-Key"] == "test-key"
    assert calls[0]["json"]["chatId"] == "971501234567@c.us"


@pytest.mark.parametrize(
    "value, expected",
    [("2030-02-01", date(2030, 2, 1)), (47515, date(2030, 2, 1)), ("soon", None), (-1, None)],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


def test_init_db_is_repeatable(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "new.db"))
    init_db.init_database()
    init_db.init_database()
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0

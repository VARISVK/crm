#!/usr/bin/env python3
"""Web app: manage customers, import them from Excel and view sent reminders."""

import io
import logging
import os
import sqlite3
import subprocess
import sys
from datetime import datetime

import pytz
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

import config
import db
from auth import require_login
from customers import MissingColumnsError, parse_workbook, validate_customer

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_LOG_ROWS = 500
NOTIFY_TIMEOUT_SECONDS = 300  # keep below gunicorn's --timeout

INSERT_CUSTOMER = """
    INSERT INTO customers
        (customer_name, visa_type, visa_expiry_date, country_code, phone_number)
    VALUES (?, ?, ?, ?, ?)
"""

app = Flask(__name__)
app.before_request(require_login)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

# Behind a reverse proxy, set this so the login throttle sees real client addresses.
TRUSTED_PROXY_COUNT = int(os.getenv("TRUSTED_PROXY_COUNT", "0"))
if TRUSTED_PROXY_COUNT:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUSTED_PROXY_COUNT, x_host=TRUSTED_PROXY_COUNT)


def failure(message, status):
    return jsonify({"success": False, "error": message}), status


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    if isinstance(error, HTTPException):
        return error
    app.logger.exception("Unhandled error on %s %s", request.method, request.path)
    return failure("Internal server error", 500)


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/trigger-notifications")
def trigger_notifications():
    """Sends today's reminders. For manual use or an external scheduler."""
    try:
        # Output goes to the server log, not the caller.
        result = subprocess.run(
            [sys.executable, os.path.join(config.BASE_DIR, "send_notifications.py")],
            timeout=NOTIFY_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return failure("Notification script timed out (over 5 minutes)", 500)
    success = result.returncode == 0
    return jsonify({"success": success, "returncode": result.returncode}), 200 if success else 500


@app.get("/api/customers")
def get_customers():
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT id, customer_name, visa_type,
                      date(visa_expiry_date) AS visa_expiry_date, country_code, phone_number
               FROM customers ORDER BY id DESC"""
        ).fetchall()
    return jsonify([dict(row) for row in rows])


@app.post("/api/customers")
def add_customer():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return failure("Expected a JSON object", 400)
    error = validate_customer(data.get("name"), data.get("visa_type"), data.get("expiry_date"))
    if error:
        return failure(error, 400)
    values = (
        data["name"],
        data["visa_type"],
        data["expiry_date"],
        data.get("country_code") or None,
        data.get("phone") or None,
    )
    try:
        with db.connect() as conn:
            conn.execute(INSERT_CUSTOMER, values)
    except sqlite3.IntegrityError as exc:
        app.logger.warning("Add customer conflict: %s", exc)
        if "unique constraint" in str(exc).lower():
            return failure("Customer with this name and expiry date already exists.", 409)
        return failure("Database integrity error", 400)
    return jsonify({"success": True}), 201


@app.delete("/api/customers/<int:customer_id>")
def delete_customer(customer_id):
    with db.connect() as conn:
        deleted = conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,)).rowcount
    if not deleted:
        return failure("Customer not found", 404)
    return jsonify({"success": True})


def format_sent_at(value):
    """Converts a stored UTC timestamp to UAE time for display."""
    try:
        sent_at = datetime.fromisoformat(value)
    except ValueError:
        return value
    if sent_at.tzinfo is None:
        sent_at = pytz.utc.localize(sent_at)
    return sent_at.astimezone(config.UAE_TZ).strftime("%Y-%m-%d %H:%M:%S %Z")


@app.get("/api/informed-customers")
def get_informed_customers():
    query = "SELECT id, customer_name, phone, message, status, sent_at FROM send_logs"
    params = []
    if request.args.get("filter") == "today":
        # sent_at is stored in UTC; Dubai is UTC+4 all year.
        query += " WHERE DATE(sent_at, '+4 hours') = ?"
        params.append(config.today_in_uae().isoformat())
    query += f" ORDER BY sent_at DESC LIMIT {MAX_LOG_ROWS}"
    with db.connect() as conn:
        logs = [dict(row) for row in conn.execute(query, params)]
    for log in logs:
        if log["sent_at"]:
            log["sent_at"] = format_sent_at(log["sent_at"])
    return jsonify(logs)


@app.post("/api/import-excel")
def preview_import():
    """Parses an uploaded workbook and returns what would be imported."""
    upload = request.files.get("excel-file")
    if upload is None:
        return jsonify({"errors": ["No file part"]}), 400
    if not upload.filename:
        return jsonify({"errors": ["No selected file"]}), 400
    try:
        records, errors = parse_workbook(io.BytesIO(upload.read()))
    except MissingColumnsError as exc:
        return jsonify({"errors": [str(exc)]}), 400
    except Exception:
        app.logger.exception("Excel file processing error")
        return jsonify({"errors": ["Error processing Excel file"]}), 500
    app.logger.info("Excel preview: %d valid records, %d errors", len(records), len(errors))
    return jsonify({"data_to_preview": records, "errors": errors})


@app.post("/api/commit-import")
def commit_import():
    """Saves previewed records, skipping duplicates and invalid rows."""
    body = request.get_json(silent=True)
    records = body.get("data") if isinstance(body, dict) else None
    if not records or not isinstance(records, list):
        return jsonify({"error": "No data to import"}), 400

    imported = skipped = 0
    with db.connect() as conn:
        for index, record in enumerate(records):
            try:
                name, visa_type = record["customer_name"], record["visa_type"]
                expiry = record["expiry_date"]
                error = validate_customer(name, visa_type, expiry)
                if error:
                    raise ValueError(error)
                cursor = conn.execute(
                    INSERT_CUSTOMER + " ON CONFLICT (customer_name, visa_expiry_date) DO NOTHING",
                    (
                        name,
                        visa_type,
                        expiry,
                        record.get("country_code"),
                        record.get("phone_number"),
                    ),
                )
            except (KeyError, TypeError, ValueError, sqlite3.Error) as exc:
                app.logger.error("Import error on record #%d: %s", index, exc)
                skipped += 1
                continue
            if cursor.rowcount:
                imported += 1
            else:
                skipped += 1
    app.logger.info("Import committed. Imported: %d, skipped: %d", imported, skipped)
    return jsonify({"success": True, "imported": imported, "skipped": skipped})


if __name__ == "__main__":
    # Development server only. Production runs under gunicorn.
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s",
    )
    # The interactive debugger runs arbitrary code, so never expose it beyond this machine.
    host = "127.0.0.1" if debug else "0.0.0.0"
    app.run(debug=debug, host=host, port=int(os.getenv("PORT", "8080")))

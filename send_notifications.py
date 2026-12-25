#!/usr/bin/env python3
"""Send a WhatsApp reminder to every customer whose visa expires today (UAE time)."""

import fcntl
import logging
import random
import sys
import time

import requests

import config
import db

MESSAGE_TEMPLATE = (
    "Dear {customer_name}, your {visa_type} visa would be expired on {visa_expiry_date}, "
    "kindly renew it. Today's date: {today_date}"
)
# Pause between messages so WhatsApp does not treat the account as a bulk sender.
DELAY_RANGE_SECONDS = (6, 8)

logger = logging.getLogger(__name__)


def send_whatsapp_message(phone_number, message):
    """Sends one message through WAHA. Returns (success, status text for the send log)."""
    chat_id = phone_number.replace("+", "").replace(" ", "").replace("-", "") + "@c.us"
    headers = {}
    if config.WAHA_API_KEY:
        # WAHA reads X-Api-Key; Authorization is kept for proxies that expect a bearer token.
        headers = {
            "X-Api-Key": config.WAHA_API_KEY,
            "Authorization": f"Bearer {config.WAHA_API_KEY}",
        }
    try:
        response = requests.post(
            f"{config.WAHA_URL}/api/sendText",
            json={"chatId": chat_id, "text": message, "session": config.WAHA_SESSION},
            headers=headers,
            timeout=30,
        )
    except requests.RequestException as exc:
        logger.error("Failed to send: %s", exc)
        return False, f"error: Exception sending message: {exc}"
    if 200 <= response.status_code < 300:  # WAHA answers 201 Created
        return True, "sent"
    error = f"WAHA API error: {response.status_code} - {response.text}"
    logger.error("Failed to send: %s", error)
    return False, f"failed: {error}"


def log_send_attempt(conn, customer_name, phone, message, status):
    conn.execute(
        """INSERT INTO send_logs (customer_name, phone, message, status, sent_at)
           VALUES (?, ?, ?, ?, datetime('now'))""",
        (customer_name, phone, message, status),
    )
    # Commit at once: the record must survive if the run is killed part-way.
    conn.commit()


def already_sent(conn, phone, message):
    """True if this exact reminder went out before. The message includes today's date."""
    row = conn.execute(
        "SELECT 1 FROM send_logs WHERE phone = ? AND message = ? AND status = 'sent'",
        (phone, message),
    ).fetchone()
    return row is not None


def send_due_notifications(conn):
    today = config.today_in_uae().isoformat()
    customers = conn.execute(
        """SELECT id, customer_name, visa_type, visa_expiry_date, country_code, phone_number
           FROM customers WHERE date(visa_expiry_date) = ?""",
        (today,),
    ).fetchall()
    logger.info("%d customers have visas expiring on %s", len(customers), today)

    counts = {"sent": 0, "failed": 0, "skipped": 0}
    has_attempted_send = False
    for customer in customers:
        name = customer["customer_name"]
        number = str(customer["phone_number"] or "").strip()
        if not number:  # a country code alone is not a phone number
            logger.warning("Skipping customer %s: no phone number", customer["id"])
            log_send_attempt(conn, name, "", "No phone number available", "skipped")
            counts["skipped"] += 1
            continue

        phone = str(customer["country_code"] or "").strip() + number
        message = MESSAGE_TEMPLATE.format(
            customer_name=name,
            visa_type=customer["visa_type"],
            visa_expiry_date=customer["visa_expiry_date"],
            today_date=today,
        )
        if already_sent(conn, phone, message):
            logger.info("Customer %s already notified today", customer["id"])
            counts["skipped"] += 1
            continue

        if has_attempted_send:
            time.sleep(random.uniform(*DELAY_RANGE_SECONDS))
        has_attempted_send = True

        logger.info("Notifying customer %s", customer["id"])
        success, status = send_whatsapp_message(phone, message)
        log_send_attempt(conn, name, phone, message, status)
        counts["sent" if success else "failed"] += 1

    logger.info("Done. Sent: %(sent)d, failed: %(failed)d, skipped: %(skipped)d", counts)


def main():
    """Runs the notifications unless another run is already in progress."""
    with open(f"{config.DB_PATH}.lock", "w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logger.warning("Another notification run is in progress. Exiting.")
            return
        with db.connect() as conn:
            send_due_notifications(conn)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s", stream=sys.stdout
    )
    try:
        main()
    except Exception:
        logger.exception("Notification run failed")
        sys.exit(1)

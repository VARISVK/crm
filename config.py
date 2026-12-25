"""Settings shared by the web app, the notification script and database setup."""

import os
from datetime import date, datetime

import pytz

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "crm.db"))

WAHA_URL = os.getenv("WAHA_URL", "http://localhost:3000")
WAHA_API_KEY = os.getenv("WAHA_API_KEY", "")
WAHA_SESSION = os.getenv("WAHA_SESSION", "default")

# Visa dates are judged by the calendar in the UAE.
UAE_TZ = pytz.timezone("Asia/Dubai")


def today_in_uae() -> date:
    return datetime.now(UAE_TZ).date()

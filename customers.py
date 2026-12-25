"""Customer validation and spreadsheet import."""

import logging
from datetime import date, datetime

import pandas as pd

from config import today_in_uae

logger = logging.getLogger(__name__)

IMPORT_COLUMNS = ["Customer Name", "Visa Type", "Visa expiry date", "CC", "phone"]
DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%m-%d-%Y"]
EXCEL_EPOCH = "1899-12-30"


class MissingColumnsError(ValueError):
    """The uploaded sheet lacks required columns."""


def validate_customer(name, visa_type, expiry_date):
    """Returns why a new customer record is invalid, or None if it is fine."""
    if not all(isinstance(v, str) and v.strip() for v in (name, visa_type, expiry_date)):
        return "Missing required fields (Name, Visa Type, Expiry Date)"
    try:
        expiry = datetime.strptime(expiry_date, "%Y-%m-%d").date()
    except ValueError:
        return "Invalid date format. Use YYYY-MM-DD."
    if expiry <= today_in_uae():
        return "Expiry date must be in the future."
    return None


def cell_text(value):
    """A spreadsheet cell as text: '' when blank, and 971.0 as '971'."""
    if value is None or pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def parse_date(value) -> date | None:
    """Reads a date from a date cell, a date string or an Excel serial number."""
    if isinstance(value, datetime):  # includes pandas Timestamp
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip().split(" ")[0]
        for date_format in DATE_FORMATS:
            try:
                return datetime.strptime(text, date_format).date()
            except ValueError:
                continue
    if isinstance(value, (int, float)) and value >= 1:
        try:
            parsed = pd.to_datetime(value, origin=EXCEL_EPOCH, unit="D")
        except (ValueError, OverflowError):
            return None
        if 1950 <= parsed.year <= 2100:
            return parsed.date()
    return None


def _parse_row(row, row_num):
    """Returns (record, error). Both are None for rows without a customer name."""
    name = cell_text(row.get("Customer Name"))
    if not name:
        return None, None
    label = f"Row {row_num} ('{name}')"
    visa_type = cell_text(row.get("Visa Type"))
    if not visa_type:
        return None, f"{label}: Missing Visa Type"
    raw_expiry = row.get("Visa expiry date")
    if pd.isna(raw_expiry):
        return None, f"{label}: Missing Visa expiry date"
    expiry = parse_date(raw_expiry)
    if expiry is None:
        return None, f"Row {row_num}: Bad date format '{raw_expiry}'"
    if expiry <= today_in_uae():
        return None, f"{label}: Expiry date '{expiry}' is not in the future"
    record = {
        "customer_name": name,
        "visa_type": visa_type,
        "expiry_date": expiry.isoformat(),
        "country_code": cell_text(row.get("CC")) or None,
        "phone_number": "".join(filter(str.isdigit, cell_text(row.get("phone")))) or None,
    }
    return record, None


def parse_workbook(file):
    """Reads an uploaded workbook into (records, row errors) without saving anything."""
    sheet = pd.read_excel(file)
    sheet.columns = [str(column).strip() for column in sheet.columns]
    canonical = {column.lower(): column for column in IMPORT_COLUMNS}
    sheet.rename(columns=lambda column: canonical.get(column.lower(), column), inplace=True)
    missing = [column for column in IMPORT_COLUMNS if column not in sheet.columns]
    if missing:
        raise MissingColumnsError(f"Missing columns: {', '.join(missing)}")

    records, errors = [], []
    for index, row in sheet.iterrows():
        row_num = index + 2  # 1-based, after the header row
        try:
            record, error = _parse_row(row, row_num)
        except Exception:
            logger.exception("Error processing Excel row %s", row_num)
            record, error = None, f"Row {row_num}: Unexpected error processing row"
        if record:
            records.append(record)
        if error:
            errors.append(error)
    return records, errors

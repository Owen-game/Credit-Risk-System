"""
loan_term.py
------------
A loan term is a number plus a unit: "10 weeks" or "12 months".

Stored on every applicant as
    loan_term_value  -> the number the user typed (10, 12 ...)
    loan_term_unit   -> "weeks" or "months"
    loan_term_months -> the same term expressed in months (weeks * 12 / 52).
                        The Random Forest, the training CSV and old records
                        keep using this column, so nothing has to be retrained.

Old records (saved before weeks existed) have no value/unit: they are read as
"<loan_term_months> months".
"""

WEEKS = "weeks"
MONTHS = "months"
UNITS = (WEEKS, MONTHS)

# what the dropdown shows (and what it returns) -> the stored unit
UNIT_LABELS = {WEEKS: "Weeks", MONTHS: "Months"}
UNIT_OPTIONS = [UNIT_LABELS[u] for u in UNITS]
_LABEL_TO_UNIT = {label: unit for unit, label in UNIT_LABELS.items()}

# longest term the form accepts: 40 years either way
MAX_VALUE = {WEEKS: 2080, MONTHS: 480}
MAX_DIGITS = 4


def unit_from_label(label):
    """'Weeks' -> 'weeks', 'Months' -> 'months', anything else -> None."""
    return _LABEL_TO_UNIT.get(label)


def label_of(unit):
    return UNIT_LABELS.get(unit)


def to_months(value, unit):
    """The term expressed in months (weeks are 12/52 of a month). None if unknown."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if value != value or value <= 0:
        return None
    if unit == WEEKS:
        return round(value * 12.0 / 52.0, 2)
    if unit == MONTHS:
        return round(value, 2)
    return None


def term_of(record):
    """(number, unit) of a stored record. Old records fall back to months."""
    record = record or {}
    value, unit = record.get("loan_term_value"), record.get("loan_term_unit")
    if unit in UNITS and value not in (None, ""):
        try:
            return int(float(value)), unit
        except (TypeError, ValueError):
            pass
    legacy = record.get("loan_term_months")
    try:
        legacy = float(legacy)
    except (TypeError, ValueError):
        return None, MONTHS
    if legacy != legacy:
        return None, MONTHS
    return int(round(legacy)), MONTHS


def format_term(value, unit):
    """(10, 'weeks') -> '10 weeks'; (1, 'months') -> '1 month'; unknown -> ''."""
    if value in (None, "") or unit not in UNITS:
        return ""
    try:
        n = int(float(value))
    except (TypeError, ValueError):
        return ""
    noun = unit[:-1] if n == 1 else unit
    return f"{n} {noun}"


def format_record_term(record):
    """'10 weeks' / '12 months' for a stored record ('' when there is none)."""
    value, unit = term_of(record)
    return format_term(value, unit)


def term_fields(value, unit):
    """The three stored columns for one term (all None when incomplete)."""
    months = to_months(value, unit)
    if months is None:
        return {"loan_term_value": None, "loan_term_unit": None, "loan_term_months": None}
    return {
        "loan_term_value": int(value),
        "loan_term_unit": unit,
        "loan_term_months": months,
    }


def range_problem(value, unit):
    """A short message when the number is outside what the form allows, else None."""
    if value is None or unit not in UNITS:
        return None
    if value < 1:
        return f"Number of {unit} must be at least 1"
    if value > MAX_VALUE[unit]:
        return f"Number of {unit} can not be more than {MAX_VALUE[unit]}"
    return None

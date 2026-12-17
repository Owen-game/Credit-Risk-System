"""
loan_store.py
-------------
Persistence for the loan-scoring feature set.

    MySQL (login_app_db) — import database.sql into phpMyAdmin:
        users       -> login accounts (see auth.py)
        applicants  -> new applicants queued/scored; also shown in
                       "All applicants" (address, contact info, employment /
                       business income, co-borrower link, uploaded-file paths)

    JSON under ./data/ (training + model only):
        data/training_data.json   -> labeled rows for Random Forest
        data/model_meta.json      -> last trained model metadata
        data/model.joblib         -> fitted scikit-learn model

    Files under ./data/uploads/ (government ID + proof of income images /
    PDFs). The applicants table only stores their relative paths.
"""

import json
import os
import random
import shutil
import uuid
from datetime import datetime

from mysql.connector import Error

import repayment_store
from db import get_connection

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TRAINING_FILE = os.path.join(DATA_DIR, "training_data.json")
MODEL_META_FILE = os.path.join(DATA_DIR, "model_meta.json")
MODEL_FILE = os.path.join(DATA_DIR, "model.joblib")

UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
UPLOAD_KINDS = ("government_id", "proof_of_income")
ALLOWED_UPLOAD_EXT = {"png", "jpg", "jpeg", "webp", "pdf"}

APPLICANT_COLUMNS = [
    "full_name",
    "age",
    "gender",
    "civil_status",
    "address",
    "contact_number",
    "email",
    "monthly_income",
    "employment",
    "is_employed",
    "employment_income",
    "is_business_owner",
    "business_income",
    "monthly_expenses",
    "existing_loans",
    "savings_assets",
    "loan_amount_requested",
    "credit_card_balance",
    "loan_term_value",
    "loan_term_unit",
    "loan_term_months",
    "interest_rate",
    "loan_purpose",
    "collateral",
    "government_id_path",
    "proof_of_income_path",
    "credit_verified",
    "borrower_role",
    "co_borrower_id",
    "source_applicant_id",
    "has_previous_loan",
    "prev_loan_status",
    "prev_late_payments",
    "prev_lender",
    "prev_loan_amount",
    "prev_missed_payments",
    "prev_outstanding_balance",
    "prediction",
    "prediction_probability",
    "user_id",
]

# Columns added after the first release. database.sql creates them for new
# installs; _ensure_applicant_columns() adds them to an existing database the
# first time the app talks to it, so nobody has to re-import anything.
NEW_APPLICANT_COLUMNS = {
    "address": "VARCHAR(255) NOT NULL DEFAULT ''",
    "contact_number": "VARCHAR(50) NOT NULL DEFAULT ''",
    "email": "VARCHAR(150) NOT NULL DEFAULT ''",
    "is_employed": "TINYINT(1) NOT NULL DEFAULT 0",
    "employment_income": "DOUBLE NOT NULL DEFAULT 0",
    "is_business_owner": "TINYINT(1) NOT NULL DEFAULT 0",
    "business_income": "DOUBLE NOT NULL DEFAULT 0",
    # loan term = number + unit ("10 weeks" / "12 months"); loan_term_months
    # keeps the same term in months for the model (see loan_term.py)
    "loan_term_value": "INT NOT NULL DEFAULT 12",
    "loan_term_unit": "VARCHAR(10) NOT NULL DEFAULT 'months'",
    "government_id_path": "VARCHAR(255) NULL",
    "proof_of_income_path": "VARCHAR(255) NULL",
    "credit_verified": "TINYINT(1) NOT NULL DEFAULT 0",
    "borrower_role": "VARCHAR(20) NOT NULL DEFAULT 'Primary'",
    "co_borrower_id": "BIGINT NULL",
    # set when the applicant applied again after fully paying an earlier loan:
    # the id of the record their personal details / government ID came from
    "source_applicant_id": "BIGINT NULL",
    "has_previous_loan": "TINYINT(1) NOT NULL DEFAULT 0",
    "prev_loan_status": "VARCHAR(30) NULL",
    "prev_late_payments": "INT NOT NULL DEFAULT 0",
    "prev_lender": "VARCHAR(150) NOT NULL DEFAULT ''",
    "prev_loan_amount": "DOUBLE NOT NULL DEFAULT 0",
    "prev_missed_payments": "INT NOT NULL DEFAULT 0",
    "prev_outstanding_balance": "DOUBLE NOT NULL DEFAULT 0",
}

# Used when a record has no value for a NOT NULL column.
COLUMN_DEFAULTS = {
    "address": "",
    "contact_number": "",
    "email": "",
    "is_employed": 0,
    "employment_income": 0.0,
    "is_business_owner": 0,
    "business_income": 0.0,
    "loan_term_unit": "months",
    "credit_verified": 0,
    "borrower_role": "Primary",
    "has_previous_loan": 0,
    "prev_late_payments": 0,
    "prev_lender": "",
    "prev_loan_amount": 0.0,
    "prev_missed_payments": 0,
    "prev_outstanding_balance": 0.0,
}


def _ensure_data_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _load_list(path):
    _ensure_data_dir()
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            return json.loads(content) if content else []
    except (json.JSONDecodeError, OSError):
        return []


def _save_list(path, records):
    _ensure_data_dir()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, default=str)


def _new_applicant_id(cur) -> int:
    """Random, unused 10-digit applicant id (e.g. 1765243904)."""
    while True:
        new_id = random.randint(1_000_000_000, 9_999_999_999)
        cur.execute("SELECT 1 FROM applicants WHERE id = %s", (new_id,))
        if cur.fetchone() is None:
            return new_id


def _next_id(records):
    if not records:
        return 1
    return max(r.get("id", 0) for r in records) + 1


def _row_to_dict(row):
    """Normalize a MySQL applicant row for the rest of the app."""
    record = dict(row)
    submitted = record.get("submitted_at")
    if hasattr(submitted, "isoformat"):
        record["submitted_at"] = submitted.isoformat(timespec="seconds")
    return record


# ---------------------------------------------------------------- #
# Uploaded documents (government ID, proof of income) -> data/uploads/
# ---------------------------------------------------------------- #
def save_upload(uploaded_file, kind: str) -> str:
    """Write a Streamlit UploadedFile to data/uploads/<kind>/ and return its
    relative path (what gets stored in the applicants table)."""
    if kind not in UPLOAD_KINDS:
        raise ValueError(f"Unknown upload kind: {kind}")
    ext = os.path.splitext(uploaded_file.name)[1].lower().lstrip(".")
    if ext not in ALLOWED_UPLOAD_EXT:
        raise ValueError(f"Unsupported file type: .{ext}")
    folder = os.path.join(UPLOAD_DIR, kind)
    os.makedirs(folder, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.{ext}"
    with open(os.path.join(folder, filename), "wb") as f:
        f.write(uploaded_file.getvalue())
    return f"{kind}/{filename}"


def upload_abs_path(rel_path):
    """Absolute path of a stored upload, or None if missing / outside data/uploads."""
    if not rel_path:
        return None
    root = os.path.abspath(UPLOAD_DIR)
    full = os.path.abspath(os.path.join(root, rel_path))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        return None
    return full


def read_upload(rel_path):
    full = upload_abs_path(rel_path)
    if full is None:
        return None
    try:
        with open(full, "rb") as f:
            return f.read()
    except OSError:
        return None


def copy_upload(rel_path, kind: str):
    """Copy a stored upload to a new file of its own and return the new relative
    path (None if the original is missing). A returning applicant's new record
    gets its own copy of the government ID, so deleting the old record (which
    deletes its files) can never remove the ID the new one relies on."""
    if kind not in UPLOAD_KINDS:
        raise ValueError(f"Unknown upload kind: {kind}")
    full = upload_abs_path(rel_path)
    if full is None:
        return None
    ext = os.path.splitext(full)[1].lower().lstrip(".")
    folder = os.path.join(UPLOAD_DIR, kind)
    os.makedirs(folder, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.{ext}"
    shutil.copyfile(full, os.path.join(folder, filename))
    return f"{kind}/{filename}"


def delete_upload(rel_path):
    full = upload_abs_path(rel_path)
    if full is not None:
        try:
            os.remove(full)
        except OSError:
            pass


# ---------------------------------------------------------------- #
# Applicants (MySQL table: applicants)
# ---------------------------------------------------------------- #
_columns_ready = False


def _migrate_to_ten_digit_ids(conn):
    """One-time upgrade: make id / co_borrower_id BIGINT (no AUTO_INCREMENT)
    and renumber old small ids (1, 2, 3 ...) to random 10-digit ones."""
    cur = conn.cursor()
    cur.execute(
        "SELECT DATA_TYPE FROM information_schema.COLUMNS WHERE "
        "TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'applicants' "
        "AND COLUMN_NAME = 'id'"
    )
    row = cur.fetchone()
    if row and str(row[0]).lower() != "bigint":
        cur.execute("ALTER TABLE applicants MODIFY id BIGINT NOT NULL")
    cur.execute(
        "SELECT DATA_TYPE FROM information_schema.COLUMNS WHERE "
        "TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'applicants' "
        "AND COLUMN_NAME = 'co_borrower_id'"
    )
    row = cur.fetchone()
    if row and str(row[0]).lower() != "bigint":
        cur.execute("ALTER TABLE applicants MODIFY co_borrower_id BIGINT NULL")
    cur.execute("SELECT id FROM applicants WHERE id < 1000000000")
    old_ids = [r[0] for r in cur.fetchall()]
    mapping = {old: _new_applicant_id(cur) for old in old_ids}
    for old, new in mapping.items():
        cur.execute("UPDATE applicants SET id = %s WHERE id = %s", (new, old))
    for old, new in mapping.items():
        cur.execute(
            "UPDATE applicants SET co_borrower_id = %s WHERE co_borrower_id = %s "
            "AND co_borrower_id < 1000000000",
            (new, old),
        )
    conn.commit()


def _ensure_applicant_columns(conn):
    """Add any missing newer columns to an existing `applicants` table, and
    fill is_employed / is_business_owner for rows saved before they existed."""
    global _columns_ready
    if _columns_ready:
        return
    cur = conn.cursor()
    cur.execute(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'applicants'"
    )
    have = {row[0] for row in cur.fetchall()}
    if not have:  # table doesn't exist: database.sql hasn't been imported
        return
    _migrate_to_ten_digit_ids(conn)
    added = [c for c in NEW_APPLICANT_COLUMNS if c not in have]
    for column in added:
        cur.execute(
            f"ALTER TABLE applicants ADD COLUMN {column} "
            f"{NEW_APPLICANT_COLUMNS[column]}"
        )
    # weeks support: loan_term_months must be able to hold a fractional month
    cur.execute(
        "SELECT DATA_TYPE FROM information_schema.COLUMNS WHERE "
        "TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'applicants' "
        "AND COLUMN_NAME = 'loan_term_months'"
    )
    row = cur.fetchone()
    if row and str(row[0]).lower() != "double":
        cur.execute(
            "ALTER TABLE applicants MODIFY loan_term_months DOUBLE NOT NULL DEFAULT 12"
        )
    if "loan_term_value" in added:
        # records saved before weeks existed are "<n> months"
        cur.execute(
            "UPDATE applicants SET loan_term_value = GREATEST(1, ROUND(loan_term_months)), "
            "loan_term_unit = 'months'"
        )
    if "is_employed" in added:
        untouched = (
            "is_employed = 0 AND employment_income = 0 "
            "AND is_business_owner = 0 AND business_income = 0"
        )
        cur.execute(
            "UPDATE applicants SET is_employed = 1, "
            f"employment_income = monthly_income WHERE {untouched} "
            "AND employment LIKE 'Employed%'"
        )
        cur.execute(
            "UPDATE applicants SET is_business_owner = 1, "
            f"business_income = monthly_income WHERE {untouched} "
            "AND employment IN ('Self-Employed', 'Business Owner', 'Freelancer')"
        )
    conn.commit()
    _columns_ready = True


def _applicants_conn():
    conn = get_connection()
    try:
        _ensure_applicant_columns(conn)
    except Exception:
        conn.close()
        raise
    return conn


def _row_values(record: dict, cols=None):
    values = []
    for c in cols or APPLICANT_COLUMNS:
        v = record.get(c)
        if v is None and c in COLUMN_DEFAULTS:
            v = COLUMN_DEFAULTS[c]
        values.append(v)
    return values


def load_applicants(user_id=None):
    """All applicants, or only the ones registered by `user_id`."""
    try:
        conn = _applicants_conn()
        try:
            cur = conn.cursor(dictionary=True)
            if user_id is None:
                cur.execute("SELECT * FROM applicants ORDER BY id ASC")
            else:
                cur.execute(
                    "SELECT * FROM applicants WHERE user_id = %s ORDER BY id ASC",
                    (user_id,),
                )
            return [_row_to_dict(row) for row in cur.fetchall()]
        finally:
            conn.close()
    except Error:
        return []


def _insert_applicant(cur, record: dict, keep_id: bool = False):
    cols = list(APPLICANT_COLUMNS)
    values = _row_values(record, cols)
    submitted_at = record.get("submitted_at") or datetime.now().isoformat(
        timespec="seconds"
    )

    if keep_id and record.get("id") is not None:
        cur.execute(
            f"""
            INSERT INTO applicants (
                id, {", ".join(cols)}, submitted_at
            ) VALUES (
                %s, {", ".join(["%s"] * len(cols))}, %s
            )
            """,
            [record["id"], *values, submitted_at],
        )
    else:
        record["id"] = _new_applicant_id(cur)
        cur.execute(
            f"""
            INSERT INTO applicants (
                id, {", ".join(cols)}, submitted_at
            ) VALUES (
                %s, {", ".join(["%s"] * len(cols))}, %s
            )
            """,
            [record["id"], *values, submitted_at],
        )


def add_applicant(record: dict) -> dict:
    record = dict(record)
    record["submitted_at"] = datetime.now().isoformat(timespec="seconds")
    conn = _applicants_conn()
    try:
        cur = conn.cursor()
        _insert_applicant(cur, record, keep_id=False)
        conn.commit()
        return record
    finally:
        conn.close()


def add_joint_applicants(primary: dict, co_borrower: dict):
    """Save a borrower and their co-borrower together as two linked rows
    (each one's co_borrower_id points at the other). All or nothing.
    Returns (primary_record, co_borrower_record) with their new ids."""
    primary, co_borrower = dict(primary), dict(co_borrower)
    now = datetime.now().isoformat(timespec="seconds")
    primary["submitted_at"] = co_borrower["submitted_at"] = now
    primary.update(borrower_role="Primary", co_borrower_id=None)
    co_borrower["borrower_role"] = "Co-borrower"

    conn = _applicants_conn()
    try:
        cur = conn.cursor()
        _insert_applicant(cur, primary, keep_id=False)
        co_borrower["co_borrower_id"] = primary["id"]
        _insert_applicant(cur, co_borrower, keep_id=False)
        cur.execute(
            "UPDATE applicants SET co_borrower_id = %s WHERE id = %s",
            (co_borrower["id"], primary["id"]),
        )
        primary["co_borrower_id"] = co_borrower["id"]
        conn.commit()
        return primary, co_borrower
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_applicant(applicant_id: int):
    repayment_store.delete_schedule(applicant_id)  # its repayment schedule goes with it
    conn = _applicants_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT government_id_path, proof_of_income_path "
            "FROM applicants WHERE id = %s",
            (applicant_id,),
        )
        files = cur.fetchone() or ()
        # the other borrower of a joint application becomes a standalone record
        cur.execute(
            "UPDATE applicants SET co_borrower_id = NULL, "
            "borrower_role = 'Primary' WHERE co_borrower_id = %s",
            (applicant_id,),
        )
        cur.execute("DELETE FROM applicants WHERE id = %s", (applicant_id,))
        conn.commit()
    finally:
        conn.close()
    for rel_path in files:
        delete_upload(rel_path)


def delete_all_applicants(user_id=None) -> int:
    """Remove every applicant row (or only `user_id`'s rows). Returns rows deleted."""
    where, args = ("", ()) if user_id is None else (" WHERE user_id = %s", (user_id,))
    if user_id is None:
        repayment_store.delete_all()
    else:
        repayment_store.delete_for_user(user_id)
    conn = _applicants_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT government_id_path, proof_of_income_path FROM applicants" + where,
            args,
        )
        files = [p for row in cur.fetchall() for p in row]
        cur.execute("DELETE FROM applicants" + where, args)
        deleted = cur.rowcount
        conn.commit()
    finally:
        conn.close()
    for rel_path in files:
        delete_upload(rel_path)
    return deleted


def update_applicant(record: dict):
    """Update prediction fields (and full row) for one applicant.
    The owner (user_id) is never changed by an update."""
    cols = [c for c in APPLICANT_COLUMNS if c != "user_id"]
    assignments = ", ".join(f"{c} = %s" for c in cols)
    values = _row_values(record, cols)
    conn = _applicants_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            f"UPDATE applicants SET {assignments} WHERE id = %s",
            [*values, record["id"]],
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- #
# Training data (labeled historical applicants)
# ---------------------------------------------------------------- #
def load_training_data():
    return _load_list(TRAINING_FILE)


def save_training_data(records):
    _save_list(TRAINING_FILE, records)


def add_training_records_bulk(new_records: list) -> int:
    records = load_training_data()
    next_id = _next_id(records)
    now = datetime.now().isoformat(timespec="seconds")
    for rec in new_records:
        rec = dict(rec)
        rec["id"] = next_id
        rec["added_at"] = now
        records.append(rec)
        next_id += 1
    save_training_data(records)
    return len(new_records)


def delete_training_records(record_ids) -> int:
    """Delete several imported training records at once. Returns how many went."""
    ids = set(record_ids)
    records = load_training_data()
    kept = [r for r in records if r.get("id") not in ids]
    save_training_data(kept)
    return len(records) - len(kept)


def clear_training_data() -> int:
    """Delete every imported training record. Returns rows deleted."""
    count = len(load_training_data())
    save_training_data([])
    return count


# ---------------------------------------------------------------- #
# Model metadata
# ---------------------------------------------------------------- #
def load_model_meta():
    _ensure_data_dir()
    if not os.path.exists(MODEL_META_FILE):
        return None
    try:
        with open(MODEL_META_FILE, "r", encoding="utf-8") as f:
            content = f.read().strip()
            return json.loads(content) if content else None
    except (json.JSONDecodeError, OSError):
        return None


def save_model_meta(meta: dict):
    _ensure_data_dir()
    with open(MODEL_META_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, default=str)



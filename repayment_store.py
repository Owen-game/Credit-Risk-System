"""
repayment_store.py
------------------
Persistence + schedule maths for the "Repayment" tab.

MySQL table `loan_repayments` holds one row per installment (weekly or monthly) of an
accepted borrower's loan. It is created automatically the first time the tab
is used (database.sql also creates it for new installs), so nobody has to
re-import anything.

Only accepted borrowers get a schedule - that rule is enforced in the tab
(repayment_tab.py), which only ever offers accepted applicants.
"""

import calendar
from datetime import date, timedelta

from mysql.connector import Error

from db import get_connection

# interest bases offered when a schedule is created
AMORTIZED = "Annual rate, reducing balance (amortized)"
FLAT = "Annual rate, flat on the original amount"
INTEREST_BASES = [AMORTIZED, FLAT]

PAID_TOLERANCE = 0.005  # half a centavo: float noise must not leave a "balance"

_table_ready = False


def _ensure_table(conn):
    global _table_ready
    if _table_ready:
        return
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS loan_repayments (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            applicant_id BIGINT NOT NULL,
            installment_no INT NOT NULL,
            due_date DATE NOT NULL,
            amount_due DOUBLE NOT NULL,
            amount_paid DOUBLE NOT NULL DEFAULT 0,
            paid_at DATE NULL,
            note VARCHAR(255) NOT NULL DEFAULT '',
            UNIQUE KEY uq_repayment_installment (applicant_id, installment_no),
            KEY idx_repayment_applicant (applicant_id)
        ) ENGINE=InnoDB
        """
    )
    conn.commit()
    _table_ready = True


def _conn():
    conn = get_connection()
    try:
        _ensure_table(conn)
    except Exception:
        conn.close()
        raise
    return conn


# ---------------------------------------------------------------- #
# Schedule maths
# ---------------------------------------------------------------- #
def add_months(start: date, months: int) -> date:
    """`start` moved forward by whole months (31 Jan + 1 month -> 28/29 Feb)."""
    index = start.month - 1 + months
    year, month = start.year + index // 12, index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def build_schedule(principal, annual_rate_pct, months, first_due: date,
                   basis=AMORTIZED, unit="months"):
    """Equal installments: monthly for a term in months, weekly (every 7 days)
    for a term in weeks. `months` is the NUMBER of installments (months or
    weeks, per `unit`). Returns a list of {installment_no, due_date,
    amount_due}; the last installment absorbs the rounding difference so the
    schedule adds up exactly."""
    weekly = unit == "weeks"
    periods_per_year = 52.0 if weekly else 12.0
    principal = float(principal)
    months = int(months)
    rate = float(annual_rate_pct or 0.0) / 100.0

    if basis == FLAT:
        total = principal + principal * rate * months / periods_per_year
        payment = total / months
    else:
        period_rate = rate / periods_per_year
        if period_rate == 0:
            payment = principal / months
        else:
            payment = principal * period_rate / (1 - (1 + period_rate) ** -months)
        total = payment * months

    payment_r = round(payment, 2)
    rows = []
    running = 0.0
    for i in range(1, months + 1):
        amount = payment_r if i < months else round(total - running, 2)
        running += amount
        rows.append(
            {
                "installment_no": i,
                "due_date": (
                    first_due + timedelta(weeks=i - 1) if weekly
                    else add_months(first_due, i - 1)
                ),
                "amount_due": amount,
            }
        )
    return rows


def balance_of(row) -> float:
    return max(0.0, round(float(row["amount_due"]) - float(row["amount_paid"]), 2))


def installment_status(row, today: date | None = None) -> str:
    """Paid / Overdue / Partial / Upcoming."""
    today = today or date.today()
    if balance_of(row) <= PAID_TOLERANCE:
        return "Paid"
    if row["due_date"] < today:
        return "Overdue"
    if float(row["amount_paid"]) > PAID_TOLERANCE:
        return "Partial"
    return "Upcoming"


def summarize(rows, today: date | None = None) -> dict:
    """Totals + overall state for one borrower's schedule rows."""
    today = today or date.today()
    if not rows:
        return {
            "state": "No schedule",
            "installments": 0,
            "paid_count": 0,
            "overdue_count": 0,
            "total_due": 0.0,
            "total_paid": 0.0,
            "balance": 0.0,
            "monthly_payment": 0.0,
            "next_due": None,
            "next_amount": 0.0,
        }
    total_due = round(sum(float(r["amount_due"]) for r in rows), 2)
    total_paid = round(sum(float(r["amount_paid"]) for r in rows), 2)
    statuses = [installment_status(r, today) for r in rows]
    unpaid = [r for r, s in zip(rows, statuses) if s != "Paid"]
    overdue = statuses.count("Overdue")
    if not unpaid:
        state = "Fully paid"
    elif overdue:
        state = "Overdue"
    else:
        state = "On track"
    nxt = min(unpaid, key=lambda r: r["installment_no"]) if unpaid else None
    return {
        "state": state,
        "installments": len(rows),
        "paid_count": statuses.count("Paid"),
        "overdue_count": overdue,
        "total_due": total_due,
        "total_paid": total_paid,
        "balance": max(0.0, round(total_due - total_paid, 2)),
        "monthly_payment": float(rows[0]["amount_due"]),
        "next_due": nxt["due_date"] if nxt else None,
        "next_amount": balance_of(nxt) if nxt else 0.0,
    }


# ---------------------------------------------------------------- #
# Reading
# ---------------------------------------------------------------- #


def load_schedules(applicant_ids) -> dict:
    """{applicant_id: [installment rows]} for several borrowers in one query."""
    ids = [int(i) for i in applicant_ids]
    if not ids:
        return {}
    try:
        conn = _conn()
        try:
            cur = conn.cursor(dictionary=True)
            marks = ", ".join(["%s"] * len(ids))
            cur.execute(
                f"SELECT * FROM loan_repayments WHERE applicant_id IN ({marks}) "
                "ORDER BY applicant_id ASC, installment_no ASC",
                ids,
            )
            out = {}
            for row in cur.fetchall():
                out.setdefault(row["applicant_id"], []).append(row)
            return out
        finally:
            conn.close()
    except Error:
        return {}


# ---------------------------------------------------------------- #
# Writing
# ---------------------------------------------------------------- #
def create_schedule(applicant_id: int, schedule_rows: list):
    """Save a new schedule. Refuses to overwrite one that already has payments."""
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT COALESCE(SUM(amount_paid), 0) FROM loan_repayments "
            "WHERE applicant_id = %s FOR UPDATE",
            (int(applicant_id),),
        )
        if float(cur.fetchone()[0]) > 0:
            raise ValueError("This loan already has payments recorded.")
        cur.execute(
            "DELETE FROM loan_repayments WHERE applicant_id = %s", (int(applicant_id),)
        )
        cur.executemany(
            "INSERT INTO loan_repayments "
            "(applicant_id, installment_no, due_date, amount_due) "
            "VALUES (%s, %s, %s, %s)",
            [
                (int(applicant_id), r["installment_no"], r["due_date"], r["amount_due"])
                for r in schedule_rows
            ],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_payment(applicant_id: int, installment_no: int, amount: float,
                   paid_on: date, note: str = ""):
    """Add a payment to one installment. Partial payments are fine; paying more
    than the installment's balance is refused."""
    amount = round(float(amount), 2)
    paid_on = date.today()  # always the server's date, never a date typed by a user
    if amount <= 0:
        raise ValueError("Enter an amount greater than zero.")
    conn = _conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT * FROM loan_repayments WHERE applicant_id = %s "
            "AND installment_no = %s FOR UPDATE",
            (int(applicant_id), int(installment_no)),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("That installment was not found.")
        remaining = balance_of(row)
        if amount > remaining + PAID_TOLERANCE:
            raise ValueError(
                f"The balance of installment #{installment_no} is only "
                f"₱{remaining:,.2f}."
            )
        new_paid = round(float(row["amount_paid"]) + amount, 2)
        if new_paid >= float(row["amount_due"]) - PAID_TOLERANCE:
            new_paid = float(row["amount_due"])  # settle exactly
        cur.execute(
            "UPDATE loan_repayments SET amount_paid = %s, paid_at = %s, note = %s "
            "WHERE id = %s",
            (new_paid, paid_on, (note or row["note"] or "")[:255], row["id"]),
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def set_payment(applicant_id: int, installment_no: int, amount_paid: float,
                paid_on: date | None = None, note: str = ""):
    """Overwrite what was paid on one installment (to fix a data-entry mistake).
    0 clears the payment; the amount can not be more than the installment due."""
    amount_paid = round(float(amount_paid or 0), 2)
    if amount_paid < 0:
        raise ValueError("The amount can not be negative.")
    conn = _conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT * FROM loan_repayments WHERE applicant_id = %s "
            "AND installment_no = %s FOR UPDATE",
            (int(applicant_id), int(installment_no)),
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("That installment was not found.")
        due = float(row["amount_due"])
        if amount_paid > due + PAID_TOLERANCE:
            raise ValueError(f"Installment #{installment_no} is only ₱{due:,.2f}.")
        if amount_paid <= PAID_TOLERANCE:
            cur.execute(
                "UPDATE loan_repayments SET amount_paid = 0, paid_at = NULL, note = '' "
                "WHERE id = %s",
                (row["id"],),
            )
        else:
            if amount_paid >= due - PAID_TOLERANCE:
                amount_paid = due  # settle exactly
            cur.execute(
                "UPDATE loan_repayments SET amount_paid = %s, paid_at = %s, note = %s "
                "WHERE id = %s",
                (amount_paid, row["paid_at"] or date.today(), (note or "")[:255], row["id"]),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def delete_schedule(applicant_id: int):
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM loan_repayments WHERE applicant_id = %s", (int(applicant_id),)
        )
        conn.commit()
    finally:
        conn.close()


def delete_for_user(user_id: int):
    """Remove the schedules of every applicant registered by `user_id`
    (called before 'Delete all applicants' removes those rows)."""
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE r FROM loan_repayments r JOIN applicants a "
            "ON a.id = r.applicant_id WHERE a.user_id = %s",
            (user_id,),
        )
        conn.commit()
    finally:
        conn.close()


def delete_all():
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM loan_repayments")
        conn.commit()
    finally:
        conn.close()

"""
returning_applicant.py
----------------------
Who can apply for a new loan WITHOUT re-entering their personal details.

An applicant is a "returning applicant" once every installment of their loan
has been paid. For a joint loan that is both people on it (the borrower and the
co-borrower): either of them can come back on their own.

The new application reuses the saved personal information (name, age, gender,
civil status, address, contact, email) and the government ID on file. Only the
financial and loan details are filled in again, and a co-borrower can still be
added. The new record points back at the old one (source_applicant_id) so the
same loan can not be "re-applied from" twice while the new one is still alive.

No Streamlit and no database in here, so it stays easy to test.
"""

from datetime import date

import loan_model as model
import repayment_store as repay

LENDER_NAME = "CARD Inc."  # shown as the "previous lender" of the paid-off loan

# the personal fields copied from the old record into the new application
PERSONAL_FIELDS = (
    "full_name",
    "age",
    "gender",
    "civil_status",
    "address",
    "contact_number",
    "email",
)


def _is_accepted(record) -> bool:
    return model.normalize_status(record.get("prediction")) == "Accepted"


def _is_rejected(record) -> bool:
    return model.normalize_status(record.get("prediction")) == "Rejected"


def _loan_rows(record, by_id, schedules):
    """(loan_record, installment rows) of the loan `record` is on. The schedule
    belongs to one row of a joint application, so look at both people."""
    ids = [record["id"]]
    partner_id = record.get("co_borrower_id")
    if partner_id in by_id:
        ids.append(partner_id)
    for loan_id in ids:
        rows = schedules.get(loan_id)
        if rows:
            return by_id[loan_id], rows
    return None, []


def late_payment_count(rows) -> int:
    """Installments that were settled after their due date."""
    late = 0
    for row in rows:
        paid_at, due = row.get("paid_at"), row.get("due_date")
        if paid_at is not None and due is not None and paid_at > due:
            late += 1
    return late


def history_of(loan_record, rows) -> dict:
    """The 'previous loan' answers for the paid-off loan, ready to prefill the
    Repayment record section of the form."""
    return {
        "has_previous_loan": 1,
        "prev_loan_status": "Fully paid",
        "prev_lender": LENDER_NAME,
        "prev_loan_amount": float(loan_record.get("loan_amount_requested") or 0.0),
        "prev_outstanding_balance": 0.0,
        "prev_late_payments": late_payment_count(rows),
        "prev_missed_payments": 0,
    }


def paid_off_on(rows):
    """Date of the last payment that closed the loan (None if unknown)."""
    dates = [r["paid_at"] for r in rows if r.get("paid_at") is not None]
    return max(dates) if dates else None


def returning_candidates(records: list, schedules: dict, today: date | None = None) -> list:
    """Everyone who can apply again, newest paid-off loan first.

    records    the user's applicant records
    schedules  {applicant_id: [installment rows]} (repayment_store.load_schedules)

    Each item: {"record": the person's record, "loan": the loan record the
    schedule belongs to, "rows": its installments, "history": previous-loan
    answers, "paid_off_on": date or None}.
    """
    today = today or date.today()
    by_id = {r["id"]: r for r in records}

    # records that already have a live follow-up application (anything not rejected)
    superseded = {
        r["source_applicant_id"]
        for r in records
        if r.get("source_applicant_id") and not _is_rejected(r)
    }

    out = []
    for record in records:
        if record["id"] in superseded or not _is_accepted(record):
            continue
        loan, rows = _loan_rows(record, by_id, schedules)
        if loan is None or repay.summarize(rows, today)["state"] != "Fully paid":
            continue
        out.append(
            {
                "record": record,
                "loan": loan,
                "rows": rows,
                "history": history_of(loan, rows),
                "paid_off_on": paid_off_on(rows),
            }
        )
    out.sort(key=lambda c: (c["paid_off_on"] or date.min, c["record"]["id"]), reverse=True)
    return out

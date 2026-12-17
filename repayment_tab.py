"""
repayment_tab.py
----------------
"Repayment" tab of the user panel (plugged into loan_dashboard.py).

Only ACCEPTED borrowers appear here. For each one the user can:
  - create a repayment schedule (weekly for a term in weeks, monthly for months) (first due date + interest basis),
  - record payments (partial payments allowed) against each installment,
  - see what is paid, what is left, what is overdue and what falls due next,
  - correct a wrong entry or delete the schedule.

A joint application is ONE loan: it is listed once (one row, one schedule, one
set of payments) with both borrowers named, and both are responsible for it.
"""

from datetime import date, timedelta

import pandas as pd
import streamlit as st

import ui_styles

import loan_model as model
import loan_store as store
import loan_term as term_util
import repayment_store as repay


def _period(record) -> str:
    """'week' or 'month': how often this loan's installments fall due."""
    return "week" if term_util.term_of(record)[1] == term_util.WEEKS else "month"


def _peso(value) -> str:
    return f"₱{float(value or 0):,.2f}"


def _date(value) -> str:
    return value.strftime("%b %d, %Y") if value else "—"


def _current_user_id():
    return (st.session_state.get("user") or {}).get("id")


def _is_accepted(record) -> bool:
    return model.normalize_status(record.get("prediction")) == "Accepted"


def eligible_borrowers(records: list) -> list:
    """Accepted applicants only. When a joint application has two accepted
    borrowers, only the primary one is listed (the loan is the same)."""
    by_id = {r["id"]: r for r in records}
    out = []
    for r in records:
        if not _is_accepted(r):
            continue
        partner = by_id.get(r.get("co_borrower_id"))
        if (
            r.get("borrower_role") == "Co-borrower"
            and partner is not None
            and _is_accepted(partner)
        ):
            continue
        out.append(r)
    return out


def _partner(record, by_id):
    return by_id.get(record.get("co_borrower_id"))


def _joint_name(record, by_id) -> str:
    partner = _partner(record, by_id)
    if partner is None:
        return record["full_name"]
    return f"{record['full_name']} & {partner['full_name']}"


def _matches(record, query: str, by_id=None) -> bool:
    query = (query or "").strip().lower().lstrip("#")
    if not query:
        return True
    people = [record]
    partner = _partner(record, by_id or {})
    if partner is not None:
        people.append(partner)
    return any(
        query in str(p.get("id", "")) or query in str(p.get("full_name", "")).lower()
        for p in people
    )


# ------------------------------------------------------------------ #
# Overview (all accepted borrowers)
# ------------------------------------------------------------------ #
def _overview_frame(borrowers, summaries, by_id):
    rows = []
    for r in borrowers:
        s = summaries[r["id"]]
        has_plan = s["installments"] > 0
        partner = _partner(r, by_id)
        rows.append(
            {
                "ID": r["id"],
                "Borrower": r["full_name"],
                "Co-borrower": (
                    f"{partner['full_name']} (ID {partner['id']})" if partner else "—"
                ),
                "Loan amount": _peso(r.get("loan_amount_requested")),
                "Payment": (
                    f"{_peso(s['monthly_payment'])} / {_period(r)}" if has_plan else "—"
                ),
                "Paid": _peso(s["total_paid"]) if has_plan else "—",
                "Balance": _peso(s["balance"]) if has_plan else "—",
                "Installments paid": (
                    f"{s['paid_count']} / {s['installments']}" if has_plan else "—"
                ),
                "Next due": _date(s["next_due"]) if has_plan else "—",
                "Status": s["state"],
            }
        )
    return pd.DataFrame(rows)


def _style_status(df: pd.DataFrame):
    colors = {
        "Paid": "color: #027a48; font-weight: 600",
        "Fully paid": "color: #027a48; font-weight: 600",
        "On track": "color: #175cd3; font-weight: 600",
        "Partial": "color: #b54708; font-weight: 600",
        "Overdue": "color: #b42318; font-weight: 600",
        "No schedule": "color: #667085",
    }
    styler = df.style
    apply = getattr(styler, "map", None) or styler.applymap  # pandas < 2.1 fallback
    return apply(lambda v: colors.get(v, ""), subset=["Status"])


# ------------------------------------------------------------------ #
# One borrower: schedule setup
# ------------------------------------------------------------------ #
def _render_setup(record):
    aid = record["id"]
    amount = float(record.get("loan_amount_requested") or 0)
    term, unit = term_util.term_of(record)
    term = int(term or 0)
    period = "week" if unit == term_util.WEEKS else "month"
    rate = float(record.get("interest_rate") or 0)

    st.info("No repayment schedule yet.")
    if amount <= 0 or term < 1:
        st.warning(
            "This applicant has no loan amount or loan term on file. "
            "Edit the applicant in Applicant records first."
        )
        return

    c1, c2 = st.columns(2)
    first_due = c1.date_input(
        "First due date",
        value=(
            date.today() + timedelta(weeks=1)
            if unit == term_util.WEEKS
            else repay.add_months(date.today(), 1)
        ),
        key=f"repay_first_due_{aid}",
        format="YYYY-MM-DD",
    )
    basis = c2.selectbox(
        "Interest basis",
        repay.INTEREST_BASES,
        key=f"repay_basis_{aid}",
    )

    preview = repay.build_schedule(amount, rate, term, first_due, basis, unit)
    total = round(sum(r["amount_due"] for r in preview), 2)
    m1, m2, m3 = st.columns(3)
    m1.metric(f"{period.capitalize()}ly payment", _peso(preview[0]["amount_due"]))
    m2.metric("Total payable", _peso(total))
    m3.metric("Total interest", _peso(total - amount))

    if st.button("Create repayment schedule", type="primary", key=f"repay_create_{aid}"):
        try:
            repay.create_schedule(aid, preview)
            st.session_state["repay_flash"] = (
                "success",
                f"Repayment schedule created for "
                f"{record.get('display_name') or record['full_name']}.",
            )
        except Exception as e:
            st.session_state["repay_flash"] = ("error", f"Could not create the schedule. ({e})")
        st.rerun()


# ------------------------------------------------------------------ #
# One borrower: payments + schedule
# ------------------------------------------------------------------ #
def _schedule_frame(rows, today):
    return pd.DataFrame(
        [
            {
                "Installment": f"#{r['installment_no']}",
                "Due date": _date(r["due_date"]),
                "Amount due": _peso(r["amount_due"]),
                "Paid": _peso(r["amount_paid"]),
                "Balance": _peso(repay.balance_of(r)),
                "Paid on": _date(r["paid_at"]),
                "Status": repay.installment_status(r, today),
                "Note": r.get("note") or "",
            }
            for r in rows
        ]
    )


PAYMENT_CSS = """
<style>
.pay-chips { display: flex; gap: 0.6rem; flex-wrap: wrap; margin: 0.2rem 0 0.9rem 0; }
.pay-chips div { background: #eef7f1; border-radius: 10px; padding: 0.45rem 0.9rem; min-width: 120px; }
.pay-chips span { display: block; color: #66726b !important; font-size: 0.7rem; font-weight: 600;
  text-transform: uppercase; letter-spacing: 0.06em; }
.pay-chips b { color: #0a4429 !important; font-size: 0.98rem; font-weight: 800; }
</style>
"""


def _render_payment_form(record, rows, today):
    aid = record["id"]
    unpaid = [r for r in rows if repay.balance_of(r) > repay.PAID_TOLERANCE]
    if not unpaid:
        st.success("This loan is fully paid.")
        return
    st.markdown(PAYMENT_CSS, unsafe_allow_html=True)

    by_no = {r["installment_no"]: r for r in unpaid}

    def label(no):
        return f"Installment #{no} · due {_date(by_no[no]['due_date'])}"

    from loan_dashboard import money_input  # late import: loan_dashboard imports this module

    with st.container(border=True):
        st.markdown("**Record a payment**")
        choice = st.selectbox(
            "Installment",
            list(by_no),
            format_func=label,
            key=f"repay_pick_{aid}",
        )
        row = by_no[choice]
        balance = repay.balance_of(row)
        status = repay.installment_status(row, today)
        st.markdown(
            '<div class="pay-chips">'
            f'<div><span>Due date</span><b>{_date(row["due_date"])}</b></div>'
            f'<div><span>Balance</span><b>{_peso(balance)}</b></div>'
            f'<div><span>Status</span><b>{status}</b></div>'
            "</div>",
            unsafe_allow_html=True,
        )
        # the key carries the current balance so the box refills after each payment
        suffix = f"{aid}_{choice}_{int(round(balance * 100))}"

        c1, c2, c3 = st.columns([1.2, 1, 1.6])
        amount = money_input(
            "Amount paid", f"repay_amt_{suffix}", float(balance), container=c1
        )
        amount_ok = amount is not None and 0.01 <= amount <= balance + repay.PAID_TOLERANCE
        # the date is always today's date and cannot be changed
        c2.text_input("Date paid", value=today.isoformat(), disabled=True, key=f"repay_date_{aid}_{today}")
        paid_on = today
        note = c3.text_input(
            "Note (optional)",
            key=f"repay_note_{suffix}",
            placeholder="e.g. GCash ref no.",
            max_chars=255,
        )
        if not amount_ok:
            st.caption(f"Enter an amount up to {_peso(balance)}.")
        _, btn_col = st.columns([3, 1.2])
        record_clicked = btn_col.button(
            "Record payment",
            type="primary",
            key=f"repay_record_{aid}",
            disabled=not amount_ok,
            width="stretch",
        )
    if record_clicked:
        try:
            repay.record_payment(aid, choice, min(amount, balance), paid_on, note)
            st.session_state["repay_flash"] = (
                "success",
                f"Recorded {_peso(amount)} for installment #{choice}.",
            )
        except Exception as e:
            st.session_state["repay_flash"] = ("error", str(e))
        st.rerun()


@st.dialog("Edit payments", width="large")
def _edit_payments_dialog(record, rows):
    """Fix a payment that was typed in wrong: change what was paid, when, or clear it."""
    from loan_dashboard import money_input  # late import: loan_dashboard imports this module

    aid = record["id"]
    by_no = {r["installment_no"]: r for r in rows}
    st.markdown(f"**{record.get('display_name') or record['full_name']}**")

    def label(no):
        r = by_no[no]
        return (
            f"#{no} · due {_date(r['due_date'])} · "
            f"{_peso(r['amount_due'])} · paid {_peso(r['amount_paid'])}"
        )

    first_open = next((n for n, r in by_no.items() if float(r["amount_paid"]) > 0), None)
    nos = list(by_no)
    no = st.selectbox(
        "Installment",
        nos,
        index=nos.index(first_open) if first_open in nos else 0,
        format_func=label,
        key=f"edit_pay_pick_{aid}",
    )
    row = by_no[no]
    due = float(row["amount_due"])
    paid = float(row["amount_paid"])
    suffix = f"{aid}_{no}_{int(round(paid * 100))}"

    c1, c2 = st.columns(2)
    amount = money_input("Amount paid", f"edit_pay_amt_{suffix}", paid, container=c1)
    # the date can not be edited: an existing payment keeps its date, a new one gets today's
    paid_on = row["paid_at"] or date.today()
    c2.text_input("Date paid", value=paid_on.isoformat(), disabled=True, key=f"edit_pay_date_{suffix}")
    note = st.text_input(
        "Note (optional)",
        value=row.get("note") or "",
        key=f"edit_pay_note_{suffix}",
        max_chars=255,
    )
    st.caption(f"Amount due: {_peso(due)}. Enter 0 to clear this payment.")

    amount_ok = amount is not None and 0 <= amount <= due + repay.PAID_TOLERANCE
    save_col, cancel_col, _ = st.columns([1.3, 1, 2])
    if save_col.button("Save", type="primary", key=f"edit_pay_save_{aid}", disabled=not amount_ok, width="stretch"):
        try:
            repay.set_payment(aid, no, amount, paid_on, note)
            st.session_state["repay_flash"] = ("success", f"Payment on installment #{no} updated.")
        except Exception as e:
            st.session_state["repay_flash"] = ("error", str(e))
        st.rerun()
    if cancel_col.button("Cancel", key=f"edit_pay_cancel_{aid}", width="stretch"):
        st.rerun()


def _render_schedule(record, rows, today):
    s = repay.summarize(rows, today)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total payable", _peso(s["total_due"]))
    m2.metric("Paid so far", _peso(s["total_paid"]))
    m3.metric("Balance", _peso(s["balance"]))
    m4.metric("Status", s["state"])

    ratio = s["total_paid"] / s["total_due"] if s["total_due"] else 0.0
    st.progress(
        min(1.0, max(0.0, ratio)),
        text=f"{s['paid_count']} of {s['installments']} installments paid ({ratio:.0%})",
    )
    if s["next_due"]:
        st.caption(
            f"Next payment: {_peso(s['next_amount'])} due {_date(s['next_due'])}"
            + (f" · {s['overdue_count']} overdue" if s["overdue_count"] else "")
        )

    _render_payment_form(record, rows, today)

    st.markdown("**Schedule**")
    frame = _schedule_frame(rows, today)
    st.dataframe(_style_status(frame), width="stretch", hide_index=True)


# ------------------------------------------------------------------ #
# Entry point
# ------------------------------------------------------------------ #
def render_repayment_tab():
    st.subheader("Repayment")

    flash = st.session_state.pop("repay_flash", None)
    if flash:
        kind, msg = flash
        {"success": ui_styles.t_success, "warning": ui_styles.t_warning}.get(kind, ui_styles.t_error)(msg)

    records = store.load_applicants(_current_user_id())
    borrowers = eligible_borrowers(records)
    if not borrowers:
        st.info("No accepted borrowers yet.")
        return

    today = date.today()
    schedules = repay.load_schedules([r["id"] for r in borrowers])
    summaries = {r["id"]: repay.summarize(schedules.get(r["id"], []), today) for r in borrowers}

    # ---- totals ----
    active = [s for s in summaries.values() if s["installments"]]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Accepted borrowers", len(borrowers))
    c2.metric("Collected", _peso(sum(s["total_paid"] for s in active)))
    c3.metric("Outstanding", _peso(sum(s["balance"] for s in active)))
    c4.metric("Loans overdue", sum(1 for s in active if s["state"] == "Overdue"))

    # ---- search + overview table ----
    query = st.text_input(
        "Search borrowers",
        key="repay_search",
        placeholder="Search by name or ID",
        label_visibility="collapsed",
    )
    by_id = {r["id"]: r for r in records}
    shown = [r for r in borrowers if _matches(r, query, by_id)]
    if not shown:
        st.info("No accepted borrowers match your search.")
        return
    frame = _overview_frame(shown, summaries, by_id)
    event = st.dataframe(
        _style_status(frame),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        # keyed by who is listed, so a ticked row never points at someone else
        key=f"repay_table_{abs(hash(tuple(r['id'] for r in shown)))}",
    )
    picked = event.selection.rows if event is not None else []
    chosen_id = int(frame.iloc[picked[0]]["ID"]) if picked else None
    rows = schedules.get(chosen_id, []) if chosen_id else []

    with st.container(border=True, key="applicant_actions"):
        edit_col, hint_col = st.columns([1.3, 4], vertical_alignment="center")
        wants_edit = edit_col.button(
            "Edit payments",
            key="repay_edit_payments",
            disabled=not rows,
            width="stretch",
        )
        if chosen_id is None:
            hint_col.caption("Tick a borrower to manage their payments.")
    if chosen_id is None:
        return

    partner = _partner(by_id[chosen_id], by_id)
    record = {**by_id[chosen_id], "display_name": _joint_name(by_id[chosen_id], by_id)}
    if wants_edit:
        _edit_payments_dialog(record, rows)

    st.divider()
    st.markdown(f"### {record['display_name']}")
    details = [
        f"ID {record['id']}",
        f"Loan {_peso(record.get('loan_amount_requested'))}",
        term_util.format_record_term(record),
        f"{float(record.get('interest_rate') or 0):g}% a year",
    ]
    if record.get("loan_purpose"):
        details.append(str(record["loan_purpose"]))
    st.caption(" · ".join(details))
    if partner is not None:
        st.caption(f"Co-borrower: {partner['full_name']} (ID {partner['id']})")

    if rows:
        _render_schedule(record, rows, today)
    else:
        _render_setup(record)

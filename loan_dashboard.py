"""
loan_dashboard.py
------------------
Everything shown after login. Plugs into user_app.py's render_dashboard().

User sidebar: New applicants / Applicant records / Repayment /
Dashboard / Messages
(Model training lives in the admin panel, /admin67; the tab function below is
reused there.)
"""

import html
import math
import re
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

import chat_ui
import dashboard_view
import loan_model as model
import loan_store as store
import loan_term as term_util
import messages
import repayment_store as repay
import repayment_tab
import returning_applicant as returning_util
import ui_styles

NAV_ITEMS = [
    "New applicants",
    "Returning applicants",
    "Applicant records",
    "Repayment",
    "Dashboard",
    "Messages",
]


# Active-tab highlight only (base sidebar styles live in app.py DASHBOARD_CSS)
ACTIVE_NAV_CSS = """
<style>
section[data-testid="stSidebar"] div[class*="st-key-__KEY__"] .stButton > button,
section[data-testid="stSidebar"] div[class*="st-key-__KEY__"] .stButton > button:hover {
    color: #ffffff !important;
    font-weight: 600 !important;
    background: #04572d !important;
}
section[data-testid="stSidebar"] div[class*="st-key-__KEY__"] .stButton > button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
</style>
"""

# Material icon shown before each sidebar item (falls back to a dot)
NAV_ICONS = {
    "New applicants": ":material/person_add:",
    "Returning applicants": ":material/autorenew:",
    "Applicant records": ":material/description:",
    "Repayment": ":material/payments:",
    "Dashboard": ":material/dashboard:",
    "Messages": ":material/chat_bubble:",
    "User management": ":material/group:",
    "All applicants": ":material/table_view:",
    "Password requests": ":material/lock_reset:",
    "Branches": ":material/account_tree:",
    "Model training": ":material/model_training:",
}

# Columns shown in the Applicant records view (every stored column)
# Columns shown in the Applicant records table (in this order)
TABLE_COLS = [
    "id",
    "full_name",
    "age",
    "monthly_income",
    "monthly_expenses",
    "existing_loans",
    "loan_amount_requested",
    "loan_term",
    "prediction",
]


DANGER_CSS = """
<style>
div[class*="st-key-danger_"] .stButton > button {
    background: #e5251b !important;
    border: 1px solid #b42318 !important;
    color: #ffffff !important;
    font-weight: 600 !important;
}
div[class*="st-key-danger_"] .stButton > button p,
div[class*="st-key-danger_"] .stButton > button span {
    color: #ffffff !important;
}
div[class*="st-key-danger_"] .stButton > button:hover {
    background: #b42318 !important;
}
</style>
"""


def _slug(label: str) -> str:
    return label.lower().replace(" ", "_")


def _display_prediction(value):
    value = model.normalize_status(value)
    if value == "Accepted":
        return "Accepted"
    if value == "Rejected":
        return "Rejected"
    return value if value else "—"


def _current_user_id():
    return (st.session_state.get("user") or {}).get("id")


def render_sidebar_nav(items=None, state_key="active_tab", header="Menu", badges=None):
    """Sidebar buttons. `badges` maps a nav item to a number shown after its label."""
    items = items or NAV_ITEMS
    badges = badges or {}
    if st.session_state.get(state_key) not in items:
        st.session_state[state_key] = items[0]

    st.sidebar.markdown(
        ui_styles.brand_html()
        + f'<div class="nav-section">{html.escape(header)}</div>',
        unsafe_allow_html=True,
    )

    active = st.session_state[state_key]
    for item in items:
        key = f"nav_{_slug(item)}"
        label = f"{item}  ●" if badges.get(item) else item
        with st.sidebar.container(key=key):
            if st.button(
                label,
                key=f"btn_{_slug(item)}",
                icon=NAV_ICONS.get(item, ":material/circle:"),
                width="stretch",
            ):
                st.session_state[state_key] = item
                st.rerun()
        if item == active:
            st.markdown(
                ACTIVE_NAV_CSS.replace("__KEY__", key),
                unsafe_allow_html=True,
            )
    return st.session_state[state_key]


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_UPLOAD_MB = 10
YES_NO = ["Yes", "No"]
IMAGE_TYPES = ["png", "jpg", "jpeg", "webp"]


def _default_num(defaults, key, cast):
    value = (defaults or {}).get(key)
    return cast(value) if value is not None else None


def _default_positive(defaults, key):
    """Stored amount to prefill, or None when it is 0 / missing."""
    value = (defaults or {}).get(key)
    return float(value) if value else None


def _default_index(options, value):
    try:
        return options.index(value)
    except ValueError:
        return 0


def _yes_no_select(label, key, flag):
    """Yes / No dropdown with nothing pre-selected, so it has to be answered.
    Returns 1, 0, or None while unanswered."""
    index = None if flag is None else (0 if flag else 1)
    choice = st.selectbox(
        label, YES_NO, index=index, key=key, placeholder="Select Yes or No"
    )
    return model.yes_no_to_flag(choice)


def _use_recommended(key, amount):
    st.session_state[key] = format_money(amount)


def _show_document(uploaded, stored_path):
    """Preview a freshly uploaded file, or the one already on file."""
    if uploaded is not None:
        if uploaded.type == "application/pdf":
            st.caption(f"PDF selected: {uploaded.name}")
        else:
            st.image(uploaded, width=300, caption=uploaded.name)
    elif stored_path:
        data = store.read_upload(stored_path)
        if data is None:
            st.caption("The saved file could not be found.")
        elif stored_path.lower().endswith(".pdf"):
            st.caption("A PDF is on file. Upload a new file to replace it.")
        else:
            st.image(data, width=300, caption="On file. Upload a new one to replace it.")


PREV_LOAN_STATUSES = [
    "Fully paid",
    "Currently paying",
    "Overdue",
    "Defaulted",
    "Restructured",
]


def _stored_flag(d, field):
    """Saved 0/1 flag for the edit form, or None for a new applicant (so the
    Yes / No dropdown starts empty and has to be answered)."""
    if not d or d.get(field) is None:
        return None
    return int(d[field])


CONTACT_DIGITS = 11  # Philippine mobile number, e.g. 09171234567


def _normalize_contact(raw) -> str:
    """Stored contact number -> digits only (+63 917 ... becomes 0917 ...)."""
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    if len(digits) == 12 and digits.startswith("63"):
        digits = "0" + digits[2:]
    return digits[:CONTACT_DIGITS]


def _keep_digits(key):
    """on_change for the contact box: whatever got in, keep only the digits."""
    st.session_state[key] = "".join(
        ch for ch in str(st.session_state.get(key) or "") if ch.isdigit()
    )[:CONTACT_DIGITS]


def _keep_term_digits(key):
    """on_change for the loan-term number box: keep only the digits."""
    st.session_state[key] = "".join(
        ch for ch in str(st.session_state.get(key) or "") if ch.isdigit()
    )[: term_util.MAX_DIGITS]


def _term_count_input(unit, key, value=None):
    """Text box asking how many weeks / months. Digits only. Returns an int or None."""
    if key not in st.session_state:
        st.session_state[key] = "" if value is None else str(int(value))
    with st.container(key=f"term_{key}"):  # the page script only lets digits in here
        text = st.text_input(
            f"How many {unit}?",
            key=key,
            on_change=_keep_term_digits,
            args=(key,),
            max_chars=term_util.MAX_DIGITS,
        )
    digits = "".join(ch for ch in str(text or "") if ch.isdigit())
    return int(digits) if digits else None


# Money boxes are text boxes (a number box cannot show thousands separators):
# whatever is typed is re-formatted as 1,000.00 when the box is left.
def format_money(value) -> str:
    """1000 -> '1,000.00' (empty string for None)."""
    if value is None or value == "":
        return ""
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return ""


def parse_money(text):
    """'1,000.5' -> 1000.5; empty / unreadable -> None."""
    cleaned = "".join(ch for ch in str(text or "") if ch.isdigit() or ch == ".")
    if cleaned.count(".") > 1:
        head, _, tail = cleaned.partition(".")
        cleaned = head + "." + tail.replace(".", "")
    if cleaned in ("", "."):
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _reformat_money(key):
    """on_change for money boxes: keep digits and one dot, show 1,000.00."""
    st.session_state[key] = format_money(parse_money(st.session_state.get(key)))


def money_input(label, key, value=None, *, container=None, help=None):
    """Text box for an amount of money. Returns a float, or None while empty."""
    box = container if container is not None else st
    if key not in st.session_state:
        st.session_state[key] = format_money(value)
    with box.container(key=f"money_{key}"):  # the page script only lets digits in here
        text = st.text_input(
            label,
            key=key,
            on_change=_reformat_money,
            args=(key,),
            help=help,
        )
    return parse_money(text)


def _fact(col, label, value):
    """One small label + value pair in the read-only profile card."""
    shown = "—" if value in (None, "") else str(value)
    col.markdown(
        f'<div style="font-size:0.78rem;color:#6b7280;margin-bottom:2px">{html.escape(label)}</div>'
        f'<div style="font-weight:600;margin-bottom:0.7rem">{html.escape(shown)}</div>',
        unsafe_allow_html=True,
    )


def _returning_profile(source: dict, values: dict):
    """Personal + contact details of a returning applicant: shown read-only and
    copied into `values`, so they are saved with the new application."""
    for field in returning_util.PERSONAL_FIELDS:
        values[field] = source.get(field)
    st.markdown("**Personal and contact information**")
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        _fact(c1, "Full name", source.get("full_name"))
        _fact(c2, "Age", source.get("age"))
        _fact(c3, "Gender", source.get("gender"))
        c4, c5, c6 = st.columns(3)
        _fact(c4, "Civil status", source.get("civil_status"))
        _fact(c5, "Contact number", source.get("contact_number"))
        _fact(c6, "Email", source.get("email"))
        _fact(st, "Address", source.get("address"))


def applicant_form_fields(
    key_prefix: str,
    defaults: dict | None = None,
    *,
    lock_loan: dict | None = None,
    offer_recommended: bool = False,
    returning: dict | None = None,
):
    """Render the applicant form and return its values.

    defaults            stored applicant record to prefill (Edit dialog)
    lock_loan           co-borrowers: the first borrower's loan amount, term,
                        interest rate and purpose, shown read-only (only the
                        collateral is the co-borrower's own)
    offer_recommended   show a "Use recommended amount" button (New applicant)
    returning           a candidate from returning_applicant.returning_candidates():
                        the personal details and government ID of that person are
                        reused (shown read-only), and the previous-loan answers
                        are prefilled from the loan they just paid off. Only the
                        financial and loan details are filled in.
    """
    d = defaults or {}
    values = {}
    source = returning["record"] if returning else None

    # Every widget key carries a "generation" number. Bumping it (after a
    # save, or when an edit dialog is reopened) gives brand-new, empty widgets.
    gen = st.session_state.get(f"{key_prefix}_upgen", 0)

    def k(name):
        return f"{key_prefix}_{name}_{gen}"

    if source is not None:
        _returning_profile(source, values)
    else:
        # ---- personal ----
        st.markdown("**Personal**")
        c1, c2 = st.columns(2)
        values["full_name"] = c1.text_input(
            "Full name", value=d.get("full_name") or "", key=k("full_name"),
        )
        values["age"] = c2.number_input(
            "Age",
            min_value=18,
            max_value=100,
            value=_default_num(d, "age", int),
            step=1,
            key=k("age"),
        )
        c3, c4 = st.columns(2)
        gender_options = list(model.CATEGORICAL_OPTIONS["gender"])
        if d.get("gender") and d["gender"] not in gender_options:
            gender_options.append(d["gender"])  # old record: keep what is stored
        values["gender"] = c3.selectbox(
            "Gender",
            gender_options,
            index=_default_index(gender_options, d.get("gender")),
            key=k("gender"),
        )
        values["civil_status"] = c4.selectbox(
            "Civil status",
            model.CATEGORICAL_OPTIONS["civil_status"],
            index=_default_index(
                model.CATEGORICAL_OPTIONS["civil_status"], d.get("civil_status")
            ),
            key=k("civil_status"),
        )
        values["address"] = st.text_input(
            "Address",
            value=d.get("address") or "",
            key=k("address"),
        )

        # ---- contact information ----
        st.markdown("**Contact information**")
        c5, c6 = st.columns(2)
        contact_key = k("contact")
        if contact_key not in st.session_state:
            st.session_state[contact_key] = _normalize_contact(d.get("contact_number"))
        values["contact_number"] = c5.text_input(
            "Contact number",
            key=contact_key,
            on_change=_keep_digits,
            args=(contact_key,),
        )
        values["email"] = c6.text_input(
            "Email",
            value=d.get("email") or "",
            key=k("email"),
        )

    # ---- employment & income ----
    st.markdown("**Employment & income**")
    e1, e2 = st.columns(2)
    with e1:
        employed = _yes_no_select(
            "Is the applicant employed?",
            k("is_employed"),
            model.yes_no_to_flag(d.get("is_employed")) if d else None,
        )
        employment_income = None
        if employed == 1:
            employment_income = money_input(
                "Monthly income from employment",
                k("employment_income"),
                _default_positive(d, "employment_income"),
            )
    with e2:
        business = _yes_no_select(
            "Is the applicant a business owner?",
            k("is_business_owner"),
            model.yes_no_to_flag(d.get("is_business_owner")) if d else None,
        )
        business_income = None
        if business == 1:
            business_income = money_input(
                "Monthly income from business",
                k("business_income"),
                _default_positive(d, "business_income"),
            )
    values["is_employed"] = employed
    values["is_business_owner"] = business
    values["employment_income"] = employment_income if employed == 1 else (
        0.0 if employed == 0 else None
    )
    values["business_income"] = business_income if business == 1 else (
        0.0 if business == 0 else None
    )
    # Older records (e.g. a retiree with a pension) can have income that is
    # neither from a job nor a business. Keep it instead of silently dropping it.
    other_income = 0.0
    if d:
        other_income = round(
            max(
                0.0,
                float(d.get("monthly_income") or 0)
                - float(d.get("employment_income") or 0)
                - float(d.get("business_income") or 0),
            ),
            2,
        )
    values["other_income"] = other_income
    total_income = (
        float(values["employment_income"] or 0.0)
        + float(values["business_income"] or 0.0)
        + other_income
    )
    values["monthly_income"] = total_income
    values["employment"] = (
        model.derive_employment_label(employed, business)
        if employed is not None and business is not None
        else None
    )
    st.markdown(f"**Total monthly income:** ₱{total_income:,.2f}")

    # ---- financial ----
    st.markdown("**Financial**")
    c7, c8 = st.columns(2)
    values["monthly_expenses"] = money_input(
        "Monthly expenses", k("expenses"), _default_num(d, "monthly_expenses", float),
        container=c7,
    )
    values["existing_loans"] = money_input(
        "Existing loans", k("existing_loans"), _default_num(d, "existing_loans", float),
        container=c8,
    )
    c9, c10 = st.columns(2)
    values["savings_assets"] = money_input(
        "Savings / assets", k("savings"), _default_num(d, "savings_assets", float),
        container=c9,
    )
    with c10:
        if lock_loan is not None:
            locked_amount = lock_loan.get("loan_amount_requested")
            st.text_input(
                "Loan amount requested",
                value=f"₱{float(locked_amount):,.2f}" if locked_amount is not None else "",
                disabled=True,
            )
            values["loan_amount_requested"] = locked_amount
        else:
            values["loan_amount_requested"] = money_input(
                "Loan amount requested",
                k("loan_amount"),
                _default_num(d, "loan_amount_requested", float),
            )
            recommended = model.recommended_loan_amount(total_income)
            if recommended is not None:
                if offer_recommended:
                    st.button(
                        f"Use ₱{recommended:,.0f}",
                        key=k("use_recommended"),
                        on_click=_use_recommended,
                        args=(k("loan_amount"), recommended),
                    )
    values["credit_card_balance"] = money_input(
        "Credit card balance", k("cc_balance"), _default_num(d, "credit_card_balance", float)
    )

    # ---- loan details ----
    st.markdown("**Loan details**")
    c11, c12 = st.columns(2)
    if lock_loan is not None:
        t_value, t_unit = term_util.term_of(lock_loan)
        rate = lock_loan.get("interest_rate")
        c11.text_input(
            "Loan term",
            value=term_util.format_term(t_value, t_unit),
            disabled=True,
        )
        c12.text_input(
            "Interest rate (%)",
            value=f"{float(rate):g}" if rate is not None else "",
            disabled=True,
        )
        values.update(
            loan_term_value=lock_loan.get("loan_term_value"),
            loan_term_unit=lock_loan.get("loan_term_unit"),
            loan_term_months=lock_loan.get("loan_term_months"),
        )
        if values["loan_term_value"] is None and t_value is not None:  # old record
            values.update(term_util.term_fields(t_value, t_unit))
        values["interest_rate"] = rate
    else:
        saved_value, saved_unit = term_util.term_of(d) if d else (None, None)
        with c11:
            unit_label = st.selectbox(
                "Loan term",
                term_util.UNIT_OPTIONS,
                index=(
                    term_util.UNIT_OPTIONS.index(term_util.label_of(saved_unit))
                    if saved_unit in term_util.UNITS
                    else None
                ),
                key=k("term_unit"),
                placeholder="Select Weeks or Months",
            )
            unit = term_util.unit_from_label(unit_label)
            count = None
            if unit is not None:  # the box appears once weeks / months is chosen
                count = _term_count_input(
                    unit, k("term_count"), saved_value if d else None
                )
        values["loan_term_unit"] = unit
        values["loan_term_value"] = count
        values["loan_term_months"] = term_util.to_months(count, unit)
        values["interest_rate"] = c12.number_input(
            "Interest rate (%)",
            min_value=0.0,
            max_value=100.0,
            value=_default_num(d, "interest_rate", float),
            step=0.1,
            format="%.1f",
            key=k("rate"),
        )

    # Keep lists local so the UI always matches the latest options
    # (avoids stale session-state values from older dropdown lists).
    loan_purpose_options = [
        "Debt Consolidation",
        "Credit Card Payoff",
        "Home Improvement",
        "Medical & Dental",
        "Vehicle Purchase / Repair",
        "Major Purchase",
        "Moving & Relocation",
        "Emergency Expense",
        "Special Event",
        "Business / Working Capital",
        "Education",
        "Other",
    ]
    collateral_options = [
        "None",
        "Real Estate",
        "Vehicle",
        "Cash / Savings Deposit",
        "Investment / Securities",
        "Equipment & Machinery",
        "Business Assets",
        "Valuables / Personal Property",
        "Other",
    ]

    # A stored custom value (typed under "Other") is shown as Other + text.
    def _select_default(options, stored):
        if stored in options:
            return stored, ""
        if stored:
            return "Other", stored
        return options[0], ""

    purpose_default, purpose_other_default = _select_default(
        loan_purpose_options, d.get("loan_purpose")
    )
    collateral_default, collateral_other_default = _select_default(
        collateral_options, d.get("collateral")
    )

    c13, c14 = st.columns(2)
    with c13:
        if lock_loan is not None:
            st.text_input(
                "Loan purpose",
                value=lock_loan.get("loan_purpose") or "",
                disabled=True,
            )
            purpose = None
            values["loan_purpose"] = lock_loan.get("loan_purpose")
        else:
            purpose = st.selectbox(
                "Loan purpose",
                loan_purpose_options,
                index=loan_purpose_options.index(purpose_default),
                key=k("loan_purpose"),
            )
        if purpose is None:
            pass
        elif purpose == "Other":
            purpose_other = st.text_input(
                "Specify loan purpose",
                value=purpose_other_default,
                key=k("loan_purpose_other"),
            )
            values["loan_purpose"] = (
                purpose_other.strip() if purpose_other.strip() else "Other"
            )
        else:
            values["loan_purpose"] = purpose

    with c14:
        collateral = st.selectbox(
            "Collateral",
            collateral_options,
            index=collateral_options.index(collateral_default),
            key=k("loan_collateral"),
        )
        if collateral == "Other":
            collateral_other = st.text_input(
                "Specify collateral",
                value=collateral_other_default,
                key=k("loan_collateral_other"),
            )
            values["collateral"] = (
                collateral_other.strip() if collateral_other.strip() else "Other"
            )
        else:
            values["collateral"] = collateral

    # ---- repayment record ----
    st.markdown("**Repayment record**")
    # returning applicant: prefilled from the loan they just paid off (still editable)
    dh = returning["history"] if returning else d
    has_prev = _yes_no_select(
        "Has a previous loan history?", k("has_previous_loan"), _stored_flag(dh, "has_previous_loan")
    )
    values["has_previous_loan"] = has_prev
    # nothing more is asked (or stored) unless the answer is Yes
    values.update(
        prev_loan_status=None,
        prev_lender="",
        prev_loan_amount=0.0,
        prev_late_payments=0,
        prev_missed_payments=0,
        prev_outstanding_balance=0.0,
    )
    if has_prev == 1:
        r1, r2 = st.columns(2)
        status_default = dh.get("prev_loan_status")
        values["prev_loan_status"] = r1.selectbox(
            "Previous loan status",
            PREV_LOAN_STATUSES,
            index=PREV_LOAN_STATUSES.index(status_default) if status_default in PREV_LOAN_STATUSES else None,
            key=k("prev_status"),
            placeholder="Select previous loan status",
        )
        values["prev_lender"] = r2.text_input(
            "Previous lender",
            value=dh.get("prev_lender") or "",
            key=k("prev_lender"),
        )
        r3, r4 = st.columns(2)
        values["prev_loan_amount"] = money_input(
            "Previous loan amount",
            k("prev_amount"),
            _default_positive(dh, "prev_loan_amount"),
            container=r3,
        )
        values["prev_outstanding_balance"] = money_input(
            "Outstanding balance",
            k("prev_balance"),
            _default_num(dh, "prev_outstanding_balance", float) if dh else None,
            container=r4,
        )
        r5, r6 = st.columns(2)
        values["prev_late_payments"] = r5.number_input(
            "Number of late payments",
            min_value=0,
            max_value=1000,
            value=_default_num(dh, "prev_late_payments", int) if dh else None,
            step=1,
            key=k("prev_late"),
        )
        values["prev_missed_payments"] = r6.number_input(
            "Number of missed payments",
            min_value=0,
            max_value=1000,
            value=_default_num(dh, "prev_missed_payments", int) if dh else None,
            step=1,
            key=k("prev_missed"),
        )

    # ---- documents ----
    st.markdown("**Documents**")
    u1, u2 = st.columns(2)
    reuse_id_path = source.get("government_id_path") if source else None
    reuse_id = bool(reuse_id_path and store.read_upload(reuse_id_path) is not None)
    with u1:
        if reuse_id:  # returning applicant: the ID already on file is reused
            gov_id = None
            _show_document(None, reuse_id_path)
            st.caption("Government ID on file, reused for this application.")
        else:
            gov_id = st.file_uploader(
                "Government ID",
                type=IMAGE_TYPES,
                key=k("gov_id"),
            )
            _show_document(gov_id, d.get("government_id_path"))
    with u2:
        proof = st.file_uploader(
            "Proof of income",
            type=IMAGE_TYPES + ["pdf"],
            key=k("proof"),
        )
        _show_document(proof, d.get("proof_of_income_path"))
    values["government_id_file"] = gov_id
    values["proof_of_income_file"] = proof
    values["_has_government_id"] = bool(gov_id or reuse_id or d.get("government_id_path"))
    if source is not None:
        values["source_applicant_id"] = source["id"]
        values["_reuse_government_id_path"] = reuse_id_path if reuse_id else None
    values["_has_proof_of_income"] = bool(proof or d.get("proof_of_income_path"))

    return values


def missing_fields(values: dict, strict: bool = True) -> list:
    """Names of required fields that are still empty or invalid.

    strict=True  is the New applicant rule: everything is required, including
                 address, contact information and both documents.
    strict=False is used when editing: only the fields the assessment needs.
    """

    def blank(v):
        return v is None or (isinstance(v, str) and not v.strip())

    missing = []
    if blank(values.get("full_name")):
        missing.append("Full name")
    if values.get("age") is None:
        missing.append("Age")

    contact = (values.get("contact_number") or "").strip()
    email = (values.get("email") or "").strip()
    if strict and blank(values.get("address")):
        missing.append("Address")
    if contact and not (contact.isdigit() and len(contact) == CONTACT_DIGITS):
        missing.append(f"Contact number (must be {CONTACT_DIGITS} digits)")
    elif strict and not contact:
        missing.append("Contact number")
    if email and not EMAIL_RE.match(email):
        missing.append("Email (not a valid address)")
    elif strict and not email:
        missing.append("Email")

    if values.get("is_employed") is None:
        missing.append("Employed? (Yes / No)")
    elif values["is_employed"] == 1 and not (values.get("employment_income") or 0) > 0:
        missing.append("Monthly income from employment")
    if values.get("is_business_owner") is None:
        missing.append("Business owner? (Yes / No)")
    elif values["is_business_owner"] == 1 and not (values.get("business_income") or 0) > 0:
        missing.append("Monthly income from business")

    required_numbers = [
        ("monthly_expenses", "Monthly expenses"),
        ("existing_loans", "Existing loans"),
        ("savings_assets", "Savings / assets"),
        ("loan_amount_requested", "Loan amount requested"),
        ("interest_rate", "Interest rate"),
    ]
    if strict:
        required_numbers.append(("credit_card_balance", "Credit card balance"))
    for field, label in required_numbers:
        if values.get(field) is None:
            missing.append(label)

    term_unit = values.get("loan_term_unit")
    if term_unit not in term_util.UNITS:
        missing.append("Loan term (Weeks or Months)")
    elif values.get("loan_term_value") is None:
        missing.append(f"Number of {term_unit} for the loan term")
    else:
        problem = term_util.range_problem(values["loan_term_value"], term_unit)
        if problem:
            missing.append(problem)

    if strict and values.get("has_previous_loan") is None:
        missing.append("Has a previous loan history? (Yes / No)")
    elif values.get("has_previous_loan") == 1:
        if not values.get("prev_loan_status"):
            missing.append("Previous loan status")
        if blank(values.get("prev_lender")):
            missing.append("Previous lender")
        for field, label in (
            ("prev_loan_amount", "Previous loan amount"),
            ("prev_outstanding_balance", "Outstanding balance"),
            ("prev_late_payments", "Number of late payments"),
            ("prev_missed_payments", "Number of missed payments"),
        ):
            if values.get(field) is None:
                missing.append(label)

    if values.get("loan_purpose") == "Other":
        missing.append("Loan purpose (specify)")
    if values.get("collateral") == "Other":
        missing.append("Collateral (specify)")

    for label, file_key, has_key in (
        ("Government ID", "government_id_file", "_has_government_id"),
        ("Proof of income", "proof_of_income_file", "_has_proof_of_income"),
    ):
        uploaded = values.get(file_key)
        if uploaded is not None and uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
            missing.append(f"{label} (file is over {MAX_UPLOAD_MB} MB)")
        elif strict and not values.get(has_key):
            missing.append(label)
    return missing


def _build_record(values: dict, base: dict | None = None) -> dict:
    """Turn form values into an applicant record (derived fields filled in)."""
    record = dict(base or {})
    for column in store.APPLICANT_COLUMNS:
        if column in values:
            record[column] = values[column]
    for field in ("full_name", "address", "contact_number", "email"):
        record[field] = (record.get(field) or "").strip()
    employed = int(values.get("is_employed") or 0)
    business = int(values.get("is_business_owner") or 0)
    record["is_employed"] = employed
    record["is_business_owner"] = business
    record["employment_income"] = float(values.get("employment_income") or 0.0) if employed else 0.0
    record["business_income"] = float(values.get("business_income") or 0.0) if business else 0.0
    record["monthly_income"] = (
        record["employment_income"]
        + record["business_income"]
        + float(values.get("other_income") or 0.0)
    )
    record["employment"] = model.derive_employment_label(employed, business)
    prev = int(values.get("has_previous_loan") or 0)
    record["has_previous_loan"] = prev
    if prev:
        record["prev_lender"] = (values.get("prev_lender") or "").strip()
        for field in ("prev_loan_amount", "prev_outstanding_balance"):
            record[field] = float(values.get(field) or 0.0)
        for field in ("prev_late_payments", "prev_missed_payments"):
            record[field] = int(values.get(field) or 0)
    else:  # no history: store neutral values
        record.update(
            prev_loan_status=None,
            prev_lender="",
            prev_loan_amount=0.0,
            prev_late_payments=0,
            prev_missed_payments=0,
            prev_outstanding_balance=0.0,
        )
    if record.get("credit_card_balance") is None:
        record["credit_card_balance"] = 0.0
    return record


def _attach_documents(record: dict, values: dict, new_paths: list, old_paths: list):
    """Save any newly uploaded files and point the record at them."""
    for kind, file_key, path_key in (
        ("government_id", "government_id_file", "government_id_path"),
        ("proof_of_income", "proof_of_income_file", "proof_of_income_path"),
    ):
        uploaded = values.get(file_key)
        if uploaded is not None:
            if record.get(path_key):
                old_paths.append(record[path_key])
            record[path_key] = store.save_upload(uploaded, kind)
            new_paths.append(record[path_key])


def _assess(record: dict, co_borrower: dict | None = None):
    """Run the model on a record and store the result on it. With a
    co-borrower the two are scored together as one household
    (model.combine_borrowers); only `record` gets the result stored here, the
    caller gives the co-borrower the same one.
    Returns (label, probability), or (None, None) when no usable model."""
    label, proba, reason = model.assess(record, co_borrower)
    record["_prediction_reason"] = reason  # shown on screen, not saved
    if label is None:
        record["prediction"] = None
        record["prediction_probability"] = None
        return None, None
    record["prediction"] = label
    record["prediction_probability"] = round(proba, 4)
    return label, proba


JOINT_LOAN_FIELDS = (
    "loan_amount_requested",
    "loan_term_value",
    "loan_term_unit",
    "loan_term_months",
    "interest_rate",
    "loan_purpose",
)
# what a co-borrower copies from the first borrower
JOINT_FOLLOW_FIELDS = JOINT_LOAN_FIELDS + ("prediction", "prediction_probability")


def _loan_terms_of(record: dict) -> dict:
    return {f: record.get(f) for f in JOINT_LOAN_FIELDS}


def _follow_primary(co_record: dict, primary: dict) -> dict:
    """The co-borrower is on the same loan: same amount, term, rate, purpose
    and the same decision (status) as the first borrower. Collateral and
    personal details stay their own."""
    return {**co_record, **{f: primary.get(f) for f in JOINT_FOLLOW_FIELDS}}


SHARED_LOAN_LABELS = {
    "Loan amount requested",
    "Loan term",
    "Interest rate",
    "Loan purpose (specify)",
}


def _no_model_note() -> str:
    if model.model_is_stale():
        return (
            "The saved model was trained before the form changed. "
            "The administrator needs to retrain it, then you can re-score."
        )
    return (
        "No model has been trained yet. Ask the administrator to train one "
        "before assessing."
    )


# ------------------------------------------------------------------ #
# Tab: New applicants
# ------------------------------------------------------------------ #
def _clear_new_applicant_fields():
    """Reset the New applicant form after a successful save by moving both
    forms on to a new widget generation."""
    for prefix in ("nf", "cf"):
        st.session_state[f"{prefix}_upgen"] = st.session_state.get(f"{prefix}_upgen", 0) + 1


def _save_application(values, has_co, co_values, done_flag):
    """Score and save the primary borrower (and co-borrower) from the form
    values, then jump to Applicant records. Used by New and Returning applicants."""
    new_paths, old_paths = [], []
    try:
        primary = _build_record(values)
        primary["user_id"] = _current_user_id()
        primary["credit_verified"] = 1
        _attach_documents(primary, values, new_paths, old_paths)
        reuse_id = values.get("_reuse_government_id_path")
        if reuse_id and not primary.get("government_id_path"):
            # returning applicant: the ID on file is copied, not shared
            copied = store.copy_upload(reuse_id, "government_id")
            if copied is None:
                raise ValueError("The government ID on file could not be found.")
            primary["government_id_path"] = copied
            new_paths.append(copied)
        co_record = None
        if has_co == 1:
            co_values.update(_loan_terms_of(values))
            co_record = _build_record(co_values)
            co_record["user_id"] = _current_user_id()
            co_record["credit_verified"] = 1
            _attach_documents(co_record, co_values, new_paths, old_paths)
        # a joint loan is scored on both borrowers together
        _assess(primary, co_record)
        score_note = primary.get("_prediction_reason")
        if co_record is not None:
            co_record = _follow_primary(co_record, primary)  # same loan, same status
            primary, co_record = store.add_joint_applicants(primary, co_record)
        else:
            primary = store.add_applicant(primary)
    except Exception as e:
        for path in new_paths:
            store.delete_upload(path)
        ui_styles.t_error(
            "Could not save applicant to the database. "
            f"Start XAMPP MySQL and import database.sql. ({e})"
        )
        return

    people = [primary] + ([co_record] if co_record else [])
    labels = [person.get("prediction") for person in people]
    if None in labels:
        st.session_state["applicants_flash"] = (
            "warning",
            "Saved applicant #"
            + ", #".join(str(person["id"]) for person in people)
            + ", but no usable model yet. "
            + _no_model_note(),
        )
    else:
        lines = []
        for person, role in zip(people, ("Applicant", "Co-borrower")):
            lines.append(
                f"{role} #{person['id']} {person['full_name']}: "
                f"{person['prediction']} "
                f"({person['prediction_probability']:.0%} confidence)."
                + (f" {score_note}" if score_note and role == "Applicant" else "")
            )
        if co_record:
            lines.append(
                "Scored on both borrowers' combined income, expenses, savings and "
                "debts, using the weaker repayment history of the two."
            )
        if all(lbl == "Accepted" for lbl in labels):
            kind = "success"
        elif all(lbl == "Rejected" for lbl in labels):
            kind = "error"
        else:
            kind = "warning"
        st.session_state["applicants_flash"] = (kind, "  \n".join(lines))
    st.session_state[done_flag] = True
    # go to Applicant records with the new rows highlighted
    st.session_state["highlight_ids"] = [person["id"] for person in people]
    st.session_state["active_tab"] = "Applicant records"
    st.session_state.pop("applicants_filter_sig", None)
    st.rerun()


def _co_borrower_and_submit(
    values, *, has_co_key, verified_key, assess_key, co_prefix, done_flag
):
    """The co-borrower question, the co-borrower form, the verification tick and
    the Assess button. Shared by New applicants and Returning applicants."""
    st.markdown("**Co-borrower**")
    has_co = _yes_no_select(
        "Does the applicant have a co-borrower?", has_co_key, None
    )
    co_values = None
    if has_co == 1:
        st.divider()
        st.markdown("### Co-borrower details")
        co_values = applicant_form_fields(
            co_prefix,
            lock_loan=_loan_terms_of(values),
        )

    missing = missing_fields(values)
    if has_co is None:
        missing.append("Co-borrower (Yes / No)")
    elif has_co == 1:
        # the loan details come from the first borrower (already checked above)
        missing += [
            f"Co-borrower: {m}"
            for m in missing_fields(co_values)
            if m not in SHARED_LOAN_LABELS
        ]

    st.divider()
    btn_col, chk_col = st.columns([1, 4])
    verified = chk_col.checkbox(
        "Credit investigation done. I have verified all the data, "
        "including the credit card balance.",
        key=verified_key,
    )
    assess = btn_col.button(
        "Assess",
        type="primary",
        key=assess_key,
        disabled=bool(missing) or not verified,
    )
    if missing:
        st.caption("Assess unlocks when everything is filled in.")
    elif not verified:
        st.caption("Tick the box once the data and credit card balance are verified.")

    if assess:
        _save_application(values, has_co, co_values, done_flag)


def render_new_applicants_tab():
    st.subheader("New applicant")

    # Clear widgets before they are created (Streamlit requirement)
    if st.session_state.pop("clear_new_applicant", False):
        _clear_new_applicant_fields()

    flash = st.session_state.pop("new_applicant_flash", None)
    if flash:
        kind, msg = flash
        if kind == "success":
            ui_styles.t_success(msg)
        elif kind == "error":
            ui_styles.t_error(msg)
        else:
            ui_styles.t_warning(msg)

    # Not wrapped in st.form so conditional boxes can appear immediately
    values = applicant_form_fields("nf", offer_recommended=True)

    form_gen = st.session_state.get("nf_upgen", 0)
    _co_borrower_and_submit(
        values,
        has_co_key=f"nf_has_co_{form_gen}",
        verified_key=f"nf_verified_{form_gen}",
        assess_key="assess_new_applicant",
        co_prefix="cf",
        done_flag="clear_new_applicant",
    )


# ------------------------------------------------------------------ #
# Tab: Returning applicants (applied again after fully paying a loan)
# ------------------------------------------------------------------ #
def render_returning_applicants_tab():
    st.subheader("Returning applicant")

    # after a save: move that person's forms on to fresh widgets (before they exist)
    if st.session_state.pop("clear_returning_applicant", False):
        sid = st.session_state.pop("returning_active_id", None)
        for prefix in (f"rf{sid}", f"rcf{sid}"):
            st.session_state[f"{prefix}_upgen"] = st.session_state.get(f"{prefix}_upgen", 0) + 1
        st.session_state.pop("returning_search", None)

    records = store.load_applicants(_current_user_id())
    schedules = repay.load_schedules([r["id"] for r in records])
    candidates = {
        c["record"]["id"]: c
        for c in returning_util.returning_candidates(records, schedules)
    }
    if not candidates:
        st.info(
            "No returning applicants yet. Someone shows up here once every "
            "installment of their loan has been paid."
        )
        return

    query = st.text_input(
        "Search returning applicants",
        key="returning_search",
        placeholder="Search by name or ID",
        label_visibility="collapsed",
    )
    q = (query or "").strip().lower().lstrip("#")
    shown = [
        c for c in candidates.values()
        if not q
        or q in str(c["record"]["id"])
        or q in str(c["record"].get("full_name", "")).lower()
    ]
    if not shown:
        st.info("No returning applicants match your search.")
        return
    frame = pd.DataFrame(
        [
            {
                "ID": str(c["record"]["id"]),
                "Name": c["record"]["full_name"],
                "Previous loan": f"₱{float(c['loan'].get('loan_amount_requested') or 0):,.2f}",
                "Term": term_util.format_record_term(c["loan"]),
                "Paid off on": c["paid_off_on"].strftime("%b %d, %Y") if c["paid_off_on"] else "—",
                "Late payments": c["history"]["prev_late_payments"],
            }
            for c in shown
        ]
    )
    event = st.dataframe(
        frame,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        # keyed by who is listed, so a ticked row never points at someone else
        key=f"returning_table_{abs(hash(tuple(c['record']['id'] for c in shown)))}",
    )
    rows = event.selection.rows if event is not None else []
    if not rows:
        st.caption("Tick an applicant to apply again for them.")
        return
    picked = int(frame.iloc[rows[0]]["ID"])
    st.divider()
    candidate = candidates[picked]
    st.session_state["returning_active_id"] = picked
    st.markdown(f"### {candidate['record']['full_name']}")

    history = candidate["history"]
    st.caption(
        f"Previous loan: ₱{history['prev_loan_amount']:,.2f} · "
        f"{term_util.format_record_term(candidate['loan'])} · fully paid · "
        f"{history['prev_late_payments']} late payment"
        f"{'' if history['prev_late_payments'] == 1 else 's'}"
    )

    prefix = f"rf{picked}"
    values = applicant_form_fields(prefix, offer_recommended=True, returning=candidate)
    gen = st.session_state.get(f"{prefix}_upgen", 0)
    _co_borrower_and_submit(
        values,
        has_co_key=f"{prefix}_has_co_{gen}",
        verified_key=f"{prefix}_verified_{gen}",
        assess_key=f"assess_{prefix}",
        co_prefix=f"rcf{picked}",
        done_flag="clear_returning_applicant",
    )


# ------------------------------------------------------------------ #
# Tab: Applicant records
# ------------------------------------------------------------------ #
PAGE_SIZE_OPTIONS = [10, 25, 50, 100]

# Applicant records: a fixed page size with previous / next arrows.
APPLICANTS_PAGE_SIZE = 100
# Shown beside the name of a borrower who has a co-borrower (and beside the co-borrower's).
CO_BORROWER_MARK = "‣"  # ‣


def _page_arrows(state_key: str, page: int, pages: int, key_prefix: str):
    """Previous / next arrows with "Page X of Y" - the same pager the admin
    panel uses for its user list. The page number is kept in
    st.session_state[state_key]."""
    prev_col, mid_col, next_col, _ = st.columns([1, 2.2, 1, 3], vertical_alignment="center")
    if prev_col.button(
        ":material/arrow_back:", key=f"{key_prefix}_prev", disabled=page <= 1, help="Previous page"
    ):
        st.session_state[state_key] = page - 1
        st.rerun()
    mid_col.caption(f"Page {page} of {pages}")
    if next_col.button(
        ":material/arrow_forward:", key=f"{key_prefix}_next", disabled=page >= pages, help="Next page"
    ):
        st.session_state[state_key] = page + 1
        st.rerun()


def _names_with_co_borrower_mark(rows: list[dict]) -> list[str]:
    """Each applicant's name, with a mark after it when the loan has a co-borrower
    (both the first borrower and the co-borrower carry it)."""
    return [
        f"{r.get('full_name') or ''} {CO_BORROWER_MARK}" if r.get("co_borrower_id") else (r.get("full_name") or "")
        for r in rows
    ]

APPLICANT_COLUMN_LABELS = {
    "id": "ID",
    "full_name": "Full name",
    "age": "Age",
    "gender": "Gender",
    "civil_status": "Civil status",
    "address": "Address",
    "contact_number": "Contact number",
    "email": "Email",
    "monthly_income": "Monthly income",
    "employment": "Employment",
    "is_employed": "Employed",
    "employment_income": "Employment income",
    "is_business_owner": "Business owner",
    "business_income": "Business income",
    "monthly_expenses": "Monthly expenses",
    "existing_loans": "Existing loans",
    "savings_assets": "Savings / assets",
    "loan_amount_requested": "Loan amount requested",
    "credit_card_balance": "Credit card balance",
    "loan_term": "Loan term",
    "loan_term_value": "Loan term (number)",
    "loan_term_unit": "Loan term unit",
    "loan_term_months": "Loan term (in months)",
    "interest_rate": "Interest rate (%)",
    "loan_purpose": "Loan purpose",
    "collateral": "Collateral",
    "credit_verified": "Credit investigation done",
    "has_previous_loan": "Previous loan history",
    "prev_loan_status": "Previous loan status",
    "prev_lender": "Previous lender",
    "prev_loan_amount": "Previous loan amount",
    "prev_late_payments": "Late payments",
    "prev_missed_payments": "Missed payments",
    "prev_outstanding_balance": "Outstanding balance",
    "borrower_role": "Borrower role",
    "co_borrower": "Co-borrower",
    "source_applicant_id": "Repeat loan of applicant ID",
    "prediction": "Status",
    "prediction_probability": "Confidence",
    "submitted_at": "Submitted at",
}


def _delete_applicants(ids):
    try:
        for applicant_id in ids:
            store.delete_applicant(int(applicant_id))
        st.session_state["applicants_flash"] = (
            "success",
            f"Deleted {ui_styles.plural(len(ids), 'applicant')}.",
        )
    except Exception as e:
        st.session_state["applicants_flash"] = (
            "error",
            f"Could not delete the selected applicants. ({e})",
        )
    st.rerun()


PERIOD_OPTIONS = ["All applicants", "Today", "This week", "This month"]

def _submitted_datetime(record):
    raw = record.get("submitted_at")
    if isinstance(raw, datetime):
        return raw
    try:
        return datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None


def _in_period(record, period: str) -> bool:
    if period == "All applicants":
        return True
    submitted = _submitted_datetime(record)
    if submitted is None:
        return False
    today = datetime.now().date()
    day = submitted.date()
    if period == "Today":
        return day == today
    if period == "This week":  # Monday through Sunday
        week_start = today - timedelta(days=today.weekday())
        return week_start <= day <= week_start + timedelta(days=6)
    if period == "This month":
        return (day.year, day.month) == (today.year, today.month)
    return True


def _matches_search(record, query: str) -> bool:
    query = query.strip().lower()
    if query.startswith("#") and query[1:].isdigit():  # "#12" means applicant ID 12
        return str(record.get("id", "")) == query[1:]
    query = query.lstrip("#")
    if not query:
        return True
    haystack = [
        str(record.get("id", "")),
        str(record.get("full_name", "")),
        str(_display_prediction(record.get("prediction"))),
        str(record.get("loan_purpose", "")),
        str(record.get("employment", "")),
        str(record.get("collateral", "")),
        str(record.get("address", "")),
        str(record.get("contact_number", "")),
        str(record.get("email", "")),
        term_util.format_record_term(record),
    ]
    return any(query in h.lower() for h in haystack)


def _filter_applicants(records, query: str, period: str):
    return [
        r for r in records if _in_period(r, period) and _matches_search(r, query)
    ]


MONEY_FIELDS = {
    "monthly_income",
    "employment_income",
    "business_income",
    "monthly_expenses",
    "existing_loans",
    "savings_assets",
    "loan_amount_requested",
    "credit_card_balance",
    "prev_loan_amount",
    "prev_outstanding_balance",
}
YES_NO_FIELDS = {"is_employed", "is_business_owner", "credit_verified", "has_previous_loan"}
WIDE_FIELDS = {"address"}

DETAIL_LABELS = {
    "monthly_income": "Total monthly income",
    "employment_income": "Income from employment",
    "business_income": "Income from business",
    "is_employed": "Employed",
    "is_business_owner": "Business owner",
}

DETAIL_SECTIONS = [
    ("Personal", ["full_name", "age", "gender", "civil_status", "address"]),
    ("Contact information", ["contact_number", "email"]),
    (
        "Employment & income",
        [
            "is_employed",
            "employment_income",
            "is_business_owner",
            "business_income",
            "monthly_income",
        ],
    ),
    (
        "Finances",
        ["monthly_expenses", "existing_loans", "savings_assets", "credit_card_balance"],
    ),
    (
        "Loan request",
        [
            "loan_amount_requested",
            "loan_term",
            "interest_rate",
            "loan_purpose",
            "collateral",
        ],
    ),
    (
        "Repayment record",
        [
            "has_previous_loan",
            "prev_loan_status",
            "prev_lender",
            "prev_loan_amount",
            "prev_late_payments",
            "prev_missed_payments",
            "prev_outstanding_balance",
        ],
    ),
    ("Verification", ["credit_verified"]),
]


def _detail_value(field, value, record=None):
    if field == "loan_term":
        return term_util.format_record_term(record) or "—"
    if field in YES_NO_FIELDS:
        return model.flag_to_yes_no(value) or "—"
    if value is None or (isinstance(value, float) and math.isnan(value)) or value == "":
        return "—"
    try:
        if field in MONEY_FIELDS:
            f = float(value)
            return f"₱{f:,.0f}" if f == int(f) else f"₱{f:,.2f}"
        if field == "interest_rate":
            return f"{float(value):g}%"
    except (TypeError, ValueError):
        pass
    if field == "submitted_at":
        return str(value).replace("T", " ")[:16]
    return str(value)


def _partner_of(record: dict, records: list):
    """The other borrower on a joint application, if there is one."""
    partner_id = record.get("co_borrower_id")
    if not partner_id:
        return None
    return next((r for r in records if r["id"] == partner_id), None)


def _render_stored_document(path, label, applicant_id):
    if not path:
        st.caption("No file uploaded.")
        return
    data = store.read_upload(path)
    if data is None:
        st.caption("The saved file could not be found.")
    elif path.lower().endswith(".pdf"):
        st.download_button(
            f"Download {label.lower()} (PDF)",
            data,
            file_name=path.rsplit("/", 1)[-1],
            mime="application/pdf",
            key=f"download_{applicant_id}_{label}",
        )
    else:
        st.image(data, width=320)


DETAIL_CSS = """
<style>
.dv-head { display:flex; align-items:center; justify-content:space-between; gap:1rem;
  padding:1.1rem 1.25rem; border-radius:16px; background:linear-gradient(135deg,#04572d,#067a41);
  margin-bottom:1rem; flex-wrap:wrap; }
.dv-name { color:#fff !important; font-size:1.35rem; font-weight:800; letter-spacing:-0.01em; line-height:1.25; }
.dv-meta { color:#cfe9da !important; font-size:0.82rem; margin-top:0.2rem; }
.dv-pill { display:inline-block; padding:0.3rem 0.85rem; border-radius:999px; font-size:0.82rem;
  font-weight:700; background:#fff; }
.dv-pill.ok { color:#067a41 !important; } .dv-pill.no { color:#b42318 !important; } .dv-pill.na { color:#475467 !important; }
.dv-conf { color:#cfe9da !important; font-size:0.78rem; margin-top:0.35rem; text-align:right; }
.dv-stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(130px,1fr)); gap:0.6rem; margin-bottom:1rem; }
.dv-stat { background:#eef7f1; border-radius:12px; padding:0.65rem 0.9rem; }
.dv-stat b { display:block; color:#04572d !important; font-size:1.05rem; font-weight:800; }
.dv-stat span { color:#66726b !important; font-size:0.72rem; font-weight:600; text-transform:uppercase; letter-spacing:0.06em; }
.dv-joint { background:#fff; border:1px dashed #17a355; color:#04572d !important; border-radius:12px;
  padding:0.5rem 0.9rem; margin-bottom:1rem; font-size:0.86rem; }
.dv-card { border:1px solid #e7e4e4; border-radius:14px; padding:0.9rem 1.1rem 1rem; margin-bottom:0.8rem; background:#fff; }
.dv-title { color:#067a41 !important; font-size:0.74rem; font-weight:800; letter-spacing:0.1em;
  text-transform:uppercase; margin-bottom:0.65rem; padding-bottom:0.45rem; border-bottom:1px solid #eef0ee; }
.dv-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:0.8rem 1.4rem; }
.dv-item.wide { grid-column:1 / -1; }
.dv-label { color:#66726b !important; font-size:0.72rem; font-weight:600; margin-bottom:0.1rem; }
.dv-value { color:#11201a !important; font-size:0.94rem; font-weight:600; word-break:break-word; }
</style>
"""


def _dv_card(title, items):
    cells = "".join(
        f'<div class="dv-item{" wide" if wide else ""}">'
        f'<div class="dv-label">{html.escape(label)}</div>'
        f'<div class="dv-value">{html.escape(value)}</div></div>'
        for label, value, wide in items
    )
    return (
        f'<div class="dv-card"><div class="dv-title">{html.escape(title)}</div>'
        f'<div class="dv-grid">{cells}</div></div>'
    )


@st.dialog("Applicant details", width="large")
def _view_applicant_dialog(record: dict, partner: dict | None = None):
    status = _display_prediction(record.get("prediction"))
    pill = {"Accepted": "ok", "Rejected": "no"}.get(status, "na")
    proba = record.get("prediction_probability")
    confidence = (
        f'<div class="dv-conf">{float(proba):.0%} confidence</div>'
        if proba not in (None, "")
        else ""
    )
    submitted = _detail_value("submitted_at", record.get("submitted_at"))
    parts = [
        DETAIL_CSS,
        '<div class="dv-head"><div>'
        f'<div class="dv-name">{html.escape(str(record.get("full_name", "")))}</div>'
        f'<div class="dv-meta">Applicant #{record.get("id")} · submitted {html.escape(submitted)}</div>'
        '</div><div>'
        f'<span class="dv-pill {pill}">{html.escape(status)}</span>{confidence}</div></div>',
        '<div class="dv-stats">'
        + "".join(
            f'<div class="dv-stat"><b>{html.escape(_detail_value(f, record.get(f), record))}</b><span>{label}</span></div>'
            for f, label in (
                ("loan_amount_requested", "Loan amount"),
                ("loan_term", "Term"),
                ("interest_rate", "Interest"),
                ("monthly_income", "Monthly income"),
            )
        )
        + "</div>",
    ]

    if record.get("co_borrower_id"):
        other = (
            f"{partner['full_name']} (#{partner['id']})"
            if partner
            else f"#{record['co_borrower_id']}"
        )
        role = "Co-borrower" if record.get("borrower_role") == "Co-borrower" else "Primary borrower"
        parts.append(
            f'<div class="dv-joint"><b>{role}</b> on a joint application with {html.escape(other)}</div>'
        )

    if record.get("source_applicant_id"):
        parts.append(
            '<div class="dv-joint"><b>Returning applicant</b> '
            f'(repeat loan of applicant #{record["source_applicant_id"]})</div>'
        )

    for title, fields in DETAIL_SECTIONS:
        if title == "Repayment record" and not record.get("has_previous_loan"):
            fields = fields[:1]  # no previous loan: only show that answer
        items = [
            (
                DETAIL_LABELS.get(f, APPLICANT_COLUMN_LABELS.get(f, f)),
                _detail_value(f, record.get(f), record),
                f in WIDE_FIELDS,
            )
            for f in fields
        ]
        parts.append(_dv_card(title, items))
    st.markdown("".join(parts), unsafe_allow_html=True)

    st.markdown('<div class="dv-title" style="margin-top:0.4rem">Documents</div>', unsafe_allow_html=True)
    d1, d2 = st.columns(2)
    with d1:
        st.caption("Government ID")
        _render_stored_document(
            record.get("government_id_path"), "Government ID", record.get("id")
        )
    with d2:
        st.caption("Proof of income")
        _render_stored_document(
            record.get("proof_of_income_path"), "Proof of income", record.get("id")
        )


def _reset_edit_state(applicant_id):
    """Start the edit form from the saved values again (forgets anything typed
    in an earlier, unsaved edit of this applicant)."""
    key = f"edit_{applicant_id}_upgen"
    st.session_state[key] = st.session_state.get(key, 0) + 1


@st.dialog("Edit applicant", width="large")
def _edit_applicant_dialog(record: dict, partner: dict | None = None):
    prefix = f"edit_{record['id']}"
    is_co_borrower = record.get("borrower_role") == "Co-borrower" and partner is not None

    if partner is not None:
        st.caption(f"Joint application with {partner['full_name']} (#{partner['id']}).")
    values = applicant_form_fields(
        prefix,
        defaults=record,
        lock_loan=_loan_terms_of(partner) if is_co_borrower else None,
    )

    save_col, cancel_col, _ = st.columns([1.6, 1, 2])
    save = save_col.button(
        "Save & re-assess", type="primary", key=f"{prefix}_save"
    )
    if cancel_col.button("Cancel", key=f"{prefix}_cancel"):
        st.rerun()

    if not save:
        return

    missing = missing_fields(values, strict=False)
    if missing:
        ui_styles.t_warning("Please complete: " + ", ".join(missing) + ".")
        return

    updated = _build_record(values, base=record)
    previous = _display_prediction(record.get("prediction"))
    new_paths, old_paths = [], []
    notes = []
    try:
        _attach_documents(updated, values, new_paths, old_paths)
        if is_co_borrower:
            # the joint loan is scored again on both borrowers together, and
            # the first borrower's saved decision follows the new result
            first = dict(partner)
            label, proba = _assess(first, updated)
            updated["_prediction_reason"] = first.get("_prediction_reason")
            updated = _follow_primary(updated, first)
            store.update_applicant(updated)
            store.update_applicant(first)
            notes.append(
                f"First borrower #{partner['id']} {partner['full_name']} was re-assessed "
                "on both borrowers' combined finances and has the same status: "
                f"{_display_prediction(first.get('prediction'))}."
            )
        else:
            label, proba = _assess(updated, partner)
            store.update_applicant(updated)
            if partner is not None:
                # the co-borrower follows: loan details + status (not collateral)
                partner_updated = _follow_primary(partner, updated)
                store.update_applicant(partner_updated)
                notes.append(
                    f"Co-borrower #{partner['id']} {partner['full_name']} was updated "
                    "with the same loan details and status: "
                    f"{_display_prediction(partner_updated.get('prediction'))}. "
                    "The result is based on both borrowers' combined finances."
                )
    except Exception as e:
        for path in new_paths:
            store.delete_upload(path)
        ui_styles.t_error(f"Could not update applicant. ({e})")
        return
    for path in old_paths:
        store.delete_upload(path)

    extra = ("  \n" + "  \n".join(notes)) if notes else ""
    if label is None:
        st.session_state["applicants_flash"] = (
            "warning",
            f"Applicant #{record['id']} updated, but the status was cleared. "
            + _no_model_note()
            + extra,
        )
    else:
        changed = (
            f" Status changed from {previous} to {label}."
            if previous not in ("—", label)
            else ""
        )
        st.session_state["applicants_flash"] = (
            "success",
            f"Applicant #{record['id']} updated and re-assessed: "
            f"{label} ({proba:.0%} confidence).{changed}"
            + (f" {updated.get('_prediction_reason')}" if updated.get("_prediction_reason") else "")
            + extra,
        )
    st.rerun()


def _rescore_all_applicants(records):
    """Re-assess every applicant with the current model. A joint loan is scored on both
    borrowers together, and the co-borrower follows the first borrower's result."""
    by_id = {r["id"]: r for r in records}
    followers = []
    for r in records:
        partner = by_id.get(r.get("co_borrower_id"))
        if r.get("borrower_role") == "Co-borrower" and partner is not None:
            followers.append((r, partner))
            continue
        label, proba, _reason = model.assess(r, partner)
        if label is not None:
            r["prediction"] = label
            r["prediction_probability"] = round(proba, 4)
            store.update_applicant(r)
    for r, partner in followers:
        r.update(
            prediction=partner.get("prediction"),
            prediction_probability=partner.get("prediction_probability"),
        )
        store.update_applicant(r)


def _applicant_action_bar(records, selected_ids):
    """One row under the table: view / edit / re-score on the left, delete on the right."""
    st.markdown(DANGER_CSS, unsafe_allow_html=True)
    one = len(selected_ids) == 1
    with st.container(border=True, key="applicant_actions"):
        v, e, r, _, ds, da = st.columns([1.35, 1.1, 1.0, 0.5, 1.45, 1.45], vertical_alignment="center")
        if v.button("View full details", key="view_selected_applicant", disabled=not one, width="stretch"):
            target = next((x for x in records if x["id"] == selected_ids[0]), None)
            if target is not None:
                _view_applicant_dialog(target, _partner_of(target, records))
        if e.button("Edit selected", key="edit_selected_applicant", disabled=not one, width="stretch"):
            target = next((x for x in records if x["id"] == selected_ids[0]), None)
            if target is not None:
                _reset_edit_state(target["id"])
                _edit_applicant_dialog(target, _partner_of(target, records))
        if model.load_model() is not None and r.button(
            "Re-score all", key="rescore_all_applicants", width="stretch",
            help="Assess everyone again with the current model",
        ):
            _rescore_all_applicants(records)
            st.session_state["applicants_flash"] = ("success", "All applicants re-scored with the current model.")
            st.rerun()
        with ds, st.container(key="danger_delete_selected"):
            if st.button(
                f"Delete selected ({len(selected_ids)})",
                key="delete_selected_applicants",
                disabled=not selected_ids,
                width="stretch",
            ):
                _delete_applicants(selected_ids)
        with da, st.container(key="danger_all_applicants"):
            if st.button("Delete all applicants", key="ask_delete_all_applicants", width="stretch"):
                st.session_state["confirm_delete_all_applicants"] = True
                st.rerun()

    if st.session_state.get("confirm_delete_all_applicants"):
        st.warning(
            f"Delete all {ui_styles.plural(len(records), 'applicant record')}? "
            "This cannot be undone."
        )
        yes_col, no_col, _ = st.columns([1.2, 1, 3])
        if yes_col.button("Yes, delete all", type="primary", key="yes_delete_all_applicants"):
            try:
                n = store.delete_all_applicants(_current_user_id())
                st.session_state["applicants_flash"] = (
                    "success",
                    f"Deleted all applicants ({ui_styles.plural(n, 'record')}).",
                )
            except Exception as e:
                st.session_state["applicants_flash"] = ("error", f"Could not delete applicants. ({e})")
            st.session_state.pop("confirm_delete_all_applicants", None)
            st.rerun()
        if no_col.button("Cancel", key="cancel_delete_all_applicants"):
            st.session_state.pop("confirm_delete_all_applicants", None)
            st.rerun()


def _xlsx_bytes(headers, rows, sheet_name="Sheet1") -> bytes:
    """Minimal .xlsx writer using only the standard library (no openpyxl needed)."""
    import io
    import zipfile
    from xml.sax.saxutils import escape

    def col_letter(i):
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    def cell(ref, v, bold=False):
        st_attr = ' s="1"' if bold else ""
        if v is None or (isinstance(v, float) and v != v):
            return f'<c r="{ref}"{st_attr}/>'
        if isinstance(v, bool):
            v = "Yes" if v else "No"
        if isinstance(v, (int, float)):
            return f'<c r="{ref}"{st_attr}><v>{v}</v></c>'
        return f'<c r="{ref}"{st_attr} t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'

    table = [list(headers)] + [list(r) for r in rows]
    widths = [
        min(max(max(len(str(r[i])) if r[i] is not None else 0 for r in table) + 2, 10), 40)
        for i in range(len(headers))
    ]
    cols = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)
    )
    body = "".join(
        f'<row r="{ri + 1}">'
        + "".join(cell(f"{col_letter(ci)}{ri + 1}", v, bold=(ri == 0)) for ci, v in enumerate(row))
        + "</row>"
        for ri, row in enumerate(table)
    )
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    sheet = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{ns}"><cols>{cols}</cols><sheetData>{body}</sheetData></worksheet>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{ns}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs></styleSheet>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/styles.xml", styles)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


EXPORT_SKIP = {
    "government_id_path",
    "proof_of_income_path",
    "user_id",
    "co_borrower_id",
    "loan_term_months",  # the file shows the term as number + unit instead
}


def _applicants_excel(records, all_records=None) -> bytes:
    """Every stored field of every applicant as an .xlsx file (not just the
    columns shown in the on-screen table)."""
    all_records = all_records if all_records is not None else records
    cols = ["id"] + [c for c in store.APPLICANT_COLUMNS if c not in EXPORT_SKIP]
    extra = [c for c in ("submitted_at",) if any(c in r for r in records)]
    cols += [c for c in extra if c not in cols]
    flags = ("is_employed", "is_business_owner", "credit_verified", "has_previous_loan")

    headers, rows = [], []
    for c in cols:
        headers.append(APPLICANT_COLUMN_LABELS.get(c, c))
        if c == "borrower_role":
            headers.append(APPLICANT_COLUMN_LABELS["co_borrower"])

    for r in records:
        row = []
        for c in cols:
            v = r.get(c)
            if c == "loan_term_value":
                v = term_util.term_of(r)[0]
            elif c == "loan_term_unit":
                v = term_util.label_of(term_util.term_of(r)[1]) or ""
            elif c == "prediction":
                v = _display_prediction(v)
            elif c in flags:
                v = model.flag_to_yes_no(v) or ""
            elif c == "submitted_at" and v is not None:
                v = str(v)
            if hasattr(v, "item"):
                v = v.item()
            if isinstance(v, float) and v != v:
                v = None
            row.append(v)
            if c == "borrower_role":
                partner = _partner_of(r, all_records)
                row.append(partner["full_name"] if partner else "")
        rows.append(row)
    return _xlsx_bytes(headers, rows, "Applicant records")


def render_applicant_records_tab():
    st.subheader("Applicant records")

    flash = st.session_state.pop("applicants_flash", None)
    if flash:
        kind, msg = flash
        {"success": ui_styles.t_success, "warning": ui_styles.t_warning}.get(kind, ui_styles.t_error)(msg)

    records = store.load_applicants(_current_user_id())

    if not records:
        st.session_state.pop("confirm_delete_all_applicants", None)
        st.info("No applicants yet — assess one on the New Applicants tab.")
        return

    # ---- search bar + period filter ----
    search_col, period_col, dl_col = st.columns([3, 1.1, 1.9])
    query = search_col.text_input(
        "Search applicants",
        key="applicants_search",
        placeholder="Search by name, ID, status or purpose",
        label_visibility="collapsed",
    )
    period = period_col.selectbox(
        "Submitted",
        PERIOD_OPTIONS,
        key="applicants_period",
        label_visibility="collapsed",
    )
    filtered = _filter_applicants(records, query, period)

    if records:
        dl_col.download_button(
            "Download to Excel",
            data=_applicants_excel(records),
            file_name=f"applicant_records_{date.today():%Y%m%d}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            icon=":material/download:",
            key="download_applicants_xlsx",
        )

    # Newly assessed applicants (just redirected from New applicants): shown
    # first and highlighted so they are easy to spot.
    highlight_ids = set(st.session_state.get("highlight_ids") or [])
    if highlight_ids:
        filtered = [r for r in filtered if r["id"] in highlight_ids] + [
            r for r in filtered if r["id"] not in highlight_ids
        ]

    # go back to page 1 whenever the search or period changes
    filter_sig = (query.strip().lower(), period)
    if st.session_state.get("applicants_filter_sig") != filter_sig:
        st.session_state["applicants_filter_sig"] = filter_sig
        st.session_state["applicants_page"] = 1

    if not filtered:
        st.info("No applicants match your search / filter.")
        _applicant_action_bar(records, [])
        return

    # ---- pagination: previous / next arrows, a fixed number of rows per page ----
    total = len(filtered)
    pages = max(1, math.ceil(total / APPLICANTS_PAGE_SIZE))
    # keep the stored page valid after deletes or a new search
    page = min(max(int(st.session_state.get("applicants_page", 1)), 1), pages)
    st.session_state["applicants_page"] = page
    page_rows = filtered[(page - 1) * APPLICANTS_PAGE_SIZE : page * APPLICANTS_PAGE_SIZE]

    # ---- full table (all columns); tick rows on the left to view/edit/delete ----
    page_df = pd.DataFrame(page_rows)
    page_df["loan_term"] = [term_util.format_record_term(r) for r in page_rows]
    page_df["full_name"] = _names_with_co_borrower_mark(page_rows)
    if "prediction" in page_df.columns:
        page_df["prediction"] = page_df["prediction"].map(_display_prediction)
    # The table shows a short summary; everything else is under
    # "View full details" (and in the CSV download).
    page_df = page_df[[c for c in TABLE_COLS if c in page_df.columns]]

    # The table key depends on which applicants are on screen, so a ticked
    # row can never silently point at a different person after the search,
    # filter, page or data changes.
    table_key = f"applicants_table_{abs(hash(tuple(r['id'] for r in page_rows)))}"
    table_data = page_df
    if highlight_ids:
        def _highlight_new(row):
            css = (
                "background-color: #fef0c7; color: #101828; font-weight: 600"
                if row["id"] in highlight_ids
                else ""
            )
            return [css] * len(row)

        table_data = page_df.style.apply(_highlight_new, axis=1)
        st.caption("Highlighted rows: just added.")
    event = st.dataframe(
        table_data,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="multi-row",
        key=table_key,
        column_config={
            c: st.column_config.Column(APPLICANT_COLUMN_LABELS.get(c, c))
            for c in page_df.columns
        },
    )
    selected_rows = event.selection.rows if event is not None else []
    selected_ids = [int(page_df.iloc[i]["id"]) for i in selected_rows]

    if pages > 1:
        _page_arrows("applicants_page", page, pages, "applicants")

    _applicant_action_bar(records, selected_ids)
    has_joint = any(r.get("co_borrower_id") for r in filtered)
    st.caption(
        f"Total applicants: {total}"
        + (f"   {CO_BORROWER_MARK} has a co-borrower" if has_joint else "")
    )


# ------------------------------------------------------------------ #
# Admin: All applicants (every user's applicants in one list)
# ------------------------------------------------------------------ #
ALL_TABLE_COLS = [
    "id",
    "owner",
    "full_name",
    "age",
    "monthly_income",
    "loan_amount_requested",
    "loan_term",
    "prediction",
]
# Same columns, same order as the CSV the Model training tab imports.
TRAINING_EXPORT_COLS = [
    "full_name",
    "loan_status",
    "age",
    "gender",
    "civil_status",
    "address",
    "contact_number",
    "email",
    "is_employed",
    "employment_income",
    "is_business_owner",
    "business_income",
    "monthly_income",
    "monthly_expenses",
    "existing_loans",
    "savings_assets",
    "loan_amount_requested",
    "credit_card_balance",
    "loan_term_months",
    "loan_term_value",
    "loan_term_unit",
    "interest_rate",
    "loan_purpose",
    "collateral",
    "has_previous_loan",
    "prev_loan_status",
    "prev_lender",
    "prev_loan_amount",
    "prev_late_payments",
    "prev_missed_payments",
    "prev_outstanding_balance",
]
TRAINING_YES_NO_COLS = ("is_employed", "is_business_owner", "has_previous_loan")


def _training_frame(records) -> pd.DataFrame:
    """Applicants as a CSV in exactly the format the Model training tab imports
    (same columns, same order). Applicants without an Accepted / Rejected
    status cannot be used as labels, so they are left out."""
    rows = []
    for r in records:
        status = model.normalize_status(r.get("prediction"))
        if status not in ("Accepted", "Rejected"):
            continue
        row = {c: r.get(c) for c in TRAINING_EXPORT_COLS if c != "loan_status"}
        # the term as typed (number + unit); loan_term_months above is the same term in months
        row["loan_term_value"], row["loan_term_unit"] = term_util.term_of(r)
        for field in TRAINING_YES_NO_COLS:
            row[field] = model.flag_to_yes_no(r.get(field)) or ""
        row["loan_status"] = status
        rows.append(row)
    return pd.DataFrame(rows, columns=TRAINING_EXPORT_COLS)


def render_all_applicants_tab():
    """Admin panel: the applicants of every user account combined into one list."""
    import admin_store  # late import: admin_store is only needed on the admin page

    st.subheader("All applicants")

    owners = admin_store.username_map()
    records = store.load_applicants(None)
    for r in records:
        r["owner"] = owners.get(r.get("user_id"), "—")

    if not records:
        st.info("No applicants have been registered yet.")
        return

    search_col, period_col, _ = st.columns([3, 1.1, 1.9])
    query = search_col.text_input(
        "Search all applicants",
        key="all_applicants_search",
        placeholder="Search by name, ID, user, status or purpose",
        label_visibility="collapsed",
    )
    period = period_col.selectbox(
        "Submitted",
        PERIOD_OPTIONS,
        key="all_applicants_period",
        label_visibility="collapsed",
    )
    q = query.strip().lower().lstrip("#")
    filtered = [
        r
        for r in _filter_applicants(records, query, period)
    ]
    if q and not q.isdigit():  # also match the account that registered them
        extra = [
            r
            for r in records
            if _in_period(r, period)
            and q in str(r.get("owner", "")).lower()
            and r not in filtered
        ]
        filtered = sorted(filtered + extra, key=lambda r: r["id"])

    sig = (q, period)
    if st.session_state.get("all_applicants_sig") != sig:
        st.session_state["all_applicants_sig"] = sig
        st.session_state["all_applicants_page"] = 1

    training_df = _training_frame(filtered)
    dl_col, xl_col, info_col = st.columns([1.2, 1.5, 3.3])
    dl_col.download_button(
        "Download as CSV",
        training_df.to_csv(index=False).encode("utf-8") if not training_df.empty else b"",
        file_name="all_applicants_training.csv",
        mime="text/csv",
        disabled=training_df.empty,
        key="all_applicants_csv",
    )
    xl_col.download_button(
        "Download to Excel",
        data=_applicants_excel(filtered, all_records=records),
        file_name=f"all_applicants_{date.today():%Y%m%d}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        icon=":material/download:",
        key="download_all_applicants_xlsx",
        disabled=not filtered,
    )
    info_col.caption(f"Total applicants: {len(filtered)}")

    if not filtered:
        st.info("No applicants match your search / filter.")
        return

    total = len(filtered)
    page_size, page = total, 1
    if total > PAGE_SIZE_OPTIONS[0]:
        pc1, pc2, _ = st.columns([1, 1, 3])
        page_size = pc1.selectbox(
            "Rows per page", PAGE_SIZE_OPTIONS, key="all_applicants_page_size"
        )
        pages = max(1, math.ceil(total / page_size))
        if st.session_state.get("all_applicants_page", 1) > pages:
            st.session_state["all_applicants_page"] = pages
        page = pc2.number_input(
            f"Page (of {pages})", min_value=1, max_value=pages, step=1,
            key="all_applicants_page",
        )
    page = int(page)
    page_rows = filtered[(page - 1) * page_size : page * page_size]

    page_df = pd.DataFrame(page_rows)
    page_df["loan_term"] = [term_util.format_record_term(r) for r in page_rows]
    page_df["prediction"] = page_df["prediction"].map(_display_prediction)
    page_df = page_df[[c for c in ALL_TABLE_COLS if c in page_df.columns]]
    labels = {**APPLICANT_COLUMN_LABELS, "owner": "User"}

    event = st.dataframe(
        page_df,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key=f"all_applicants_table_{abs(hash(tuple(r['id'] for r in page_rows)))}",
        column_config={c: st.column_config.Column(labels.get(c, c)) for c in page_df.columns},
    )
    selected = [int(page_df.iloc[i]["id"]) for i in (event.selection.rows if event else [])]

    if st.button(
        "View full details",
        key="all_applicants_view",
        disabled=len(selected) != 1,
    ):
        target = next((r for r in records if r["id"] == selected[0]), None)
        if target is not None:
            _view_applicant_dialog(target, _partner_of(target, records))


# ------------------------------------------------------------------ #
# Tab: Dashboard
# ------------------------------------------------------------------ #
def render_dashboard_tab(user_id=None, heading="Dashboard"):
    """The designed dashboard lives in dashboard_view.py. In the user panel it
    shows that user's own applicants; the admin panel passes the user being
    inspected."""
    dashboard_view.render(user_id, heading)


# ------------------------------------------------------------------ #
# Tab: Model training — CSV upload only
# ------------------------------------------------------------------ #
def _missing_training_columns(columns) -> list:
    """Columns a training CSV still needs. The two Yes/No employment columns
    can be left out when the old single `employment` column is there. The
    previous-loan columns are optional: a CSV without them still imports, and
    those applicants simply count as having no previous loan."""
    columns = set(columns)
    required = (set(model.FEATURE_SCHEMA) - set(model.HISTORY_FIELDS)) | {
        "loan_status",
        "full_name",
    }
    missing = required - columns
    if "employment" in columns:
        missing -= model.BINARY_FIELDS
    return sorted(missing)


def _prepare_training_rows(df_upload) -> list:
    """CSV rows ready to store: blanks become None, the status is normalised,
    and is_employed / is_business_owner are filled in (from the old
    `employment` column if need be)."""
    rows = df_upload.astype(object).where(df_upload.notna(), None).to_dict("records")
    for row in rows:
        if "loan_status" in row:
            row["loan_status"] = model.normalize_status(row["loan_status"])
        for field in model.BINARY_FIELDS:
            row[field] = model.flag_to_yes_no(model.record_flag(row, field))
    return rows


def _render_model_metrics(meta: dict):
    """Confusion matrix, precision, recall and F1 of the current model, as
    saved by model.train_model. A model trained before these were added only
    has an accuracy figure, so nothing is shown for it until it is retrained."""
    matrix = meta.get("confusion_matrix")
    if not matrix:
        return
    labels = meta.get("target_options") or model.TARGET_OPTIONS
    measured_on = (
        "the held-out test records"
        if meta.get("used_test_split")
        else "the training data itself (too few records to hold any back)"
    )
    st.markdown(
        f"**How well it does** - measured on {measured_on} "
        f"({int(meta.get('n_test', 0)):,} records)"
    )
    st.caption(
        "Confusion matrix: each row is the real result, each column is what "
        "the model predicted."
    )
    st.dataframe(
        pd.DataFrame(
            matrix,
            index=[f"Actual {label}" for label in labels],
            columns=[f"Predicted {label}" for label in labels],
        ),
        width="stretch",
    )
    scores = pd.DataFrame(
        {
            "Precision": meta.get("precision", {}),
            "Recall": meta.get("recall", {}),
            "F1-score": meta.get("f1", {}),
        }
    ).round(3)
    st.dataframe(scores, width="stretch")
    if meta.get("n_with_history") is not None:
        st.caption(
            f"The training data holds {int(meta['n_with_history']):,} applicants with a "
            f"previous loan, {int(meta.get('n_severe_history', 0)):,} of them with an "
            "overdue or defaulted loan or 2+ missed payments. The model learns how "
            "to weigh repayment history only from examples like these."
        )


def render_model_training_tab():
    st.subheader("Model training")
    st.markdown(
        f"**Total training data:** {len(store.load_training_data()):,}"
    )

    sub_upload, sub_train = st.tabs(["Upload CSV", "Train model"])

    with sub_upload:
        st.caption(
            "Upload a CSV of past applicants with their result (Accepted or Rejected). "
            "A ready-made file is included: data/historical_training_data.csv."
        )

        # The uploader key changes whenever the file is removed, which is
        # how Streamlit lets us clear a file_uploader from code.
        uploader_gen = st.session_state.get("training_csv_gen", 0)
        upload = st.file_uploader(
            "Upload CSV", type="csv", key=f"training_csv_{uploader_gen}"
        )
        if upload is not None:
            if st.button("Remove uploaded CSV", key="remove_uploaded_csv"):
                st.session_state["training_csv_gen"] = uploader_gen + 1
                st.rerun()
            try:
                df_upload = pd.read_csv(upload, dtype={"contact_number": str})
                missing = _missing_training_columns(df_upload.columns)
                if missing:
                    ui_styles.t_error(f"CSV is missing columns: {', '.join(sorted(missing))}")
                else:
                    st.markdown("**Preview of uploaded CSV**")
                    st.dataframe(df_upload, width="stretch", hide_index=True)
                    if st.button("Import CSV rows", type="primary"):
                        rows = _prepare_training_rows(df_upload)
                        n = store.add_training_records_bulk(rows)
                        ui_styles.t_success(f"Imported {ui_styles.plural(n, 'training record')}.")
                        st.rerun()
            except Exception as e:
                ui_styles.t_error(f"Couldn't read that CSV: {e}")

        training_flash = st.session_state.pop("training_flash", None)
        if training_flash:
            ui_styles.t_success(training_flash)

        training = store.load_training_data()
        st.divider()
        st.markdown("**Imported training data**")
        if training:
            df_t = pd.DataFrame(training)
            if "loan_status" in df_t.columns:
                df_t["loan_status"] = df_t["loan_status"].map(
                    lambda v: model.normalize_status(v) or v
                )
            # Delete-all sits ABOVE the (long) table so it is always visible
            if not st.session_state.get("confirm_clear_training"):
                st.markdown(DANGER_CSS, unsafe_allow_html=True)
                with st.container(key="danger_all_training"):
                    if st.button(
                        "Delete all training records",
                        key="ask_clear_training",
                    ):
                        st.session_state["confirm_clear_training"] = True
                        st.rerun()
            else:
                st.warning(
                    f"Delete all {ui_styles.plural(len(training), 'imported training record')}? "
                    "This cannot be undone. Your trained model is not affected."
                )
                y_col, n_col, _ = st.columns([1.6, 1, 3])
                if y_col.button(
                    "Yes, delete all", type="primary", key="yes_clear_training"
                ):
                    n = store.clear_training_data()
                    st.session_state.pop("confirm_clear_training", None)
                    st.session_state["training_flash"] = (
                        f"Deleted all training records ({ui_styles.plural(n, 'record')})."
                    )
                    st.rerun()
                if n_col.button("Cancel", key="cancel_clear_training"):
                    st.session_state.pop("confirm_clear_training", None)
                    st.rerun()

            # Tick rows on the left, then "Delete selected" (same as Applicant records).
            # The key depends on which records exist, so a tick can never point at
            # a different record after the data changes.
            table_key = f"training_table_{abs(hash(tuple(r['id'] for r in training)))}"
            event = st.dataframe(
                df_t,
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="multi-row",
                key=table_key,
            )
            selected_rows = event.selection.rows if event is not None else []
            selected_ids = [int(df_t.iloc[i]["id"]) for i in selected_rows]
            if st.button(
                f"Delete selected ({len(selected_ids)})",
                key="delete_selected_training",
                disabled=not selected_ids,
            ):
                n = store.delete_training_records(selected_ids)
                st.session_state["training_flash"] = f"Deleted {ui_styles.plural(n, 'training record')}."
                st.rerun()
        else:
            st.session_state.pop("confirm_clear_training", None)
            st.info("No training data imported yet.")

    with sub_train:
        training = store.load_training_data()
        labeled = [
            r for r in training
            if model.normalize_status(r.get("loan_status")) in model.TARGET_OPTIONS
        ]
        accepted = sum(
            1 for r in labeled
            if model.normalize_status(r["loan_status"]) == "Accepted"
        )
        rejected = len(labeled) - accepted

        c1, c2 = st.columns(2)
        c1.metric("Labeled records", len(labeled))
        c2.metric("Accepted / Rejected", f"{accepted} / {rejected}")

        st.markdown("**Random Forest settings**")
        n_estimators = st.slider(
            "n_estimators (number of trees in the forest)",
            min_value=10,
            max_value=500,
            value=100,
            step=10,
        )
        use_max_depth = st.checkbox("Limit tree depth (helps avoid overfitting)")
        max_depth = None
        if use_max_depth:
            max_depth = st.slider("max_depth", min_value=1, max_value=30, value=6)

        if st.button("Train Random Forest", type="primary"):
            try:
                meta = model.train_model(n_estimators=n_estimators, max_depth=max_depth)
                ui_styles.t_success(
                    f"Trained {meta['n_estimators']} trees on {meta['n_samples']} records — "
                    f"accuracy {meta['accuracy']:.0%}"
                    + (f", OOB score {meta['oob_score']:.0%}." if meta.get("oob_score") else ".")
                )
                st.rerun()
            except model.TrainingError as e:
                ui_styles.t_error(str(e))

        meta = store.load_model_meta()
        if meta:
            st.divider()
            st.markdown("**Current model**")
            st.json(
                {
                    "n_estimators": meta["n_estimators"],
                    "max_depth": meta["max_depth"],
                    "trained_at": meta["trained_at"],
                    "n_samples": meta["n_samples"],
                    "accuracy": meta["accuracy"],
                    "oob_score": meta["oob_score"],
                },
                expanded=False,
            )
            _render_model_metrics(meta)


# ------------------------------------------------------------------ #
# Tab: Messages (talk to the admin)
# ------------------------------------------------------------------ #
def render_messages_tab():
    chat_ui.delete_control(_current_user_id(), viewer="user")
    st.subheader("Messages")
    chat_ui.render_chat(_current_user_id(), viewer="user", other_name="Admin", show_delete=False)


# ------------------------------------------------------------------ #
# Entry point called from user_app.py
# ------------------------------------------------------------------ #
def render():
    uid = _current_user_id()
    active = st.session_state.get("active_tab")
    # no badge while the conversation is open: it is being read right now
    # the background heartbeat keeps this number fresh; no query on every click
    unread = st.session_state.get("unread_seen")
    if unread is None:
        unread = messages.unread_for_user(uid)
    if active == "Messages":
        unread = 0  # no badge while the conversation is open
        st.session_state["unread_seen"] = 0
    active = render_sidebar_nav(badges={"Messages": unread})
    if active != "Applicant records":
        st.session_state.pop("highlight_ids", None)

    if active == "New applicants":
        render_new_applicants_tab()
    elif active == "Returning applicants":
        render_returning_applicants_tab()
    elif active == "Applicant records":
        render_applicant_records_tab()
    elif active == "Repayment":
        repayment_tab.render_repayment_tab()
    elif active == "Dashboard":
        render_dashboard_tab()
    elif active == "Messages":
        render_messages_tab()

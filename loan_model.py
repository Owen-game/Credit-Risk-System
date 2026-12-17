"""
loan_model.py
-------------
Everything Random-Forest related for the loan applicant feature:

- the applicant field schema (personal / financial / loan details)
- fixed category -> number encodings, so training and prediction always
  line up
- training a sklearn RandomForestClassifier with a chosen n_estimators
- saving/loading the model (joblib) + its metadata (JSON, via loan_store)
- per-tree inspection for the "Tree viewer" tab: text rules and a
  plotted diagram for any single tree ("Root 1", "Root 2", ...) in the
  forest

NOTE ON THE TARGET LABEL
-------------------------
A Random Forest is a supervised model — it needs a known outcome to
learn from. The feature list you gave doesn't include one, so this
adds a single extra field used ONLY on the "Model training" tab:

    loan_status: "Accepted" | "Rejected"

That's the thing the model is trained to predict for brand-new
applicants.
"""

import math
import os
from datetime import datetime

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split

import loan_store as store

# ------------------------------------------------------------------ #
# Feature schema
# ------------------------------------------------------------------ #
# Order matters: this exact order is used for every encoded vector,
# both when training and when scoring a new applicant.
# "employment" (one dropdown) was replaced by two independent Yes/No answers:
# is the applicant employed? / does the applicant own a business?
# monthly_income is the TOTAL of employment income + business income.
PERSONAL_FIELDS = [
    "age",
    "gender",
    "civil_status",
    "monthly_income",
    "is_employed",
    "is_business_owner",
]
BINARY_FIELDS = {"is_employed", "is_business_owner"}  # stored/encoded as 0 / 1
FINANCIAL_FIELDS = [
    "monthly_expenses",
    "existing_loans",
    "savings_assets",
    "loan_amount_requested",
    "credit_card_balance",
]
LOAN_FIELDS = ["loan_term_months", "interest_rate", "loan_purpose", "collateral"]
# The applicant's previous-loan record. These were collected by the form and
# stored in the training data, but were never given to the model, so it could
# not weigh them. They are added at the END so the first 15 columns keep their
# old positions. With no previous loan all five are 0.
HISTORY_FIELDS = [
    "has_previous_loan",
    "prev_loan_status",
    "prev_late_payments",
    "prev_missed_payments",
    "prev_outstanding_balance",
]

FEATURE_SCHEMA = PERSONAL_FIELDS + FINANCIAL_FIELDS + LOAN_FIELDS + HISTORY_FIELDS


# Fixed dropdown options AND the encoding order (index in the list is
# the numeric code fed to the model) — keep this stable once you've
# started training, or old training data will be mis-encoded.
# (Gender no longer offers "Other" in the form. An old record or training row
# that still says "Other" is encoded as 2 by encode_value, exactly as before,
# so the saved model and the training data keep working unchanged.)
CATEGORICAL_OPTIONS = {
    "gender": ["Male", "Female"],
    "civil_status": ["Single", "Married", "Widowed", "Separated", "Divorced"],
    "loan_purpose": [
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
    ],
    "collateral": [
        "None",
        "Real Estate",
        "Vehicle",
        "Cash / Savings Deposit",
        "Investment / Securities",
        "Equipment & Machinery",
        "Business Assets",
        "Valuables / Personal Property",
        "Other",
    ],
}

# Previous-loan status, in order of rising risk. 0 means "no previous loan".
CATEGORICAL_OPTIONS["prev_loan_status"] = [
    "None",
    "Fully paid",
    "Currently paying",
    "Restructured",
    "Overdue",
    "Defaulted",
]

TARGET_FIELD = "loan_status"
TARGET_OPTIONS = ["Rejected", "Accepted"]  # index 0 / 1 -> also class order

# Display aliases used in Tree viewer / Random Forest vote panel.


def normalize_status(value):
    """Map legacy 'Approved' labels to 'Accepted'."""
    if value == "Approved":
        return "Accepted"
    return value


# ------------------------------------------------------------------ #
# Employment / income helpers
# ------------------------------------------------------------------ #
def yes_no_to_flag(value):
    """'Yes'/'No'/1/0/True/False -> 1 or 0. None if it can't be told."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return 1 if value > 0 else 0
    text = str(value).strip().lower()
    if text in {"yes", "y", "true", "1"}:
        return 1
    if text in {"no", "n", "false", "0"}:
        return 0
    return None


def flag_to_yes_no(value):
    flag = yes_no_to_flag(value)
    return None if flag is None else ("Yes" if flag else "No")


def derive_flags_from_employment(employment) -> tuple:
    """Old-style employment text -> (is_employed, is_business_owner).

    Used for older records / CSVs that only have the single `employment`
    column ("Employed (Full-time)", "Freelancer", "Retired", ...).
    """
    text = str(employment or "").strip().lower()
    if text.startswith("employed") and "business" in text:
        return 1, 1
    if text.startswith("employed"):
        return 1, 0
    if "business" in text or "self" in text or "freelanc" in text:
        return 0, 1
    return 0, 0  # unemployed, retired, blank, anything else


def derive_employment_label(is_employed, is_business_owner) -> str:
    """Readable summary stored in the `employment` column."""
    emp, biz = bool(yes_no_to_flag(is_employed)), bool(yes_no_to_flag(is_business_owner))
    if emp and biz:
        return "Employed & Business Owner"
    if emp:
        return "Employed"
    if biz:
        return "Business Owner"
    return "Unemployed"


def record_flag(record: dict, field: str) -> int:
    """Value (0/1) of is_employed / is_business_owner for a record, falling
    back to the old `employment` text when the flag itself is missing."""
    flag = yes_no_to_flag(record.get(field))
    if flag is not None:
        return flag
    emp, biz = derive_flags_from_employment(record.get("employment"))
    return emp if field == "is_employed" else biz


# Recommended loan amount = this share of the applicant's monthly income
# (e.g. 25,000 income -> 20,000 recommended).
RECOMMENDED_LOAN_RATIO = 0.8


def recommended_loan_amount(monthly_income):
    """Suggested loan amount for a monthly income, rounded to a clean figure.
    Returns None when there is no income to base it on."""
    try:
        income = float(monthly_income)
    except (TypeError, ValueError):
        return None
    if income <= 0 or math.isnan(income):
        return None
    raw = income * RECOMMENDED_LOAN_RATIO
    step = 1000 if raw >= 5000 else 100
    return float(max(step, round(raw / step) * step))


# ------------------------------------------------------------------ #
# Encoding
# ------------------------------------------------------------------ #
def encode_value(field: str, value):
    # A blank collateral cell means "no collateral" - the same thing the form
    # sends as "None". Before, blank training rows were encoded as "Other"
    # while the live form's "None" was encoded as 0, a value the model never
    # saw in training.
    if field == "collateral" and (
        value is None
        or (isinstance(value, float) and math.isnan(value))
        or str(value).strip() == ""
    ):
        value = "None"
    if field in CATEGORICAL_OPTIONS:
        options = CATEGORICAL_OPTIONS[field]
        try:
            return float(options.index(value))
        except ValueError:
            # Custom "Other — …" text (or any unseen label) maps to Other
            if "Other" in options:
                return float(options.index("Other"))
            return float(len(options))
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _history_values(record: dict) -> dict:
    """The five previous-loan features for one record. Training rows say
    "Yes"/"No" and the live app stores 1/0; both work. No previous loan (or a
    missing answer) gives zeros, which is also what the training data holds."""
    zeros = {f: 0.0 for f in HISTORY_FIELDS}
    if not (yes_no_to_flag(record.get("has_previous_loan")) or 0):
        return zeros

    def number(field):
        try:
            value = float(record.get(field) or 0)
        except (TypeError, ValueError):
            return 0.0
        return 0.0 if math.isnan(value) else value

    options = CATEGORICAL_OPTIONS["prev_loan_status"]
    status = record.get("prev_loan_status")
    return {
        "has_previous_loan": 1.0,
        "prev_loan_status": float(options.index(status)) if status in options else 0.0,
        "prev_late_payments": number("prev_late_payments"),
        "prev_missed_payments": number("prev_missed_payments"),
        "prev_outstanding_balance": number("prev_outstanding_balance"),
    }


def encode_record(record: dict):
    history = _history_values(record)
    vector = []
    for f in FEATURE_SCHEMA:
        if f in history:
            vector.append(history[f])
        elif f in BINARY_FIELDS:
            vector.append(float(record_flag(record, f)))
        else:
            vector.append(encode_value(f, record.get(f)))
    return vector


def encode_target(record: dict):
    value = normalize_status(record.get(TARGET_FIELD))
    if value in TARGET_OPTIONS:
        return TARGET_OPTIONS.index(value)
    return None


# ------------------------------------------------------------------ #
# Training
# ------------------------------------------------------------------ #
class TrainingError(Exception):
    pass


def build_training_matrix():
    records = store.load_training_data()
    X, y, used = [], [], []
    for rec in records:
        label = encode_target(rec)
        if label is None:
            continue
        X.append(encode_record(rec))
        y.append(label)
        used.append(rec.get("id"))
    return np.array(X, dtype=float), np.array(y, dtype=int), used


def train_model(n_estimators: int, max_depth=None, random_state: int = 42):
    """Train a RandomForestClassifier on all labeled training data.

    Returns the metadata dict that was also saved to model_meta.json.
    Raises TrainingError with a human-readable message if there isn't
    enough / varied enough data yet.
    """
    X, y, used_ids = build_training_matrix()

    if len(X) < 6:
        raise TrainingError(
            f"Only {len(X)} labeled training record{"" if len(X) == 1 else "s"} found. Add at least "
            "6 (ideally 30+, with both Accepted and Rejected examples) via "
            "CSV upload on the Model training tab first."
        )
    if len(set(y.tolist())) < 2:
        raise TrainingError(
            "All training records currently have the same loan_status. "
            "Add examples of BOTH 'Accepted' and 'Rejected' outcomes so "
            "the model has something to learn to tell apart."
        )

    # Hold out a test split when there's enough data to make that
    # meaningful; otherwise just report training-set accuracy.
    can_split = len(X) >= 10 and min(np.bincount(y)) >= 2
    if can_split:
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=random_state, stratify=y
        )
    else:
        X_train, y_train = X, y
        X_test, y_test = X, y  # best we can do with a tiny dataset

    clf = RandomForestClassifier(
        n_estimators=int(n_estimators),
        max_depth=int(max_depth) if max_depth else None,
        random_state=random_state,
        bootstrap=True,
        oob_score=len(X_train) >= 10,
    )
    clf.fit(X_train, y_train)

    accuracy = float(clf.score(X_test, y_test))
    y_pred = clf.predict(X_test)
    cm = confusion_matrix(y_test, y_pred, labels=[0, 1])
    precision, recall, f1, _ = precision_recall_fscore_support(
        y_test, y_pred, labels=[0, 1], zero_division=0
    )
    oob_score = float(clf.oob_score_) if hasattr(clf, "oob_score_") else None

    importances = {
        feat: float(imp)
        for feat, imp in zip(FEATURE_SCHEMA, clf.feature_importances_)
    }

    store._ensure_data_dir()
    joblib.dump(clf, store.MODEL_FILE)

    accepted_count = int(y.sum())
    # How much repayment history the training data contains.
    has_i = FEATURE_SCHEMA.index("has_previous_loan")
    status_i = FEATURE_SCHEMA.index("prev_loan_status")
    missed_i = FEATURE_SCHEMA.index("prev_missed_payments")
    status_options = CATEGORICAL_OPTIONS["prev_loan_status"]
    severe = (X[:, status_i] >= status_options.index("Overdue")) | (X[:, missed_i] >= 2)
    meta = {
        "n_estimators": int(n_estimators),
        "max_depth": int(max_depth) if max_depth else None,
        "trained_at": datetime.now().isoformat(timespec="seconds"),
        "n_samples": int(len(X)),
        "n_accepted": accepted_count,
        "n_approved": accepted_count,  # kept for older meta.json files
        "n_rejected": int(len(X) - accepted_count),
        "used_test_split": bool(can_split),
        "accuracy": accuracy,
        "oob_score": oob_score,
        # Measured on the held-out test split (or on the training data itself
        # when there are too few rows to split - see used_test_split).
        "n_test": int(len(y_test)),
        "confusion_matrix": cm.tolist(),  # rows = actual, columns = predicted, in target_options order
        "precision": {l: float(v) for l, v in zip(TARGET_OPTIONS, precision)},
        "recall": {l: float(v) for l, v in zip(TARGET_OPTIONS, recall)},
        "f1": {l: float(v) for l, v in zip(TARGET_OPTIONS, f1)},
        "n_with_history": int(X[:, has_i].sum()),
        "n_severe_history": int(severe.sum()),  # Overdue / Defaulted, or 2+ missed payments
        "feature_schema": FEATURE_SCHEMA,
        "feature_importances": importances,
        "categorical_options": CATEGORICAL_OPTIONS,
        "target_options": TARGET_OPTIONS,
    }
    store.save_model_meta(meta)
    return meta


def model_is_stale() -> bool:
    """True if a saved model exists but was trained on an older field layout
    (e.g. before is_employed / is_business_owner replaced `employment`)."""
    if not os.path.exists(store.MODEL_FILE):
        return False
    meta = store.load_model_meta()
    return meta is not None and meta.get("feature_schema") != FEATURE_SCHEMA


_model_cache = {"stamp": None, "clf": None}


def _stamp():
    """Changes whenever the model file or its meta file is rewritten."""
    stamp = []
    for path in (store.MODEL_FILE, getattr(store, "MODEL_META_FILE", None)):
        try:
            stamp.append(os.path.getmtime(path) if path else None)
        except OSError:
            stamp.append(None)
    return tuple(stamp)


def load_model():
    """The trained forest. It is loaded from disk only when the files change
    (not on every click - unpickling 50 trees each time made the app slow)."""
    if not os.path.exists(store.MODEL_FILE):
        return None
    stamp = _stamp()
    if _model_cache["stamp"] == stamp:
        return _model_cache["clf"]
    clf = None
    if not model_is_stale():
        try:
            clf = joblib.load(store.MODEL_FILE)
        except Exception:
            clf = None
    _model_cache.update(stamp=stamp, clf=clf)
    return clf


def predict(record: dict):
    """Return (label, probability_of_that_label) or (None, None) if no
    model has been trained yet."""
    clf = load_model()
    if clf is None:
        return None, None
    vec = np.array([encode_record(record)], dtype=float)
    pred_class = int(clf.predict(vec)[0])
    proba = clf.predict_proba(vec)[0]
    label = TARGET_OPTIONS[pred_class]
    return label, float(proba[pred_class])


# ------------------------------------------------------------------ #
# Rules on top of the forest
# ------------------------------------------------------------------ #
# The forest weighs the applicant's finances and previous-loan record together
# (see FEATURE_SCHEMA), so repayment history is judged by the model itself.
# There is one rule on top of it, for a case the training data cannot teach:
# an applicant with no job or business whose savings/assets alone can pay for
# the loan. assess() applies it to the model's answer.
#
# The rule can only turn a model "Rejected" into "Accepted", never the other
# way, and a bad previous-loan record (defaulted, overdue or any missed
# payment) switches it off.
#
# There used to be a second rule that accepted anyone with a good previous-loan
# record who could afford the loan. It was removed: on the held-out rows it
# changed 70 results, 64 of them wrongly (accuracy 96.3% -> 90.5%), and the
# model already counts good history.

RULE_CONFIDENCE = 0.75      # confidence shown for an Accepted decided by the rule
ASSET_COVER_RATIO = 1.25    # no income: savings must cover all the debt + 25% margin
BAD_HISTORY_STATUSES = {"Defaulted", "Overdue"}


def _num(record: dict, field: str) -> float:
    try:
        value = float(record.get(field) or 0)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if math.isnan(value) else value


def _peso(value: float) -> str:
    return f"\u20b1{value:,.0f}"


def has_income_source(record: dict) -> bool:
    """True when the applicant has a job or a business that brings in money."""
    working = record_flag(record, "is_employed") or record_flag(record, "is_business_owner")
    return bool(working) and _num(record, "monthly_income") > 0


def has_bad_previous_loan(record: dict) -> bool:
    """True when the previous loan (with this company or any other) is
    defaulted or overdue, or any payment on it was missed."""
    if not (yes_no_to_flag(record.get("has_previous_loan")) or 0):
        return False
    return (
        record.get("prev_loan_status") in BAD_HISTORY_STATUSES
        or _num(record, "prev_missed_payments") > 0
    )


def repayment_capacity(record: dict):
    """(resources, owed) over the loan term, or None if the term is unknown.

    owed       = the new loan with its interest + existing loans + credit card
    resources  = savings/assets + (income - expenses) for every month of the
                 term. With no job or business the income is 0, so living
                 expenses are paid out of the savings.
    """
    term = _num(record, "loan_term_months")
    if term <= 0:
        return None
    to_repay = _num(record, "loan_amount_requested") * (
        1 + _num(record, "interest_rate") / 100.0 * term / 12.0
    )
    owed = to_repay + _num(record, "existing_loans") + _num(record, "credit_card_balance")
    income = _num(record, "monthly_income") if has_income_source(record) else 0.0
    resources = _num(record, "savings_assets") + (income - _num(record, "monthly_expenses")) * term
    return resources, owed


# What two borrowers on the same loan add up to when they are scored together.
JOINT_SUMMED_FIELDS = (
    "monthly_income",
    "employment_income",
    "business_income",
    "monthly_expenses",
    "existing_loans",
    "savings_assets",
    "credit_card_balance",
)


def combine_borrowers(primary: dict, co_borrower: dict) -> dict:
    """One record that stands for two people paying the same loan together.

    The model was trained on one applicant per loan, so a joint loan is turned
    into a single household record that it can read:
      - income (job and business), expenses, savings/assets, existing loans and
        credit card balances are added up, so a second borrower's income and
        savings can cover a large loan - and their debts count against it;
      - employed / business owner is Yes if either borrower is;
      - collateral counts if either borrower pledges any;
      - the previous-loan record is the WEAKER of the two (the worst status,
        most late and missed payments, and both unpaid balances added), because
        the loan is only as safe as the person least likely to pay;
      - age, gender, civil status and the loan itself are the first borrower's.
    Neither stored record is changed.
    """
    joint = dict(primary)
    for field in JOINT_SUMMED_FIELDS:
        joint[field] = _num(primary, field) + _num(co_borrower, field)
    for field in BINARY_FIELDS:
        joint[field] = max(record_flag(primary, field), record_flag(co_borrower, field))
    if encode_value("collateral", primary.get("collateral")) == 0:
        joint["collateral"] = co_borrower.get("collateral")

    mine, theirs = _history_values(primary), _history_values(co_borrower)
    if mine["has_previous_loan"] or theirs["has_previous_loan"]:
        options = CATEGORICAL_OPTIONS["prev_loan_status"]
        code = int(max(mine["prev_loan_status"], theirs["prev_loan_status"]))
        weaker = co_borrower if theirs["prev_loan_status"] > mine["prev_loan_status"] else primary
        joint["has_previous_loan"] = 1
        joint["prev_loan_status"] = (
            options[code]
            if code
            else primary.get("prev_loan_status") or co_borrower.get("prev_loan_status")
        )
        joint["prev_late_payments"] = int(max(mine["prev_late_payments"], theirs["prev_late_payments"]))
        joint["prev_missed_payments"] = int(max(mine["prev_missed_payments"], theirs["prev_missed_payments"]))
        joint["prev_outstanding_balance"] = mine["prev_outstanding_balance"] + theirs["prev_outstanding_balance"]
        joint["prev_loan_amount"] = _num(primary, "prev_loan_amount") + _num(co_borrower, "prev_loan_amount")
        joint["prev_lender"] = weaker.get("prev_lender")
    return joint


def assess(record: dict, co_borrower: dict | None = None):
    """The model's answer plus the savings rule above.

    With a co_borrower the two people are scored together as one household
    (see combine_borrowers); without one, `record` is scored on its own.

    Returns (label, confidence, reason). `reason` is None unless a rule
    changed the answer; then it is a one-line explanation for the screen.
    Returns (None, None, None) when no model has been trained yet.
    """
    if co_borrower is not None:
        record = combine_borrowers(record, co_borrower)
    label, proba = predict(record)
    if label is None:
        return None, None, None
    if label != "Rejected":
        return label, proba, None

    capacity = repayment_capacity(record)
    if capacity is None or has_income_source(record) or has_bad_previous_loan(record):
        return label, proba, None
    resources, owed = capacity
    if resources < owed * ASSET_COVER_RATIO:
        return label, proba, None

    reason = (
        "Accepted by rule instead of the model's Rejected: no job or business "
        f"income, but savings/assets ({_peso(_num(record, 'savings_assets'))}) cover "
        "the loan, existing debts and living costs over the term with a safety margin."
    )
    return "Accepted", RULE_CONFIDENCE, reason


# ------------------------------------------------------------------ #
# Tree viewer helpers — ASCII diagram + Random Forest vote panel
# ------------------------------------------------------------------ #



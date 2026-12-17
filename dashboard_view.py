"""
dashboard_view.py
-----------------
The Dashboard tab: a one-screen picture of a user's lending book.

  banner        approved loan volume, loans running, share of money collected
  applicants    total / accepted / rejected / approval rate
  repayments    collected / outstanding / due in 7 days / loans overdue
  charts        decisions donut, applications per month, loan purposes,
                repayment health
  attention     overdue installments, payments due soon, recent applicants

User panel: the user's own applicants. Admin panel ("See dashboard"): the
user being inspected (loan_dashboard.render_dashboard_tab passes user_id).
Repayments are only counted for ACCEPTED borrowers, like the Repayment
management tab (a joint loan is counted once).
"""

import html
from collections import Counter
from datetime import date, datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st
from ui_styles import plural

import loan_model as model
import loan_store as store
import repayment_store as repay
from repayment_tab import eligible_borrowers

INK = "#11201a"
MUTED = "#66726b"
GREEN = "#22b765"   # bright green (accepted / fully paid)
RED = "#e5251b"
AMBER = "#e9a216"
BLUE = "#046b38"    # mid-dark green (on track / neutral highlights)
SLATE = "#a7afaa"
NAVY = "#04572d"    # deepest green (main numbers)

DASH_CSS = """
<style>
.dash-banner {
    background: #04572d;
    border-radius: 18px; padding: 24px 28px; margin: 0.25rem 0 1rem 0;
    display: flex; flex-wrap: wrap; gap: 18px 40px; align-items: center;
    justify-content: space-between;
}
.dash-banner .dash-banner-title { color: #ffffff !important; font-size: 1.2rem; font-weight: 700; }
.dash-banner .dash-banner-sub { color: #b9d9c6 !important; font-size: 0.85rem; margin-top: 2px; }
.dash-banner .dash-banner-stats { display: flex; flex-wrap: wrap; gap: 14px 44px; }
.dash-banner .dash-banner-label { color: #b9d9c6 !important; font-size: 0.7rem; font-weight: 600;
    letter-spacing: 0.08em; text-transform: uppercase; }
.dash-banner .dash-banner-value { color: #ffffff !important; font-size: 1.7rem; font-weight: 800; line-height: 1.25; }
.dash-section { color: #66726b !important; font-size: 0.74rem; font-weight: 700;
    letter-spacing: 0.1em; text-transform: uppercase; margin: 1.5rem 0 0.6rem 0; }
.dash-grid { display: grid; gap: 14px; margin: 0 0 0.4rem 0; grid-template-columns: repeat(4, minmax(0, 1fr)); }
@media (max-width: 900px) { .dash-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.dash-card { background: #ffffff; border: 1px solid #e0dddd; border-radius: 16px; padding: 18px 20px 16px 20px; }
.dash-card .dash-label { color: #66726b !important; font-size: 0.78rem; font-weight: 600;
    display: flex; align-items: center; gap: 8px; }
.dash-card .dash-label::before { content: ""; width: 8px; height: 8px; border-radius: 50%;
    background: var(--accent, #04572d); flex: 0 0 8px; }
.dash-card .dash-value { color: #11201a !important; font-size: 1.8rem; font-weight: 800;
    line-height: 1.2; margin-top: 8px; letter-spacing: -0.02em; }
.dash-card .dash-sub { color: #66726b !important; font-size: 0.8rem; margin-top: 2px; }
div[data-testid="stVerticalBlockBorderWrapper"]:has(.dash-panel-marker) {
    background: #ffffff; border: 1px solid #e0dddd !important; border-radius: 16px; padding: 8px 10px 4px 10px;
}
.dash-panel-title { color: #11201a !important; font-weight: 700; font-size: 1rem; }
.dash-panel-note { color: #66726b !important; font-size: 0.8rem; margin-bottom: 4px; }
.dash-row { display: flex; justify-content: space-between; align-items: center; gap: 12px;
    padding: 10px 2px; border-top: 1px solid #efecec; }
.dash-row:first-of-type { border-top: none; }
.dash-row .dash-row-main { color: #11201a !important; font-weight: 600; font-size: 0.9rem; }
.dash-row .dash-row-sub { color: #66726b !important; font-size: 0.78rem; }
.dash-row .dash-row-amount { color: #11201a !important; font-weight: 700; font-size: 0.92rem; text-align: right; }
.dash-row .dash-row-amount.late { color: #b42318 !important; }
.dash-pill { display: inline-block; border-radius: 999px; padding: 2px 11px; font-size: 0.74rem; font-weight: 700; }
.dash-pill.ok { background: #86e63f; color: #0a3d1d !important; }
.dash-pill.bad { background: #e5251b; color: #ffffff !important; }
.dash-pill.na { background: #ebe8e8; color: #4a5650 !important; }
.dash-empty { color: #66726b !important; font-size: 0.88rem; padding: 14px 2px; }
.dash-empty.good { color: #067a41 !important; }
</style>
"""


# ------------------------------------------------------------------ #
# Small helpers
# ------------------------------------------------------------------ #
def _peso(value) -> str:
    return f"₱{float(value or 0):,.0f}"


def _peso_short(value) -> str:
    value = float(value or 0)
    if abs(value) >= 1_000_000:
        return f"₱{value / 1_000_000:.2f}M"
    return f"₱{value:,.0f}"


def _d(value) -> str:
    return value.strftime("%b %d, %Y") if value else "—"


def _status_of(record) -> str:
    label = model.normalize_status(record.get("prediction"))
    return label if label in ("Accepted", "Rejected") else "Not scored"


def _submitted(record):
    raw = record.get("submitted_at")
    if isinstance(raw, datetime):
        return raw
    try:
        return datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None


def _card(label, value, sub="", accent=NAVY) -> str:
    return (
        f'<div class="dash-card" style="--accent:{accent}">'
        f'<div class="dash-label">{html.escape(label)}</div>'
        f'<div class="dash-value">{html.escape(str(value))}</div>'
        f'<div class="dash-sub">{html.escape(sub) if sub else "&nbsp;"}</div></div>'
    )


def _grid(cards) -> str:
    return '<div class="dash-grid">' + "".join(cards) + "</div>"


def _row(main, sub, amount, late=False) -> str:
    cls = "dash-row-amount late" if late else "dash-row-amount"
    return (
        '<div class="dash-row"><div>'
        f'<div class="dash-row-main">{html.escape(main)}</div>'
        f'<div class="dash-row-sub">{html.escape(sub)}</div></div>'
        f'<div class="{cls}">{amount}</div></div>'
    )


def _pill(status) -> str:
    cls = {"Accepted": "ok", "Rejected": "bad"}.get(status, "na")
    return f'<span class="dash-pill {cls}">{html.escape(status)}</span>'


def _panel(title, note=""):
    """A white card; returns the container to draw in."""
    box = st.container(border=True)
    with box:
        st.markdown(
            '<div class="dash-panel-marker"></div>'
            f'<div class="dash-panel-title">{html.escape(title)}</div>'
            + (f'<div class="dash-panel-note">{html.escape(note)}</div>' if note else ""),
            unsafe_allow_html=True,
        )
    return box


def _style(chart):
    return (
        chart.configure_view(strokeWidth=0)
        .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor="#ece9e9", domainColor="#d6d2d2")
        .configure_legend(labelColor=INK, labelFontSize=12, symbolType="circle")
    )


# ------------------------------------------------------------------ #
# Charts
# ------------------------------------------------------------------ #
def _donut(counts: dict, colors: dict, center_text: str, height=270):
    rows = [{"Label": k, "Count": v} for k, v in counts.items() if v > 0]
    if not rows:
        return None
    df = pd.DataFrame(rows)
    domain = [k for k in counts if counts[k] > 0]
    arc = (
        alt.Chart(df)
        .mark_arc(innerRadius=54, outerRadius=88, stroke="#ffffff", strokeWidth=2)
        .encode(
            theta=alt.Theta("Count:Q", stack=True),
            color=alt.Color(
                "Label:N",
                scale=alt.Scale(domain=domain, range=[colors[k] for k in domain]),
                legend=alt.Legend(orient="bottom", title=None),
            ),
            tooltip=["Label:N", "Count:Q"],
        )
    )
    centre = (
        alt.Chart(pd.DataFrame({"t": [center_text]}))
        .mark_text(size=26, fontWeight="bold", color=INK)
        .encode(text="t:N")
    )
    return _style(alt.layer(arc, centre).properties(height=height))


def _monthly_chart(records, months=6):
    today = date.today().replace(day=1)
    starts = [repay.add_months(today, -i) for i in range(months - 1, -1, -1)]
    labels = [s.strftime("%b") for s in starts]
    seen = Counter()
    for r in records:
        stamp = _submitted(r)
        if stamp is None:
            continue
        key = (stamp.year, stamp.month)
        seen[(key, _status_of(r))] += 1
    rows = []
    for start, label in zip(starts, labels):
        for status in ("Accepted", "Rejected", "Not scored"):
            rows.append(
                {"Month": label, "Status": status, "Applicants": seen[((start.year, start.month), status)]}
            )
    df = pd.DataFrame(rows)
    if df["Applicants"].sum() == 0:
        return None
    present = [s for s in ("Accepted", "Rejected", "Not scored") if df.loc[df["Status"] == s, "Applicants"].sum() > 0]
    palette = {"Accepted": GREEN, "Rejected": RED, "Not scored": SLATE}
    chart = (
        alt.Chart(df)
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
        .encode(
            x=alt.X("Month:N", sort=labels, title=None, axis=alt.Axis(labelAngle=0), scale=alt.Scale(paddingInner=0.35, paddingOuter=0.15)),
            y=alt.Y("Applicants:Q", title=None, axis=alt.Axis(tickMinStep=1, format="d")),
            color=alt.Color(
                "Status:N",
                scale=alt.Scale(domain=present, range=[palette[s] for s in present]),
                legend=alt.Legend(orient="bottom", title=None),
            ),
            tooltip=["Month:N", "Status:N", "Applicants:Q"],
            order=alt.Order("Status:N", sort="ascending"),
        )
        .properties(height=240)
    )
    return _style(chart)


def _purpose_chart(records, top=6):
    counts = Counter((r.get("loan_purpose") or "Not stated") for r in records)
    if not counts:
        return None
    df = pd.DataFrame(counts.most_common(top), columns=["Purpose", "Applicants"])
    chart = (
        alt.Chart(df)
        .mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, color=BLUE)
        .encode(
            y=alt.Y("Purpose:N", sort="-x", title=None, axis=alt.Axis(labelLimit=190), scale=alt.Scale(paddingInner=0.4)),
            x=alt.X("Applicants:Q", title=None, axis=alt.Axis(tickMinStep=1, format="d")),
            tooltip=["Purpose:N", "Applicants:Q"],
        )
        .properties(height=max(120, 38 * len(df)))
    )
    return _style(chart)


def _chart(chart):
    if chart is not None:
        st.altair_chart(chart, width="stretch")


# ------------------------------------------------------------------ #
# The tab
# ------------------------------------------------------------------ #
def render(user_id=None, heading="Dashboard"):
    st.markdown(DASH_CSS, unsafe_allow_html=True)
    if user_id is None:
        user_id = (st.session_state.get("user") or {}).get("id")

    records = store.load_applicants(user_id)
    today = date.today()

    # ---- applicants ----
    statuses = Counter(_status_of(r) for r in records)
    total, accepted, rejected = len(records), statuses["Accepted"], statuses["Rejected"]
    unscored = statuses["Not scored"]
    scored = accepted + rejected
    approval = f"{accepted / scored:.0%}" if scored else "—"

    # ---- repayments (accepted borrowers only, joint loan once) ----
    borrowers = eligible_borrowers(records)
    schedules = repay.load_schedules([b["id"] for b in borrowers])
    summaries = {b["id"]: repay.summarize(schedules.get(b["id"], []), today) for b in borrowers}
    active = [s for s in summaries.values() if s["installments"]]
    collected = sum(s["total_paid"] for s in active)
    outstanding = sum(s["balance"] for s in active)
    payable = sum(s["total_due"] for s in active)
    collection = f"{collected / payable:.0%}" if payable else "—"
    overdue_loans = sum(1 for s in active if s["state"] == "Overdue")
    approved_volume = sum(float(b.get("loan_amount_requested") or 0) for b in borrowers)

    soon, late = [], []
    for b in borrowers:
        for row in schedules.get(b["id"], []):
            status = repay.installment_status(row, today)
            if status == "Paid":
                continue
            entry = (b, row)
            if status == "Overdue":
                late.append(entry)
            elif row["due_date"] <= today + timedelta(days=30):
                soon.append(entry)
    late.sort(key=lambda e: e[1]["due_date"])
    soon.sort(key=lambda e: e[1]["due_date"])
    due_week = [e for e in soon if e[1]["due_date"] <= today + timedelta(days=7)]
    due_week_amount = sum(repay.balance_of(row) for _, row in due_week)

    # ---- banner ----
    st.markdown(
        '<div class="dash-banner"><div>'
        f'<div class="dash-banner-title">{html.escape(heading)}</div>'
        f'<div class="dash-banner-sub">Your lending book as of {today.strftime("%B %d, %Y")}</div></div>'
        '<div class="dash-banner-stats">'
        f'<div><div class="dash-banner-label">Approved loan volume</div><div class="dash-banner-value">{_peso_short(approved_volume)}</div></div>'
        f'<div><div class="dash-banner-label">Loans running</div><div class="dash-banner-value">{len(active)}</div></div>'
        f'<div><div class="dash-banner-label">Collected so far</div><div class="dash-banner-value">{collection}</div></div>'
        "</div></div>",
        unsafe_allow_html=True,
    )

    st.markdown('<div class="dash-section">Applicants</div>', unsafe_allow_html=True)
    st.markdown(
        _grid(
            [
                _card("Total applicants", f"{total:,}", f"{unscored} not scored yet" if unscored else "all scored", NAVY),
                _card("Accepted", f"{accepted:,}", f"{plural(len(borrowers), 'loan')} to repay" if borrowers else "", GREEN),
                _card("Rejected", f"{rejected:,}", "", RED),
                _card("Approval rate", approval, f"of {scored:,} scored" if scored else "no scored applicants", BLUE),
            ]
        ),
        unsafe_allow_html=True,
    )

    st.markdown('<div class="dash-section">Repayments</div>', unsafe_allow_html=True)
    st.markdown(
        _grid(
            [
                _card("Collected", _peso(collected), f"{collection} of {_peso(payable)}" if payable else "no schedules yet", GREEN),
                _card("Outstanding", _peso(outstanding), "still to collect", AMBER),
                _card("Due in 7 days", _peso(due_week_amount), plural(len(due_week), "installment"), BLUE),
                _card("Loans overdue", f"{overdue_loans}", f"{plural(len(late), 'installment')} late" if late else "none late", RED if overdue_loans else SLATE),
            ]
        ),
        unsafe_allow_html=True,
    )

    if not records:
        st.info("No applicants yet. Assess one in New applicants and this dashboard fills in.")
        return

    # ---- charts ----
    st.markdown('<div class="dash-section">Insights</div>', unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        with _panel("Decisions", "How applicants were scored"):
            _chart(
                _donut(
                    {"Accepted": accepted, "Rejected": rejected, "Not scored": unscored},
                    {"Accepted": GREEN, "Rejected": RED, "Not scored": SLATE},
                    f"{total:,}",
                )
            )
    with c2:
        with _panel("Applications per month", "Last 6 months, by decision"):
            chart = _monthly_chart(records)
            if chart is None:
                st.markdown('<div class="dash-empty">No applications in the last 6 months.</div>', unsafe_allow_html=True)
            else:
                _chart(chart)

    c3, c4 = st.columns(2)
    with c3:
        with _panel("Loan purposes", "What applicants are borrowing for"):
            _chart(_purpose_chart(records))
    with c4:
        with _panel("Repayment health", "Accepted loans by status"):
            states = Counter(s["state"] for s in summaries.values())
            chart = _donut(
                {k: states[k] for k in ("On track", "Overdue", "Fully paid", "No schedule")},
                {"On track": BLUE, "Overdue": RED, "Fully paid": GREEN, "No schedule": SLATE},
                f"{len(borrowers):,}",
            )
            if chart is None:
                st.markdown('<div class="dash-empty">No accepted loans yet.</div>', unsafe_allow_html=True)
            else:
                _chart(chart)

    # ---- attention ----
    st.markdown('<div class="dash-section">Needs attention</div>', unsafe_allow_html=True)
    a1, a2 = st.columns(2)
    with a1:
        with _panel("Overdue payments", "Oldest first"):
            if not late:
                st.markdown('<div class="dash-empty good">Nothing overdue. Every loan is up to date.</div>', unsafe_allow_html=True)
            else:
                body = "".join(
                    _row(
                        b["full_name"],
                        f"Installment #{row['installment_no']} · due {_d(row['due_date'])} · {plural((today - row['due_date']).days, 'day')} late",
                        _peso(repay.balance_of(row)),
                        late=True,
                    )
                    for b, row in late[:6]
                )
                st.markdown(body, unsafe_allow_html=True)
                if len(late) > 6:
                    st.caption(f"and {len(late) - 6} more. See Repayment.")
    with a2:
        with _panel("Coming up", "Due in the next 30 days"):
            if not soon:
                st.markdown('<div class="dash-empty">No payments due in the next 30 days.</div>', unsafe_allow_html=True)
            else:
                body = "".join(
                    _row(
                        b["full_name"],
                        f"Installment #{row['installment_no']} · due {_d(row['due_date'])}",
                        _peso(repay.balance_of(row)),
                    )
                    for b, row in soon[:6]
                )
                st.markdown(body, unsafe_allow_html=True)
                if len(soon) > 6:
                    st.caption(f"and {len(soon) - 6} more. See Repayment.")

    with _panel("Recent applicants", "Latest submissions"):
        recent = sorted(records, key=lambda r: _submitted(r) or datetime.min, reverse=True)[:6]
        body = "".join(
            '<div class="dash-row"><div>'
            f'<div class="dash-row-main">{html.escape(str(r.get("full_name") or "—"))}</div>'
            f'<div class="dash-row-sub">{html.escape(str(r.get("loan_purpose") or "—"))}'
            f' · {_d(_submitted(r))}</div></div>'
            f'<div style="text-align:right"><div class="dash-row-amount">{_peso(r.get("loan_amount_requested"))}</div>'
            f"{_pill(_status_of(r))}</div></div>"
            for r in recent
        )
        st.markdown(body, unsafe_allow_html=True)

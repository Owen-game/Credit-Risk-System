"""
Admin panel  (served at /admin67 by app.py)
-------------------------------------------
Own login (the `admins` table, separate from the regular `users`), then:

    User management  -> search users, see who is Active, and per user:
                        Disconnect user / See dashboard / Message user
    All applicants   -> every user's applicants in one list (+ CSV for training)
    Model training   -> moved here from the user panel
"""

import html
import math

import pandas as pd
import streamlit as st

import admin_store
import chat_ui
import loan_dashboard
import loan_term
import loan_store as store
import messages
import password_reset
import input_guards
import ui_styles
from ui_styles import BASE_CSS, DASHBOARD_CSS, LOGIN_CSS

ADMIN_NAV = [
    "User management",
    "All applicants",
    "Password requests",
    "Branches",
    "Model training",
]
PAGE_SIZE = 10
TABLE_WIDTHS = [0.45, 1.5, 2.2, 1.2, 2.1, 1.5, 0.9]
LIVE_REFRESH_SECONDS = 4  # how often the user list checks for changes

if "admin_logged_in" not in st.session_state:
    st.session_state.admin_logged_in = False
if "admin" not in st.session_state:
    st.session_state.admin = None

st.set_page_config(
    page_title="Admin panel",
    page_icon=str(__import__("pathlib").Path(__file__).parent / "assets" / "card_logo.png"),
    layout="wide" if st.session_state.admin_logged_in else "centered",
    initial_sidebar_state="expanded" if st.session_state.admin_logged_in else "collapsed",
)

import splash

splash.show_once()  # animated logo + tagline, once per session

ADMIN_CSS = """
<style>
.admin-title {
    color: #11201a !important;
    font-size: 1.9rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    margin: 0 0 1.25rem 0;
    padding: 0;
}
.admin-th {
    color: #66726b !important;
    font-size: 0.8rem;
    font-weight: 700;
}
.admin-cell { color: #11201a !important; font-size: 0.95rem; }
.stMarkdown .pill {
    display: inline-block;
    padding: 0.1rem 0.65rem;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 700;
}
.stMarkdown .pill-on  { background: #86e63f; color: #0a3d1d !important; }
.stMarkdown .pill-off { background: #ebe8e8; color: #4a5650 !important; }
.stMarkdown .pill-new {
    background: #dcf0e3;
    color: #04572d !important;
    margin-left: 0.5rem;
}
div[class*="st-key-admin_table"] { background: #ffffff; }
div[class*="st-key-urow_"] {
    border-top: 1px solid #e7e4e4;
    padding-top: 0.35rem;
    margin-top: 0.35rem;
}
/* floating "Back to users" bar: stays visible while a long chat scrolls */
div[class*="st-key-admin_backbar"] {
    position: sticky;
    top: 3.5rem;
    z-index: 999;
    background: #ffffff;
    padding: 0.5rem 0 0.6rem 0;
    margin-bottom: 0.25rem;
    border-bottom: 1px solid #d6d2d2;
}
/* in a conversation: fixed just above the message box, bottom-left of the chat area */
div[class*="st-key-admin_backfloat"] {
    position: fixed;
    left: calc(252px + 2.25rem);
    bottom: 8.5rem;
    z-index: 1000;
    width: auto !important;
}
div[class*="st-key-admin_backfloat"] .stButton > button {
    box-shadow: 0 2px 10px rgba(17, 32, 26, 0.18) !important;
    border-radius: 999px !important;
    padding: 0.35rem 1.1rem !important;
}
/* ---------------- Branches page ---------------- */
.br-name { font-size: 1.05rem; font-weight: 800; color: #11201a !important; line-height: 1.25; }
.br-sub { font-size: 0.82rem; color: #66726b !important; margin-top: 0.1rem; }
div[class*="st-key-admin_branch_create"] { margin-bottom: 1rem; }
div[class*="st-key-brow_"] {
    border-top: 1px solid #e7e4e4;
    padding-top: 0.35rem;
    margin-top: 0.2rem;
}
/* Remove button: only as wide as its text */
div[class*="st-key-danger_rm_"] { min-width: 0; }
div[class*="st-key-danger_rm_"] button {
    min-height: 2rem !important;
    padding: 0.15rem 0.7rem !important;
    font-size: 0.8rem !important;
    white-space: nowrap;
    width: auto !important;
}
.br-stat {
    background: #ffffff;
    border: 1px solid #e7e4e4;
    border-radius: 14px;
    padding: 0.85rem 1.1rem;
    margin-bottom: 1rem;
}
.br-stat-num { font-size: 1.7rem; font-weight: 800; color: #11201a; line-height: 1.1; letter-spacing: -0.02em; }
.br-stat-label { font-size: 0.78rem; font-weight: 700; color: #66726b; margin-top: 0.15rem; }
.br-stat.live { background: #eef7f1; border-color: #bfe3cc; }
.br-stat.live .br-stat-num { color: #04572d; }
.br-stat.warn .br-stat-num { color: #b42318; }
.br-member { display: flex; align-items: center; gap: 0.6rem; }
.br-avatar {
    width: 1.85rem; height: 1.85rem; flex: 0 0 1.85rem;
    border-radius: 50%;
    background: #dcf0e3; color: #04572d !important;
    font-weight: 800; font-size: 0.78rem;
    display: flex; align-items: center; justify-content: center;
}
/* the "···" actions button */
div[data-testid="stPopover"] button { min-width: 3rem; font-weight: 700; }
</style>
"""


# ------------------------------------------------------------------ #
# Login
# ------------------------------------------------------------------ #
def render_login():
    st.markdown(ui_styles.brand_html(centered=True), unsafe_allow_html=True)
    with st.form("admin_login_form", clear_on_submit=False):
        st.markdown(ui_styles.login_heading("Admin login", "Authorized staff only."), unsafe_allow_html=True)
        username = st.text_input("Username", placeholder="Admin username")
        password = st.text_input(
            "Password", placeholder="Password", type="password"
        )
        submitted = st.form_submit_button("Login", type="primary")

    st.markdown(
        '<div class="recovery-note">Forgot your username or password?<br>'
        "For account recovery, contact the programmer:<br>"
        "<b>lancelemuelacupio@gmail.com</b></div>",
        unsafe_allow_html=True,
    )

    if submitted:
        if not username or not password:
            ui_styles.t_warning("Please fill in both fields.")
        else:
            ok, result = admin_store.verify_admin(username.strip(), password)
            if ok:
                st.session_state.admin_logged_in = True
                st.session_state.admin = result
                st.rerun()
            else:
                ui_styles.t_error(result)


def _admin_logout():
    st.session_state.admin_logged_in = False
    st.session_state.admin = None
    for key in ("admin_view", "admin_active_tab", "admin_user_page", "admin_user_search_sig", "admin_pw_view", "admin_confirm_delete"):
        st.session_state.pop(key, None)
    st.rerun()


# ------------------------------------------------------------------ #
# User management
# ------------------------------------------------------------------ #
def _view() -> dict:
    return st.session_state.get("admin_view") or {"mode": "list"}


def _open_view(mode: str, user_id: int):
    st.session_state["admin_view"] = {"mode": mode, "user_id": user_id}
    st.rerun()


def _back_to_list():
    st.session_state.pop("admin_view", None)
    st.rerun()


def _toggle_all():
    value = st.session_state.get("admin_sel_all", False)
    for user_id in st.session_state.get("admin_page_ids", []):
        st.session_state[f"admin_sel_{user_id}"] = value


def _clear_selection():
    for key in list(st.session_state.keys()):
        if str(key).startswith("admin_sel_"):
            st.session_state[key] = False


def _flash(kind: str, text: str):
    st.session_state["admin_flash"] = (kind, text)
    st.rerun()


def _branches_signature() -> tuple:
    """Who is on which shelf and whether they are Active right now."""
    return tuple(
        (b, m["id"], m["is_active"])
        for b in admin_store.list_branches()
        for m in admin_store.branch_members(b)
    )


@st.fragment(run_every=LIVE_REFRESH_SECONDS)
def branches_live_watch():
    """Redraws the Branches page only when someone's Active/Inactive status changed."""
    if _branches_signature() != st.session_state.get("admin_branches_sig"):
        st.rerun()


def _render_branch_card(bname: str, members: list, idx: int):
    active_n = sum(1 for m in members if m["is_active"])
    with st.container(border=True, key=f"bcard_{idx}"):
        head_l, head_r = st.columns([5, 1], vertical_alignment="center")
        head_l.markdown(
            f'<div class="br-name">{html.escape(bname)}</div>'
            f'<div class="br-sub">{ui_styles.plural(len(members), "user")}, {active_n} active</div>',
            unsafe_allow_html=True,
        )
        with head_r, st.popover("···"):
            st.caption("Users in this branch are kept, just unassigned.")
            with st.container(key=f"danger_delbranch_{idx}"):
                if st.button("Delete branch", key=f"admin_delbranch_{bname}", width="stretch"):
                    admin_store.delete_branch(bname)
                    _flash("success", f'Branch "{bname}" deleted. Its users were kept.')

        add_l, add_r = st.columns([3, 1], vertical_alignment="bottom")
        uname = add_l.text_input(
            "Add user", key=f"admin_adduser_{bname}",
            placeholder="Username", label_visibility="collapsed",
        )
        if add_r.button("Add", key=f"admin_addbtn_{bname}", width="stretch"):
            ok, msg = admin_store.add_user_to_branch(uname, bname)
            _flash("success" if ok else "warning", msg)

        if not members:
            st.caption("No users in this branch yet.")
            return

        box = st.container(height=300, border=False) if len(members) > 6 else st.container()
        with box:
            for m in members:
                status = (
                    '<span class="pill pill-on">Active</span>'
                    if m["is_active"]
                    else '<span class="pill pill-off">Inactive</span>'
                )
                with st.container(key=f"brow_{bname}_{m['id']}"):
                    col_n, col_r = st.columns([3, 1.2], vertical_alignment="center")
                    col_n.markdown(
                        f'<div class="br-member"><span class="br-avatar">{html.escape(m["username"][:1].upper())}</span>'
                        f'<span class="admin-cell">{html.escape(m["username"])}</span>&nbsp;{status}</div>',
                        unsafe_allow_html=True,
                    )
                    with col_r, st.container(key=f"danger_rm_{bname}_{m['id']}"):
                        if st.button("Remove", key=f"admin_rm_{bname}_{m['id']}"):
                            admin_store.set_branch([m["id"]], "")
                            _flash("success", f"{m['username']} removed from {bname}.")


def render_branches():
    """Branches page: create bar, then a card per branch."""
    st.markdown('<h1 class="admin-title">Branches</h1>', unsafe_allow_html=True)
    flash = st.session_state.pop("admin_flash", None)
    if flash:
        {"success": ui_styles.t_success, "warning": ui_styles.t_warning}.get(flash[0], ui_styles.t_error)(flash[1])

    branches = admin_store.list_branches()
    data = {b: admin_store.branch_members(b) for b in branches}
    total_members = sum(len(v) for v in data.values())
    total_active = sum(1 for v in data.values() for m in v if m["is_active"])
    _, unassigned = admin_store.list_users("", 1, 1, admin_store.NO_BRANCH)

    stats = [
        ("Branches", len(branches), ""),
        ("Assigned users", total_members, ""),
        ("Active now", total_active, "live"),
        ("Unassigned", unassigned, "warn" if unassigned else ""),
    ]
    for col, (label, value, tone) in zip(st.columns(4), stats):
        col.markdown(
            f'<div class="br-stat {tone}"><div class="br-stat-num">{value:,}</div>'
            f'<div class="br-stat-label">{label}</div></div>',
            unsafe_allow_html=True,
        )

    with st.container(border=True, key="admin_branch_create"):
        c_l, c_r = st.columns([4, 1.2], vertical_alignment="bottom")
        name = c_l.text_input(
            "New branch", key="admin_new_branch_name",
            placeholder="New branch name, e.g. Negros Occidental", max_chars=100,
            label_visibility="collapsed",
        )
        if c_r.button("Create branch", key="admin_create_branch", type="primary", width="stretch"):
            ok, msg = admin_store.create_branch(name)
            st.session_state.pop("admin_new_branch_name", None)
            _flash("success" if ok else "warning", msg)

    if not branches:
        st.caption("No branches yet. Type a name above to create the first one.")
        return

    query = ""
    if len(branches) > 4:
        query = st.text_input(
            "Search branches", key="admin_branch_search",
            placeholder="Search branches", label_visibility="collapsed",
        ).strip().lower()
    shown = [b for b in branches if query in b.lower()]
    if not shown:
        st.caption("No branch matches that search.")

    for i in range(0, len(shown), 2):
        row = st.columns(2, gap="medium")
        for j, bname in enumerate(shown[i:i + 2]):
            with row[j]:
                _render_branch_card(bname, data[bname], i + j)


def _actions_menu(user: dict):
    unread = user["unread"]
    uid = user["id"]
    with st.popover("···"):
        if st.button("Disconnect user", key=f"admin_disc_{uid}", width="stretch"):
            admin_store.disconnect_users([uid])
            st.session_state["admin_flash"] = (
                "success",
                f"{user['username']} was disconnected. They are signed out within a few seconds.",
            )
            st.rerun()
        if st.button("See dashboard", key=f"admin_dash_{uid}", width="stretch"):
            _open_view("dashboard", uid)
        label = "Message user" + ("  ●" if unread else "")
        if st.button(label, key=f"admin_msg_{uid}", width="stretch"):
            _open_view("chat", uid)
        if st.button("Delete account", key=f"admin_del_{uid}", width="stretch"):
            st.session_state["admin_confirm_delete"] = uid
            st.rerun()


def _render_delete_confirmation():
    uid = st.session_state.get("admin_confirm_delete")
    if uid is None:
        return
    target = admin_store.get_user(uid)
    if target is None:
        st.session_state.pop("admin_confirm_delete", None)
        return
    with st.container(border=True, key="admin_delete_confirm"):
        st.warning(
            f"Delete the account **{target['username']}** (ID {target['id']}) permanently? "
            "Their applicants, uploaded documents and messages are deleted too. "
            "This cannot be undone."
        )
        yes_col, no_col, _ = st.columns([1.6, 1, 3])
        if yes_col.button("Yes, delete account", key="admin_delete_yes", type="primary"):
            ok = admin_store.delete_user(uid)
            st.session_state.pop("admin_confirm_delete", None)
            st.session_state["admin_flash"] = (
                ("success", f"Account {target['username']} was deleted.")
                if ok
                else ("error", "Could not delete the account.")
            )
            st.rerun()
        if no_col.button("Cancel", key="admin_delete_no"):
            st.session_state.pop("admin_confirm_delete", None)
            st.rerun()


def render_user_list():
    st.markdown('<h1 class="admin-title">User management</h1>', unsafe_allow_html=True)

    if st.session_state.pop("admin_clear_sel", False):
        _clear_selection()

    flash = st.session_state.pop("admin_flash", None)
    if flash:
        {"success": ui_styles.t_success, "warning": ui_styles.t_warning}.get(flash[0], ui_styles.t_error)(flash[1])

    _render_delete_confirmation()

    search_col, refresh_col, _ = st.columns([3.3, 0.9, 1.8])
    query = search_col.text_input(
        "Search users",
        key="admin_user_search",
        placeholder="Search here",
        label_visibility="collapsed",
    )
    branch_filter = ""
    refresh_col.button("Refresh", key="admin_user_refresh", width="stretch")

    # back to page 1 whenever the search changes
    signature = query.strip().lower()
    if st.session_state.get("admin_user_search_sig") != signature:
        st.session_state["admin_user_search_sig"] = signature
        st.session_state["admin_user_page"] = 1

    page = st.session_state.get("admin_user_page", 1)
    rows, total = admin_store.list_users(query, page, PAGE_SIZE, branch_filter)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    if page > pages:
        page = st.session_state["admin_user_page"] = pages
        rows, total = admin_store.list_users(query, page, PAGE_SIZE, branch_filter)
    st.session_state["admin_page_ids"] = [u["id"] for u in rows]

    selected = [u for u in rows if st.session_state.get(f"admin_sel_{u['id']}")]
    if selected:
        info_col, bulk_col, _ = st.columns([1.4, 1.8, 2.8], vertical_alignment="center")
        info_col.caption(f"{len(selected)} selected")
        if bulk_col.button(f"Disconnect selected ({len(selected)})", key="admin_disc_selected"):
            admin_store.disconnect_users([u["id"] for u in selected])
            st.session_state["admin_clear_sel"] = True
            st.session_state["admin_flash"] = (
                "success",
                f"Disconnected {ui_styles.plural(len(selected), 'user')}. They are signed out within a few seconds.",
            )
            st.rerun()

    with st.container(border=True, key="admin_table"):
        head = st.columns(TABLE_WIDTHS, vertical_alignment="center")
        head[0].checkbox(
            "Select all users on this page",
            key="admin_sel_all",
            label_visibility="collapsed",
            on_change=_toggle_all,
        )
        for cell, label in zip(
            head[1:], ["User ID", "User", "Status", "Total registered applicants", "Joined", "Actions"]
        ):
            cell.markdown(f'<div class="admin-th">{label}</div>', unsafe_allow_html=True)

        if not rows:
            st.caption("No users found." if query.strip() else "No registered users yet.")

        for user in rows:
            with st.container(key=f"urow_{user['id']}"):
                cols = st.columns(TABLE_WIDTHS, vertical_alignment="center")
                cols[0].checkbox(
                    f"Select {user['username']}",
                    key=f"admin_sel_{user['id']}",
                    label_visibility="collapsed",
                )
                cols[1].markdown(
                    f'<div class="admin-cell">{user["id"]}</div>', unsafe_allow_html=True
                )
                new_pill = (
                    '<span class="pill pill-new">↳</span>'
                    if user["unread"]
                    else ""
                )
                cols[2].markdown(
                    f'<div class="admin-cell">{html.escape(user["username"])}{new_pill}</div>',
                    unsafe_allow_html=True,
                )
                status = (
                    '<span class="pill pill-on">Active</span>'
                    if user["is_active"]
                    else '<span class="pill pill-off">Inactive</span>'
                )
                cols[3].markdown(status, unsafe_allow_html=True)
                cols[4].markdown(
                    f'<div class="admin-cell">{user["total_applicants"]:,}</div>',
                    unsafe_allow_html=True,
                )
                joined = user["created_at"].strftime("%b %d, %Y") if user["created_at"] else "—"
                cols[5].markdown(f'<div class="admin-cell">{joined}</div>', unsafe_allow_html=True)
                with cols[6]:
                    _actions_menu(user)

    first = (page - 1) * PAGE_SIZE + 1 if total else 0
    last = min(page * PAGE_SIZE, total)
    prev_col, mid_col, next_col, _ = st.columns([1, 2.2, 1, 3], vertical_alignment="center")
    if prev_col.button(":material/arrow_back:", key="admin_prev", disabled=page <= 1, help="Previous page"):
        st.session_state["admin_user_page"] = page - 1
        st.rerun()
    mid_col.caption(f"Page {page} of {pages}")
    if next_col.button(":material/arrow_forward:", key="admin_next", disabled=page >= pages, help="Next page"):
        st.session_state["admin_user_page"] = page + 1
        st.rerun()


def _live_signature() -> tuple:
    """What the user list shows that can change by itself: each visible user's
    Active status / unread count / branch, plus the unread total (sidebar badge)."""
    rows, _ = admin_store.list_users(
        st.session_state.get("admin_user_search", ""),
        st.session_state.get("admin_user_page", 1),
        PAGE_SIZE,
        "",
    )
    on_requests = st.session_state.get("admin_active_tab") == "Password requests"
    return (
        messages.unread_total_for_admin(),
        password_reset.admin_badge(),
        tuple((u["id"], u["is_active"], u["unread"], u.get("branch")) for u in rows)
        if not on_requests
        else (),
        tuple((r["id"], r["status"], r["unread"]) for r in password_reset.list_requests())
        if on_requests
        else (),
    )


@st.fragment(run_every=LIVE_REFRESH_SECONDS)
def live_watch():
    """Runs by itself every few seconds while the user list is open. Only when
    something changed (someone logged in/out, a new message) does it redraw the
    page, so an open "..." menu is not closed for no reason."""
    if _live_signature() != st.session_state.get("admin_live_sig"):
        st.rerun()


def _pw_back_to_list():
    st.session_state.pop("admin_pw_view", None)
    st.rerun()


def _back_button(floating: bool = False, label: str = "← Back to users", on_back=None):
    """"Back to users". In a conversation it floats just above the message box
    (always on screen, even at the very bottom of a long chat); on the dashboard
    it sticks to the top while scrolling."""
    with st.container(key="admin_backfloat" if floating else "admin_backbar"):
        if st.button(label, key="admin_back"):
            (on_back or _back_to_list)()


def render_user_dashboard(user: dict):
    _back_button()

    loan_dashboard.render_dashboard_tab(
        user_id=user["id"], heading=f"Dashboard: {user['username']}"
    )

    st.divider()
    st.markdown("**Applicants registered by this user**")
    records = store.load_applicants(user["id"])
    if not records:
        st.caption("This user has not registered any applicants yet.")
        return
    df = pd.DataFrame(records)
    # the loan term is not a stored column any more (it is saved as number +
    # unit), so build the "10 weeks" / "12 months" text the same way the
    # other applicant tables do
    df["loan_term"] = [loan_term.format_record_term(r) for r in records]
    cols = loan_dashboard.TABLE_COLS + ["submitted_at"]
    df = df[[c for c in cols if c in df.columns]]
    if "prediction" in df.columns:
        df["prediction"] = df["prediction"].map(loan_dashboard._display_prediction)
    df = df.rename(columns=loan_dashboard.APPLICANT_COLUMN_LABELS)
    st.dataframe(df, width="stretch", hide_index=True)


def render_user_chat(user: dict):
    _back_button(floating=True)
    chat_ui.delete_control(user["id"], viewer="admin")
    st.subheader(f"Messages: {user['username']}")
    st.markdown('<div style="height:0"></div>', unsafe_allow_html=True)
    chat_ui.render_chat(user["id"], viewer="admin", other_name=user["username"], show_delete=False)


def render_password_requests():
    pw_id = st.session_state.get("admin_pw_view")
    req = password_reset.get_request(pw_id) if pw_id else None
    if pw_id and req is None:
        st.session_state.pop("admin_pw_view", None)
        pw_id = None
    if req is not None:
        return render_password_request(req)

    st.markdown('<h1 class="admin-title">Password requests</h1>', unsafe_allow_html=True)
    requests = password_reset.list_requests()
    labels = {
        "pending": ('<span class="pill pill-new">Waiting for OTP</span>'),
        "otp_sent": ('<span class="pill pill-on">OTP generated</span>'),
        "completed": ('<span class="pill pill-off">Completed</span>'),
        "cancelled": ('<span class="pill pill-off">Cancelled</span>'),
    }
    widths = [1.6, 2.2, 2.0, 2.0, 1.2]
    with st.container(border=True, key="admin_table"):
        head = st.columns(widths, vertical_alignment="center")
        for cell, label in zip(head, ["User ID", "User", "Requested", "Status", "Actions"]):
            cell.markdown(f'<div class="admin-th">{label}</div>', unsafe_allow_html=True)
        if not requests:
            st.caption("No password requests.")
        for r in requests:
            with st.container(key=f"urow_pw_{r['id']}"):
                cols = st.columns(widths, vertical_alignment="center")
                cols[0].markdown(f'<div class="admin-cell">{r["user_id"]}</div>', unsafe_allow_html=True)
                new_pill = (
                    '<span class="pill pill-new">↳</span>' if r["unread"] else ""
                )
                cols[1].markdown(
                    f'<div class="admin-cell">{html.escape(r["username"])}{new_pill}</div>',
                    unsafe_allow_html=True,
                )
                when = r["created_at"].strftime("%b %d, %Y %H:%M") if r["created_at"] else "—"
                cols[2].markdown(f'<div class="admin-cell">{when}</div>', unsafe_allow_html=True)
                cols[3].markdown(labels.get(r["status"], r["status"]), unsafe_allow_html=True)
                is_open = r["status"] in password_reset.OPEN_STATUSES
                if cols[4].button("Open" if is_open else "View chat", key=f"admin_pw_open_{r['id']}"):
                    st.session_state["admin_pw_view"] = r["id"]
                    st.rerun()


def render_password_request(req: dict):
    _back_button(floating=True, label="← Back to requests", on_back=_pw_back_to_list)
    st.subheader(f"Password request: {req['username']}")
    st.caption(f"User ID {req['user_id']}")

    is_open = req["status"] in password_reset.OPEN_STATUSES
    if is_open:
        with st.container(border=True, key="admin_otp_box"):
            st.markdown("**One-time code (OTP)**")
            if req["status"] == "otp_sent" and req["otp"]:
                state = (
                    f"valid until {req['otp_expires_at']:%H:%M}"
                    if req["otp_valid"]
                    else "expired"
                )
                st.code(req["otp"], language=None)
                st.caption(
                    f"{state} · wrong tries: {req['attempts']}/{password_reset.MAX_ATTEMPTS}. "
                    "Send this code to the user in the chat below."
                )
            else:
                st.caption("No OTP yet. Chat with the user first if you need to confirm who they are.")
            label = "Generate new OTP" if req["status"] == "otp_sent" else "Generate OTP"
            if st.button(label, key="admin_gen_otp", type="primary"):
                ok, result = password_reset.generate_otp(req["id"])
                if not ok:
                    ui_styles.t_error(result)
                else:
                    st.rerun()
            if st.button("Close request", key="admin_close_request"):
                password_reset.cancel_request(req["id"])
                st.rerun()
    else:
        st.info(f"This request is {req['status']}.")

    chat_ui.render_chat(req["user_id"], viewer="admin", other_name=req["username"], request_id=req["id"])


def render_user_management():
    view = _view()
    user = admin_store.get_user(view["user_id"]) if view["mode"] != "list" else None
    if view["mode"] != "list" and user is None:  # user was removed meanwhile
        st.session_state.pop("admin_view", None)
        view = {"mode": "list"}
    if view["mode"] == "dashboard":
        render_user_dashboard(user)
    elif view["mode"] == "chat":
        render_user_chat(user)
    else:
        render_user_list()
        st.session_state["admin_live_sig"] = _live_signature()
        live_watch()


# ------------------------------------------------------------------ #
# Panel shell
# ------------------------------------------------------------------ #
def render_panel():
    in_chat = _view()["mode"] == "chat"
    in_pw_chat = bool(st.session_state.get("admin_pw_view"))
    badge = 0 if in_chat else messages.unread_total_for_admin()
    pw_badge = 0 if in_pw_chat else password_reset.admin_badge()
    active = loan_dashboard.render_sidebar_nav(
        ADMIN_NAV,
        state_key="admin_active_tab",
        header="Admin panel",
        badges={"User management": badge, "Password requests": pw_badge},
    )
    if active != "User management":
        st.session_state.pop("admin_view", None)
        st.session_state.pop("admin_confirm_delete", None)
    if active != "Password requests":
        st.session_state.pop("admin_pw_view", None)
    if active != "Branches":
        for k in [k for k in st.session_state if str(k).startswith("admin_adduser_")]:
            st.session_state.pop(k, None)

    left, right = st.columns([6, 1])
    with left:
        st.markdown(
            f"""
            <div class="app-header-title">Welcome, {html.escape(st.session_state.admin['username'])}</div>
            <div class="app-header-sub">{ui_styles.today_label()}</div>
            """,
            unsafe_allow_html=True,
        )
    with right:
        with st.container(key="logout_btn"):
            if st.button("Log out", key="admin_logout"):
                _admin_logout()
    st.divider()

    if active == "User management":
        render_user_management()
    elif active == "All applicants":
        loan_dashboard.render_all_applicants_tab()
    elif active == "Password requests":
        render_password_requests()
        if not st.session_state.get("admin_pw_view"):
            st.session_state["admin_live_sig"] = _live_signature()
            live_watch()
    elif active == "Branches":
        render_branches()
        st.session_state["admin_branches_sig"] = _branches_signature()
        branches_live_watch()
    else:
        loan_dashboard.render_model_training_tab()


st.markdown(BASE_CSS, unsafe_allow_html=True)
input_guards.inject()
if st.session_state.admin_logged_in:
    st.markdown(DASHBOARD_CSS, unsafe_allow_html=True)
    st.markdown(ADMIN_CSS, unsafe_allow_html=True)
    render_panel()
else:
    st.markdown(LOGIN_CSS, unsafe_allow_html=True)
    render_login()
st.markdown(ui_styles.FIELD_CSS, unsafe_allow_html=True)

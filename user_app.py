"""
User side of the app (served at the site root by app.py)
--------------------------------------------------------
Login checks the `users` table in MySQL (import database.sql first).
New accounts: type username / password123 on the login form (nothing on the
page mentions it) and the sign-up form opens (username, new password, retype).

The admin panel is a separate page: admin_app.py at /admin67.

Run with:
    streamlit run app.py
"""

import html
import time

import streamlit as st
import auth
import chat_ui
import input_guards
import loan_dashboard
import messages
import password_reset

# How often an open session tells the server it is still there (this is what
# makes a user show as Active, and how "Disconnect user" reaches them).
HEARTBEAT_SECONDS = 5

if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
if "user" not in st.session_state:
    st.session_state.user = None
if "auth_mode" not in st.session_state:
    st.session_state.auth_mode = "login"

st.set_page_config(
    page_title="Loan App",
    page_icon=str(__import__("pathlib").Path(__file__).parent / "assets" / "card_logo.png"),
    layout="wide"
    if st.session_state.logged_in
    or (st.session_state.auth_mode == "change_password" and st.session_state.get("pw_request_id"))
    else "centered",
    initial_sidebar_state="expanded" if st.session_state.logged_in else "collapsed",
)

import splash

splash.show_once()  # animated logo + tagline, once per session

import ui_styles
from ui_styles import BASE_CSS, LOGIN_CSS, DASHBOARD_CSS

st.markdown(BASE_CSS, unsafe_allow_html=True)
if st.session_state.logged_in:
    st.markdown(DASHBOARD_CSS, unsafe_allow_html=True)
else:
    st.markdown(LOGIN_CSS, unsafe_allow_html=True)
st.markdown(ui_styles.FIELD_CSS, unsafe_allow_html=True)  # always-visible text-box borders
input_guards.inject()  # digits-only contact box, pick-only dropdowns


def go_to(mode: str):
    st.session_state.auth_mode = mode


def render_login():
    notice = st.session_state.pop("login_notice", None)
    if notice:
        (ui_styles.t_success if notice.startswith(("Account created", "Password changed")) else ui_styles.t_warning)(notice)

    st.markdown(ui_styles.brand_html(centered=True), unsafe_allow_html=True)
    with st.form("login_form", clear_on_submit=False):
        st.markdown(
            ui_styles.login_heading("Login", "Sign in to continue to your account."),
            unsafe_allow_html=True,
        )
        username = st.text_input("Username", placeholder="User Name")
        password = st.text_input(
            "Password",
            placeholder="Password",
            type="password",
        )
        submitted = st.form_submit_button("Login", type="primary")
        with st.container(key="switch_login"):
            change_pw = st.form_submit_button("Change password", type="secondary")

    if change_pw:
        go_to("change_password")
        st.rerun()

    if submitted:
        if not username or not password:
            ui_styles.t_warning("Please fill in both fields.")
        else:
            if auth.check_signup_gate(username.strip(), password):
                # the special sign-up credentials open the account-creation form
                st.session_state.signup_unlocked = True
                go_to("signup")
                st.rerun()
            ok, result = auth.verify_user(username.strip(), password)
            if ok:
                st.session_state.logged_in = True
                st.session_state.user = result
                st.rerun()
            else:
                ui_styles.t_error(result)



def render_signup():
    """Step 2: the real sign-up form (only reachable after the access check)."""
    if not st.session_state.get("signup_unlocked"):
        go_to("login")
        st.rerun()

    st.markdown(ui_styles.brand_html(centered=True), unsafe_allow_html=True)
    with st.form("signup_form", clear_on_submit=False):
        st.markdown(
            ui_styles.login_heading("Create account", "Choose a username and a password."),
            unsafe_allow_html=True,
        )
        username = st.text_input("Username", placeholder="Choose a username")
        password = st.text_input(
            "New password", placeholder="New password", type="password"
        )
        confirm = st.text_input(
            "Retype new password",
            placeholder="Retype new password",
            type="password",
        )
        submitted = st.form_submit_button("Create account", type="primary")

    if submitted:
        if not username.strip() or not password or not confirm:
            ui_styles.t_warning("Please fill in all fields.")
        else:
            ok, msg = auth.create_user(username, password, confirm)
            if ok:
                st.session_state.signup_unlocked = False
                st.session_state["login_notice"] = msg
                go_to("login")
                st.rerun()
            else:
                ui_styles.t_error(msg)

    with st.container(key="switch_signup_back"):
        if st.button("Back to login", key="signup_to_login"):
            st.session_state.signup_unlocked = False
            go_to("login")
            st.rerun()


# Same look as the admin's "Back to requests" button: a round white button with a
# shadow, floating just above the message box while the chat is open.
BACK_PILL_CSS = """
<style>
div[class*="st-key-pw_back_pill"] .stButton > button {
    background: #11703f !important;
    border: 1px solid #11703f !important;
    border-radius: 999px !important;
    padding: 0.35rem 1.1rem !important;
    min-width: 0 !important;
    min-height: 2.3rem !important;
    font-weight: 600 !important;
    box-shadow: 0 2px 10px rgba(17, 32, 26, 0.16) !important;
}
div[class*="st-key-pw_back_pill"] .stButton > button p,
div[class*="st-key-pw_back_pill"] .stButton > button span {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
div[class*="st-key-pw_back_pill"] { margin-top: 0.75rem; }
div[class*="st-key-pw_back_float"] {
    position: fixed;
    left: max(1rem, calc(50% - 220px));  /* left edge of the centered page */
    bottom: 8.5rem;
    z-index: 1000;
    width: auto !important;
    margin-top: 0;
}
</style>
"""


# Change-password chat step: the page is as wide as the admin's chat page
# (same 1400px content area and side padding), and the "Back to login" button
# floats above the message box exactly like the admin's "Back to requests".
CHAT_WIDTH_CSS = """
<style>
.block-container {
    max-width: 1400px !important;
    padding: 1.6rem 2.25rem 3rem 2.25rem !important;
    display: block !important;      /* undo the login page's centred flex box */
    min-height: auto !important;    /* never shrink below the messages */
}
div[class*="st-key-pw_back_float"] {
    left: calc((100vw - min(100vw, 1400px)) / 2 + 2.25rem) !important;
    bottom: 8.5rem !important;
}
div[class*="st-key-pw_back_float"] .stButton > button {
    box-shadow: 0 2px 10px rgba(17, 32, 26, 0.18) !important;
}
</style>
"""


def _leave_change_password():
    st.session_state.pop("pw_request_id", None)
    go_to("login")
    st.rerun()


def render_change_password():
    """Forgot / change password: ask the admin for an OTP, chat with them, then
    enter the OTP + the new password."""
    req_id = st.session_state.get("pw_request_id")
    req = password_reset.get_request(req_id) if req_id else None
    if req is not None and req["status"] not in password_reset.OPEN_STATUSES:
        req = None
        st.session_state.pop("pw_request_id", None)

    st.markdown(BACK_PILL_CSS, unsafe_allow_html=True)
    st.markdown(ui_styles.brand_html(centered=True), unsafe_allow_html=True)
    if req is None:
        # step 1: tell the admin who is asking
        with st.form("pw_request_form", clear_on_submit=False):
            st.markdown(
                ui_styles.login_heading(
                    "Change password", "The administrator will send you a one-time code."
                ),
                unsafe_allow_html=True,
            )
            username = st.text_input("Username", placeholder="Your username")
            submitted = st.form_submit_button("Request password change", type="primary")
        if submitted:
            ok, result = password_reset.create_request(username)
            if ok:
                st.session_state["pw_request_id"] = result
                st.rerun()
            else:
                ui_styles.t_error(result)
    else:
        # step 2: enter the OTP + new password, and talk to the admin below
        st.markdown(ui_styles.login_heading("Change password"), unsafe_allow_html=True)
        st.markdown(CHAT_WIDTH_CSS, unsafe_allow_html=True)
        with st.form("pw_reset_form", clear_on_submit=False):
            otp = st.text_input("OTP from the administrator", placeholder="6-digit code", max_chars=6)
            new_pw = st.text_input("New password", placeholder="New password", type="password")
            confirm = st.text_input(
                "Retype new password", placeholder="Retype new password", type="password"
            )
            submitted = st.form_submit_button("Change password", type="primary")
        if submitted:
            ok, msg = password_reset.reset_password(req_id, otp, new_pw, confirm)
            if ok:
                st.session_state.pop("pw_request_id", None)
                st.session_state["login_notice"] = msg
                go_to("login")
                st.rerun()
            else:
                ui_styles.t_error(msg)
        with st.container(key="switch_cancel_request"):
            if st.button("Cancel request", key="pw_cancel"):
                password_reset.cancel_request(req_id)
                _leave_change_password()

        st.divider()
        st.subheader("Messages: Admin")
        chat_ui.render_chat(req["user_id"], viewer="user", other_name="Admin", request_id=req_id)

    # in the chat step the button floats above the message box (like the admin's)
    with st.container(key="pw_back_float" if req is not None else "pw_back_pill"):
        with st.container(key="pw_back_pill_inner" if req is None else "pw_back_pill"):
            if st.button("← Back to login", key="to_login"):
                # the request stays open, so they can come back to it from "Change password"
                go_to("login")
                st.rerun()


def _sign_out(notice=None):
    user = st.session_state.get("user")
    if user:
        auth.logout_user(user["id"])
    st.session_state.logged_in = False
    st.session_state.user = None
    st.session_state.auth_mode = "login"
    st.session_state.pop("unread_seen", None)
    if notice:
        st.session_state["login_notice"] = notice


DISCONNECTED_NOTICE = "You were disconnected by an administrator. You can log in again."


def _session_ok(max_age: float = 0) -> bool:
    """Still allowed to be connected? With max_age, a check made that many
    seconds ago (or less) is trusted instead of asking the database again."""
    user = st.session_state.get("user")
    if not user:
        return False
    now = time.time()
    if max_age and now - st.session_state.get("_session_checked", 0) < max_age:
        return True
    ok = auth.heartbeat(user["id"], user.get("epoch", 0))
    if ok:
        st.session_state["_session_checked"] = now
    return ok


@st.fragment(run_every=HEARTBEAT_SECONDS)
def presence_heartbeat():
    """Runs by itself in the background while the user is logged in: keeps the
    Active status fresh, signs the user out if an admin disconnected them, and
    refreshes the page when a new admin message arrives."""
    if not _session_ok():
        _sign_out(DISCONNECTED_NOTICE)
        st.rerun()
    user = st.session_state.user
    unread = messages.unread_for_user(user["id"])
    seen = st.session_state.get("unread_seen")
    st.session_state["unread_seen"] = unread
    if (
        seen is not None
        and unread > seen
        and st.session_state.get("active_tab") != "Messages"
    ):
        st.rerun()  # redraw the sidebar so the Messages badge appears


def render_dashboard():
    # the background heartbeat checks every few seconds; clicks reuse its result
    if not _session_ok(max_age=HEARTBEAT_SECONDS):  # disconnected between two clicks
        _sign_out(DISCONNECTED_NOTICE)
        st.rerun()
    presence_heartbeat()

    header_l, header_r = st.columns([6, 1])
    with header_l:
        st.markdown(
            f"""
            <div class="app-header-title">Welcome, {html.escape(st.session_state.user['username'])}</div>
            <div class="app-header-sub">{ui_styles.today_label()}</div>
            """,
            unsafe_allow_html=True,
        )
    with header_r:
        with st.container(key="logout_btn"):
            if st.button("Log out", key="logout"):
                _sign_out()
                st.rerun()
    st.divider()
    loan_dashboard.render()


if st.session_state.logged_in:
    render_dashboard()
elif st.session_state.auth_mode == "signup":
    render_signup()
elif st.session_state.auth_mode == "change_password":
    render_change_password()
else:
    render_login()

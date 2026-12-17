"""
ui_styles.py
------------
CSS shared by the user app (user_app.py) and the admin panel (admin_app.py).

Look: deep green on a warm grey page with white cards, taken from the PinenMFB
sales-report dashboard. One flat colour family, no gradients or glows, and one
radius / spacing scale used everywhere so rows of buttons and inputs line up.
"""

import base64
from datetime import date
from functools import lru_cache
from pathlib import Path

import streamlit as st

LOGO_PATH = Path(__file__).parent / "assets" / "card_logo.png"


@lru_cache(maxsize=1)
def _logo_data_uri() -> str:
    try:
        return "data:image/png;base64," + base64.b64encode(LOGO_PATH.read_bytes()).decode()
    except OSError:
        return ""


# --------------------------------------------------------------------------- #
# Small HTML helpers
# --------------------------------------------------------------------------- #
def brand_html(centered: bool = False) -> str:
    """CARD Inc. logo. Used above the login cards and at the top of the sidebar."""
    src = _logo_data_uri()
    if not src:
        return ""
    cls = "brand brand-center" if centered else "brand"
    return f'<div class="{cls}"><img class="brand-logo" src="{src}" alt="CARD Inc. - A Microfinance NGO"></div>'


def plural(n: int, word: str) -> str:
    """plural(1, 'loan') -> '1 loan'; plural(3, 'loan') -> '3 loans'."""
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


def _timed(fn):
    """Wrap st.success / st.error / ... so the message fades away after 2 seconds
    (the fade itself is pure CSS, see `autoflash` in BASE_CSS)."""
    def show(body, *args, **kwargs):
        n = st.session_state.get("_timed_n", 0) + 1
        st.session_state["_timed_n"] = n
        with st.container(key=f"autoflash_{n}"):
            return fn(body, *args, **kwargs)
    return show


t_success = _timed(st.success)
t_error = _timed(st.error)
t_warning = _timed(st.warning)
t_info = _timed(st.info)


def login_heading(title: str, subtitle: str = "") -> str:
    sub = f'<div class="login-subtitle">{subtitle}</div>' if subtitle else ""
    return f'<div class="login-title">{title}</div>{sub}'


def today_label() -> str:
    """e.g. 'Monday, November 16th 2026' (same style as the reference header)."""
    d = date.today()
    day = d.day
    suffix = "th" if 11 <= day % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{d:%A}, {d:%B} {day}{suffix} {d:%Y}"


# --------------------------------------------------------------------------- #
# Shared base styles
# --------------------------------------------------------------------------- #
BASE_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

:root {
    --bg: #ffffff;
    --card: #ffffff;
    --ink: #11201a;
    --ink-2: #2c3b33;
    --muted: #66726b;
    --line: #e7e4e4;
    --line-strong: #d6d2d2;
    --field-line: #8f9c95;
    --g900: #04572d;
    --g800: #046b38;
    --g700: #067a41;
    --g500: #17a355;
    --g400: #22b765;
    --g100: #dcf0e3;
    --g50: #eef7f1;
    --lime: #86e63f;
    --red: #e5251b;
    --red-dark: #b42318;
    --r-card: 16px;
    --r-ctl: 10px;
    --ctl-h: 2.65rem;
}

#MainMenu, footer {visibility: hidden;}
header[data-testid="stHeader"] {
    background: transparent !important;
}

/* Always hide sidebar collapse / expand controls */
button[data-testid="stSidebarCollapseButton"],
button[data-testid="stBaseButton-headerNoPadding"],
[data-testid="collapsedControl"],
[data-testid="stSidebarCollapsedControl"],
div[data-testid="stSidebarCollapsedControl"],
section[data-testid="stSidebar"] button[kind="header"],
section[data-testid="stSidebar"] button[kind="headerNoPadding"] {
    display: none !important;
    visibility: hidden !important;
    width: 0 !important;
    height: 0 !important;
    opacity: 0 !important;
    pointer-events: none !important;
}

.stApp, .stApp * {
    color-scheme: light;
}
.stApp {
    background: var(--bg) !important;
    color: var(--ink) !important;
}
.stApp, .stMarkdown, p, label, button, input, textarea, select,
h1, h2, h3, h4, h5, h6 {
    font-family: 'Plus Jakarta Sans', 'Segoe UI', system-ui, -apple-system, Roboto, sans-serif;
}
.main, .main .block-container,
section[data-testid="stSidebar"] {
    color: var(--ink) !important;
}

/* bordered cards (action bars, payment / manage panels) */
div[class*="st-key-applicant_actions"] {
    background: #f7faf8;
    border: 1px solid var(--line) !important;
    border-radius: 14px !important;
    margin-top: 0.6rem;
    padding: 0.35rem 0.5rem;
}

/* No clickable link icon beside headings */
[data-testid="stHeaderActionElements"],
[data-testid="stHeading"] a,
h1 a, h2 a, h3 a, h4 a, h5 a, h6 a {
    display: none !important;
    pointer-events: none !important;
}

/* Body copy / markdown / captions — do NOT target button text */
.stMarkdown, .stMarkdown p, .stMarkdown span, .stMarkdown li,
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] span,
[data-testid="stCaptionContainer"],
[data-testid="stCaptionContainer"] p {
    color: var(--ink) !important;
}
[data-testid="stCaptionContainer"] p {
    color: var(--muted) !important;
    font-size: 0.84rem;
}
h1, h2, h3, h4, h5, h6,
[data-testid="stHeading"] * {
    color: var(--ink) !important;
    font-weight: 700;
    letter-spacing: -0.015em;
}

/* Widget labels */
div[data-testid="stWidgetLabel"] p,
div[data-testid="stTextInput"] label p,
div[data-testid="stNumberInput"] label p,
div[data-testid="stSelectbox"] label p,
div[data-testid="stCheckbox"] label p {
    color: var(--ink-2) !important;
    font-size: 0.86rem !important;
    font-weight: 600 !important;
}

/* ---------------- Inputs: always-visible border, same height everywhere --
   The border sits on the element that directly wraps the <input>/<textarea>
   (data-baseweb="base-input"); outer wrappers stay borderless (no double box). */
input, textarea, select {
    color: var(--ink) !important;
    background-color: transparent !important;
    -webkit-text-fill-color: var(--ink) !important;
}
input::placeholder, textarea::placeholder {
    color: #8a948e !important;
    -webkit-text-fill-color: #8a948e !important;
    opacity: 1 !important;
}
div[data-testid="stTextInput"] div[data-baseweb="input"],
div[data-testid="stNumberInput"] div[data-baseweb="input"],
div[data-testid="stDateInput"] div[data-baseweb="input"],
div[data-testid="stTimeInput"] div[data-baseweb="input"],
div[data-testid="stTextArea"] div[data-baseweb="textarea"] {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    outline: none !important;
    display: flex;
    align-items: stretch;
}
div[data-testid="stTextInput"] div[data-baseweb="base-input"],
div[data-testid="stNumberInput"] div[data-baseweb="base-input"],
div[data-testid="stDateInput"] div[data-baseweb="base-input"],
div[data-testid="stTimeInput"] div[data-baseweb="base-input"],
div[data-testid="stTextArea"] div[data-baseweb="base-input"],
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
div[data-testid="stMultiSelect"] div[data-baseweb="select"] > div {
    background: #ffffff !important;
    border: 1.5px solid var(--field-line) !important;
    border-radius: var(--r-ctl) !important;
    box-shadow: none !important;
    outline: none !important;
    min-height: var(--ctl-h);
    width: 100%;
    box-sizing: border-box;
    align-items: center;
}
div[data-testid="stTextInput"] div[data-baseweb="base-input"]:focus-within,
div[data-testid="stNumberInput"] div[data-baseweb="base-input"]:focus-within,
div[data-testid="stDateInput"] div[data-baseweb="base-input"]:focus-within,
div[data-testid="stTimeInput"] div[data-baseweb="base-input"]:focus-within,
div[data-testid="stTextArea"] div[data-baseweb="base-input"]:focus-within,
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div:focus-within {
    border-color: var(--g700) !important;
    box-shadow: 0 0 0 3px rgba(17, 112, 63, 0.14) !important;
}
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input,
div[data-testid="stDateInput"] input,
div[data-testid="stTimeInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stTextInput"] input:focus,
div[data-testid="stNumberInput"] input:focus,
div[data-testid="stDateInput"] input:focus,
div[data-testid="stTextArea"] textarea:focus {
    border: none !important;
    box-shadow: none !important;
    outline: none !important;
    border-radius: 0 !important;
    background: transparent !important;
    font-size: 0.95rem !important;
    padding: 0.6rem 0.85rem !important;
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
div[data-testid="stSelectbox"] span {
    color: var(--ink) !important;
}
div[data-baseweb="select"] {
    background-color: transparent !important;
}

/* Text boxes stop at a sensible width instead of stretching across the page */
div[data-testid="stTextInput"],
div[data-testid="stNumberInput"],
div[data-testid="stDateInput"],
div[data-testid="stSelectbox"],
div[data-testid="stMultiSelect"] {
    max-width: 440px;
}
div[data-testid="stTextArea"] {
    max-width: 640px;
}

/* Hide number_input +/- steppers */
button[data-testid="stNumberInputStepUp"],
button[data-testid="stNumberInputStepDown"] {
    display: none !important;
}

/* ---------------- Buttons: one size, one radius, content width ------------ */
.stButton > button,
.stDownloadButton > button,
div[data-testid="stFormSubmitButton"] button,
div[data-testid="stPopover"] > button {
    min-height: var(--ctl-h);
    min-width: 7.5rem;
    padding: 0.45rem 1.35rem;
    border-radius: var(--r-ctl);
    font-size: 0.92rem;
    font-weight: 600;
    line-height: 1.2;
    box-shadow: none;
    transition: background-color 0.12s ease, border-color 0.12s ease;
}
/* secondary (default): green with white text, a shade lighter than primary */
.stButton > button[kind="secondary"],
.stDownloadButton > button,
div[data-testid="stFormSubmitButton"] button[kind="secondaryFormSubmit"],
div[data-testid="stPopover"] > button,
section[data-testid="stFileUploaderDropzone"] button,
div[data-testid="stFileUploaderDropzone"] button {
    background: var(--g900);
    border: 1px solid var(--g900);
    color: #ffffff !important;
}
.stButton > button[kind="secondary"] p,
.stButton > button[kind="secondary"] span,
.stDownloadButton > button p,
.stDownloadButton > button span,
div[data-testid="stFormSubmitButton"] button[kind="secondaryFormSubmit"] p,
div[data-testid="stPopover"] > button p,
div[data-testid="stPopover"] > button span,
section[data-testid="stFileUploaderDropzone"] button p,
section[data-testid="stFileUploaderDropzone"] button span,
div[data-testid="stFileUploaderDropzone"] button span {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
.stButton > button[kind="secondary"]:hover,
.stDownloadButton > button:hover,
div[data-testid="stFormSubmitButton"] button[kind="secondaryFormSubmit"]:hover,
div[data-testid="stPopover"] > button:hover,
section[data-testid="stFileUploaderDropzone"] button:hover,
div[data-testid="stFileUploaderDropzone"] button:hover {
    background: var(--g800);
    border-color: var(--g800);
    color: #ffffff !important;
}
/* primary: deep green, white text. Button labels are rendered as markdown <p>,
   which the body-copy rule above would otherwise turn dark, and dialogs / the
   sidebar sit outside .main, so this is deliberately global. */
html body button[data-testid^="stBaseButton-primary"],
html body button[kind="primary"],
html body button[kind="primaryFormSubmit"] {
    background: var(--g900) !important;
    border: 1px solid var(--g900) !important;
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
html body button[data-testid^="stBaseButton-primary"]:hover,
html body button[kind="primary"]:hover,
html body button[kind="primaryFormSubmit"]:hover {
    background: var(--g700) !important;
    border-color: var(--g700) !important;
}
html body button[data-testid^="stBaseButton-primary"] *,
html body button[kind="primary"] *,
html body button[kind="primaryFormSubmit"] *,
html body button[data-testid^="stBaseButton-primary"] [data-testid="stMarkdownContainer"] p,
html body button[kind="primary"] [data-testid="stMarkdownContainer"] p {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
/* red "danger" buttons */
html body div[class*="st-key-danger_"] button {
    background: var(--red) !important;
    border: 1px solid var(--red-dark) !important;
}
html body div[class*="st-key-danger_"] button:hover {
    background: var(--red-dark) !important;
}
html body div[class*="st-key-danger_"] button,
html body div[class*="st-key-danger_"] button * {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
/* the "···" actions button stays compact */
div[data-testid="stPopover"] > button {
    min-width: 3rem;
    padding: 0.45rem 0.9rem;
}

/* ---------------- Alerts, expanders, tabs, tables ------------------------- */
div[data-testid="stAlert"] {
    border-radius: 12px;
    border: none;
}
div[data-testid="stAlert"] p {
    color: var(--ink) !important;
}
div[data-testid="stExpander"] {
    background: #ffffff;
    border: 1px solid var(--line) !important;
    border-radius: 12px !important;
}
div[data-testid="stExpander"] summary,
div[data-testid="stExpander"] summary span,
details summary {
    color: var(--ink) !important;
    font-weight: 600;
}
button[data-baseweb="tab"] {
    color: var(--muted) !important;
    font-weight: 600;
}
button[data-baseweb="tab"][aria-selected="true"] {
    color: var(--g900) !important;
}
div[data-baseweb="tab-highlight"] {
    background-color: var(--g700) !important;
}
div[data-testid="stDataFrame"] {
    border: 1px solid var(--line);
    border-radius: 14px;
    overflow: hidden;
    background: #ffffff;
}
div[data-testid="stMetric"] {
    background: #ffffff;
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 0.9rem 1.1rem;
}
div[data-testid="stMetricLabel"] p { color: var(--muted) !important; }
div[data-testid="stMetricValue"],
div[data-testid="stMetricValue"] * { color: var(--ink) !important; }
section[data-testid="stFileUploaderDropzone"],
div[data-testid="stFileUploaderDropzone"] {
    background: #f7f6f6 !important;
    border: 1px dashed var(--line-strong) !important;
    border-radius: 12px !important;
}
[data-testid="stCode"] {
    background: #ffffff !important;
    border: 1px solid var(--line) !important;
    border-radius: 10px !important;
}
.main pre, .main code, [data-testid="stCode"] pre, [data-testid="stCode"] code {
    font-size: 0.82rem !important;
    color: var(--ink) !important;
    background: #ffffff !important;
}
hr { border-color: var(--line-strong) !important; }

/* ---------------- Brand mark ---------------------------------------------- */
.brand { display: flex; align-items: center; gap: 0.7rem; }
.brand-center { justify-content: center; }
.brand .brand-logo { display: block; height: auto; width: 260px; max-width: 100%; }
section[data-testid="stSidebar"] .brand .brand-logo { width: 100%; max-width: 220px; }
.brand .brand-mark {
    width: 2.5rem; height: 2.5rem; flex: 0 0 2.5rem;
    display: inline-flex; align-items: center; justify-content: center;
    background: var(--g900); color: #e9f6ee !important;
    -webkit-text-fill-color: #e9f6ee !important;
    border-radius: 10px;
    font-family: Georgia, 'Times New Roman', serif;
    font-style: italic; font-size: 1.5rem; line-height: 1;
}
.brand .brand-name {
    color: var(--ink) !important;
    font-weight: 800; font-size: 1.12rem; letter-spacing: -0.01em;
}
/* ---------------- Messages that disappear after 2 seconds ---------------- */
div[class*="st-key-autoflash"] {
    max-height: 20rem;
    overflow: hidden;
    animation: autoflash-out 0.4s ease 1.6s forwards;
}
@keyframes autoflash-out {
    to {
        opacity: 0;
        max-height: 0;
        margin-bottom: -1rem;
        visibility: hidden;
    }
}

/* ---------------- Loading effect while the app is running ---------------- */
.stApp[data-test-script-state="running"]::after {
    content: "";
    position: fixed;
    top: 0; left: 0;
    width: 100%; height: 3px;
    z-index: 2147483001;
    pointer-events: none;
    opacity: 0;
    background: linear-gradient(90deg, transparent 0%, var(--g500) 50%, transparent 100%) no-repeat;
    background-size: 35% 100%;
    animation: load-bar 1.1s linear infinite, load-show 0.01s linear 0.25s forwards;
}
.stApp[data-test-script-state="running"]::before {
    content: "";
    position: fixed;
    inset: 0;
    z-index: 2147483000;
    pointer-events: auto;
    cursor: progress;
    user-select: none;
    background: rgba(255, 255, 255, 0.35);
    -webkit-backdrop-filter: blur(4px);
    backdrop-filter: blur(4px);
    opacity: 0;
    animation: load-show 0.25s ease 0.4s forwards;
}
.stApp[data-test-script-state="running"] [data-testid="stAppViewContainer"]::after {
    content: "";
    position: fixed;
    top: 50%; left: 50%;
    width: 2.6rem; height: 2.6rem;
    margin: -1.3rem 0 0 -1.3rem;
    border: 4px solid var(--g100);
    border-top-color: var(--g500);
    border-radius: 50%;
    z-index: 2147483001;
    pointer-events: none;
    opacity: 0;
    animation: load-spin 0.8s linear infinite, load-show 0.25s ease 0.4s forwards;
}
@keyframes load-bar { from { background-position: -40% 0; } to { background-position: 140% 0; } }
@keyframes load-spin { to { transform: rotate(360deg); } }
@keyframes load-show { to { opacity: 1; } }

/* Hide the "Press Enter to submit form" / "Press Ctrl+Enter to apply" hint
   inside every text box. Enter still submits; only the hint text is hidden. */
[data-testid="InputInstructions"] {
    display: none !important;
}
</style>
"""

# --------------------------------------------------------------------------- #
# Login / sign-up / change-password / admin login
# --------------------------------------------------------------------------- #
LOGIN_CSS = """
<style>
/* No sidebar / collapse controls on login */
section[data-testid="stSidebar"],
[data-testid="collapsedControl"],
[data-testid="stSidebarCollapsedControl"],
button[data-testid="stSidebarCollapseButton"] {
    display: none !important;
}

/* Hide Streamlit top chrome that looks like an extra box */
header[data-testid="stHeader"],
div[data-testid="stToolbar"],
div[data-testid="stDecoration"],
div[data-testid="stStatusWidget"],
#MainMenu {
    display: none !important;
    visibility: hidden !important;
    height: 0 !important;
}

.block-container {
    max-width: 440px !important;
    margin-left: auto !important;
    margin-right: auto !important;
    /* centre the whole login box vertically as well as horizontally.
       Bottom padding is larger so it sits slightly above true centre,
       which is where the eye expects it. */
    padding-top: 0 !important;
    padding-bottom: 14vh !important;
    box-sizing: border-box !important;
    min-height: 100vh !important;
    display: flex !important;
    flex-direction: column;
    justify-content: center;
}
.block-container > div[data-testid="stVerticalBlock"] { width: 100%; flex: 0 0 auto; }

.recovery-note {
    background: var(--g50);
    border: 1px solid var(--g100);
    border-radius: 12px;
    padding: 0.8rem 1rem;
    margin-top: 0.5rem;
    text-align: center;
    font-size: 0.9rem;
    color: var(--ink) !important;
}
.recovery-note b { color: var(--g900) !important; }

/* brand above the card */
.block-container .brand { margin: 0 0 1.4rem 0; }

/* Single card: the form itself */
div[data-testid="stForm"] {
    background: #ffffff !important;
    border: 1px solid var(--line) !important;
    border-radius: 20px !important;
    padding: 2rem 2rem 1.75rem 2rem !important;
    box-shadow: 0 1px 2px rgba(17, 32, 26, 0.04), 0 14px 34px rgba(10, 68, 41, 0.07) !important;
}

.login-title {
    color: var(--ink) !important;
    font-size: 1.5rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    margin: 0 0 0.3rem 0;
    text-align: center;
}
.login-subtitle {
    color: var(--muted) !important;
    font-size: 0.9rem;
    margin: 0 0 1.4rem 0;
    text-align: center;
}

/* Hide Streamlit field labels (placeholders carry meaning) */
div[data-testid="stForm"] div[data-testid="stTextInput"] label,
div[data-testid="stForm"] div[data-testid="stWidgetLabel"] {
    display: none !important;
}

/* Inside the card the boxes fill the card, and are a touch taller */
div[data-testid="stForm"] div[data-testid="stTextInput"] {
    max-width: 100%;
}
div[data-testid="stForm"] div[data-testid="stTextInput"] div[data-baseweb="base-input"] {
    min-height: 2.85rem;
    border: 1.5px solid var(--field-line) !important;
    border-radius: 10px !important;
    background: #ffffff !important;
}
div[data-testid="stForm"] div[data-testid="stTextInput"] div[data-baseweb="base-input"]:focus-within {
    border-color: var(--g700) !important;
}

/* Hide password show/hide eye button */
div[data-testid="stTextInput"] button,
div[data-testid="stTextInput"] [data-testid="stBaseButton-secondary"],
div[data-testid="stTextInput"] svg,
button[title="Show password"],
button[title="Hide password"],
button[aria-label="Show password"],
button[aria-label="Hide password"],
button[aria-label="Show password text"],
button[aria-label="Hide password text"] {
    display: none !important;
    visibility: hidden !important;
    width: 0 !important;
    padding: 0 !important;
    margin: 0 !important;
}

/* Submit button: content width, centred in the card (every wrapper Streamlit
   puts around it is stretched to full width and centres its child) */
div[data-testid="stForm"] div[data-testid="stElementContainer"]:has(button[kind="primaryFormSubmit"]),
div[data-testid="stForm"] div[data-testid="stElementContainer"]:has(button[kind="secondaryFormSubmit"]),
div[data-testid="stFormSubmitButton"] {
    display: flex !important;
    justify-content: center !important;
    align-self: stretch !important;
    width: 100% !important;
    margin-top: 0.6rem !important;
}
div[data-testid="stFormSubmitButton"] > div {
    display: flex !important;
    justify-content: center !important;
    width: 100% !important;
}
div[data-testid="stFormSubmitButton"] button {
    width: auto !important;
    min-width: 11rem !important;
    min-height: 2.85rem !important;
    padding: 0.55rem 2rem !important;
    margin: 0 auto !important;
    font-size: 0.98rem !important;
}

/* Link-style buttons under the card ("Change password", "Back to login"…) */
div[class*="st-key-switch_"],
div[class*="st-key-switch_"] div[data-testid="stElementContainer"] {
    display: flex !important;
    justify-content: center !important;
    width: 100% !important;
}
div[class*="st-key-switch_"] { margin-top: 0.2rem; }
div[class*="st-key-switch_"] .stButton > button,
div[class*="st-key-switch_"] div[data-testid="stFormSubmitButton"] button {
    width: auto !important;
    min-width: 0 !important;
    min-height: auto !important;
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 0.3rem 0.6rem !important;
    color: var(--g800) !important;
    font-size: 0.9rem !important;
    font-weight: 600 !important;
}
div[class*="st-key-switch_"] .stButton > button p,
div[class*="st-key-switch_"] .stButton > button span,
div[class*="st-key-switch_"] div[data-testid="stFormSubmitButton"] button p,
div[class*="st-key-switch_"] div[data-testid="stFormSubmitButton"] button span {
    color: var(--g800) !important;
    -webkit-text-fill-color: var(--g800) !important;
}
div[class*="st-key-switch_"] .stButton > button:hover,
div[class*="st-key-switch_"] div[data-testid="stFormSubmitButton"] button:hover {
    text-decoration: underline;
    background: transparent !important;
    border: none !important;
}
</style>
"""

# Animated green waves behind the login card (the user login and the admin login
# both use LOGIN_CSS). Three SVG wave layers drift sideways at different speeds;
# they sit behind the card, never take clicks, and stand still for reduced-motion users.
LOGIN_CSS += """
<style>
.block-container { position: relative !important; z-index: 1 !important; }
.login-waves {
    position: fixed; left: 0; right: 0; bottom: 0; height: 34vh;
    z-index: -1; pointer-events: none; overflow: hidden;
}
.login-waves i {
    position: absolute; left: 0; bottom: 0; width: 200%;
    background-repeat: repeat-x; background-size: 50% 100%;
    will-change: transform;
    animation: login-wave 22s linear infinite;
}
.login-waves i:nth-child(1) {
    height: 100%; opacity: 0.35; animation-duration: 30s;
    background-image: url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%201440%20320'%20preserveAspectRatio='none'%3E%3Cpath%20fill='%2322b765'%20d='M0,150%20C240,60%20480,240%20720,150%20C960,60%201200,240%201440,150%20L1440,320%20L0,320%20Z'/%3E%3C/svg%3E");
}
.login-waves i:nth-child(2) {
    height: 78%; opacity: 0.5; animation-duration: 21s; animation-direction: reverse;
    background-image: url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%201440%20320'%20preserveAspectRatio='none'%3E%3Cpath%20fill='%23067a41'%20d='M0,190%20C120,110%20240,270%20360,190%20C480,110%20600,270%20720,190%20C840,110%20960,270%201080,190%20C1200,110%201320,270%201440,190%20L1440,320%20L0,320%20Z'/%3E%3C/svg%3E");
}
.login-waves i:nth-child(3) {
    height: 56%; opacity: 0.92; animation-duration: 15s;
    background-image: url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%201440%20320'%20preserveAspectRatio='none'%3E%3Cpath%20fill='%2304572d'%20d='M0,230%20C240,170%20480,290%20720,230%20C960,170%201200,290%201440,230%20L1440,320%20L0,320%20Z'/%3E%3C/svg%3E");
}
@keyframes login-wave { to { transform: translateX(-50%); } }
@media (prefers-reduced-motion: reduce) {
    .login-waves i { animation: none; }
}
</style>
<div class="login-waves"><i></i><i></i><i></i></div>
"""


# --------------------------------------------------------------------------- #
# Everything after login (user app and admin panel)
# --------------------------------------------------------------------------- #
DASHBOARD_CSS = """
<style>
.block-container {
    max-width: 1400px;
    padding-top: 1.6rem;
    padding-left: 2.25rem;
    padding-right: 2.25rem;
    padding-bottom: 3rem;
}

/* ---- Fixed sidebar (always visible) ---- */
section[data-testid="stSidebar"] {
    background: #ffffff !important;
    border-right: 1px solid var(--line) !important;
    min-width: 252px !important;
    max-width: 252px !important;
    transform: none !important;
    visibility: visible !important;
}
section[data-testid="stSidebar"] > div {
    width: 252px !important;
    background: #ffffff !important;
}
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {
    display: none !important;
}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
    padding: 3.4rem 0.75rem 1rem 0.75rem !important;   /* content sits lower */
}
button[data-testid="stSidebarCollapseButton"],
button[data-testid="stBaseButton-headerNoPadding"],
[data-testid="collapsedControl"],
[data-testid="stSidebarCollapsedControl"],
div[data-testid="stSidebarCollapsedControl"] {
    display: none !important;
    visibility: hidden !important;
    pointer-events: none !important;
}

section[data-testid="stSidebar"] .brand {
    padding: 0.15rem 0.8rem 1.15rem 0.8rem;   /* same left edge as the menu items */
    justify-content: flex-start !important;
    text-align: left !important;
    margin-bottom: 0.9rem;
    border-bottom: 1px solid var(--line);
}
.nav-section {
    color: #8a948e !important;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    padding: 0 0.8rem;
    margin: 0 0 0.45rem 0;
    text-align: left;
}

/* nav buttons: full width inside the sidebar, left aligned, all the same height */
section[data-testid="stSidebar"] .stButton > button {
    width: 100% !important;
    min-width: 0 !important;
    min-height: 2.7rem !important;
    justify-content: flex-start !important;
    align-items: center !important;
    text-align: left !important;
    gap: 0.6rem;
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    color: #35433b !important;
    font-weight: 500 !important;
    font-size: 0.93rem !important;
    padding: 0.55rem 0.8rem !important;
    border-radius: 12px !important;
}
section[data-testid="stSidebar"] .stButton > button p,
section[data-testid="stSidebar"] .stButton > button span {
    color: inherit !important;
    -webkit-text-fill-color: currentColor !important;
    white-space: nowrap;
}
section[data-testid="stSidebar"] .stButton > button > div,
section[data-testid="stSidebar"] .stButton > button [data-testid="stMarkdownContainer"],
section[data-testid="stSidebar"] .stButton > button p {
    justify-content: flex-start !important;
    text-align: left !important;
    margin-left: 0 !important;
}
section[data-testid="stSidebar"] .stButton > button > div {
    width: 100%;
    display: flex;
    justify-content: flex-start !important;
    align-items: center;
}
section[data-testid="stSidebar"] .stButton > button [data-testid="stMarkdownContainer"] {
    flex: 0 1 auto;
}
section[data-testid="stSidebar"] .stButton { text-align: left; }
section[data-testid="stSidebar"] .stButton > button:hover {
    color: var(--g900) !important;
    background: var(--g50) !important;
    border: none !important;
}
section[data-testid="stSidebar"] div[data-testid="stElementContainer"] {
    margin-bottom: -0.35rem;
}

/* ---- Page header: title + date on the left, log out on the right ---- */
.app-header-title {
    color: var(--ink) !important;
    font-size: 1.6rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    line-height: 1.2;
    margin: 0;
}
.app-header-sub {
    color: var(--muted) !important;
    font-size: 0.88rem;
    margin: 0.25rem 0 0 0;
}
div[class*="st-key-logout_btn"],
div[class*="st-key-logout_btn"] div[data-testid="stElementContainer"] {
    display: flex !important;
    justify-content: flex-end !important;
    width: 100% !important;
}
div[class*="st-key-logout_btn"] .stButton > button {
    min-width: 6.5rem;
}

/* Sections inside a tab */
.main h3, .main [data-testid="stHeading"] h3 {
    color: var(--ink) !important;
    font-size: 1.2rem;
}

/* Forms are white cards */
div[data-testid="stForm"] {
    background: #ffffff;
    border: 1px solid var(--line) !important;
    border-radius: var(--r-card) !important;
    padding: 1.35rem 1.5rem 1.25rem 1.5rem !important;
}

/* Rows of buttons line up on their left edge and on one baseline */
div[data-testid="stHorizontalBlock"] .stButton,
div[data-testid="stHorizontalBlock"] .stDownloadButton,
div[data-testid="stHorizontalBlock"] div[data-testid="stFormSubmitButton"] {
    display: flex;
    justify-content: flex-start;
}
div[data-testid="stHorizontalBlock"] {
    gap: 0.9rem;
}

/* Sliders and checkboxes pick up the brand green */
div[data-baseweb="slider"] div[role="slider"] {
    background-color: var(--g700) !important;
}
</style>
"""


# --------------------------------------------------------------------------- #
# Text-box border, kept in its own block with fixed colours (no CSS variables)
# and generic selectors, so it is drawn on every box before it is clicked.
# --------------------------------------------------------------------------- #
FIELD_CSS = """
<style>
html body [data-baseweb="base-input"] {
    border: 2px solid #7d8b83 !important;
    border-radius: 10px !important;
    background-color: #ffffff !important;
    box-sizing: border-box !important;
    min-height: 2.65rem;
}
/* same border by structure, in case a Streamlit version has no BaseWeb wrappers:
   whatever element directly holds the <input>/<textarea> gets the box */
html body div[data-testid="stTextInput"] div:has(> input),
html body div[data-testid="stNumberInput"] div:has(> input),
html body div[data-testid="stDateInput"] div:has(> input),
html body div[data-testid="stTimeInput"] div:has(> input),
html body div[data-testid="stTextArea"] div:has(> textarea) {
    border: 2px solid #7d8b83 !important;
    border-radius: 10px !important;
    background-color: #ffffff !important;
    box-sizing: border-box !important;
    min-height: 2.65rem;
}
html body div[data-testid="stTextInput"] div:has(> input):focus-within,
html body div[data-testid="stNumberInput"] div:has(> input):focus-within,
html body div[data-testid="stDateInput"] div:has(> input):focus-within,
html body div[data-testid="stTimeInput"] div:has(> input):focus-within,
html body div[data-testid="stTextArea"] div:has(> textarea):focus-within {
    border-color: #04572d !important;
}
html body [data-baseweb="input"],
html body [data-baseweb="textarea"] {
    border: none !important;
    background-color: transparent !important;
    box-shadow: none !important;
}
html body [data-baseweb="base-input"]:focus-within {
    border-color: #04572d !important;
    box-shadow: 0 0 0 3px rgba(17, 112, 63, 0.14) !important;
}
/* Dropdowns: ONE box around the whole control (the widget's first non-label
   child); every inner BaseWeb layer is borderless so there is no double line. */
html body div[data-testid="stSelectbox"] > div:not([data-testid="stWidgetLabel"]):has([role="combobox"], input, [data-baseweb="select"]),
html body div[data-testid="stMultiSelect"] > div:not([data-testid="stWidgetLabel"]):has([role="combobox"], input, [data-baseweb="select"]) {
    border: 2px solid #7d8b83 !important;
    border-radius: 10px !important;
    background-color: #ffffff !important;
    box-sizing: border-box !important;
    min-height: 2.65rem;
}
html body div[data-testid="stSelectbox"] > div:not([data-testid="stWidgetLabel"]):has([role="combobox"], input, [data-baseweb="select"]):focus-within,
html body div[data-testid="stMultiSelect"] > div:not([data-testid="stWidgetLabel"]):has([role="combobox"], input, [data-baseweb="select"]):focus-within {
    border-color: #04572d !important;
    box-shadow: 0 0 0 3px rgba(17, 112, 63, 0.14) !important;
}
html body div[data-testid="stSelectbox"] [data-baseweb="select"],
html body div[data-testid="stSelectbox"] [data-baseweb="select"] > div,
html body div[data-testid="stMultiSelect"] [data-baseweb="select"],
html body div[data-testid="stMultiSelect"] [data-baseweb="select"] > div {
    border: none !important;
    box-shadow: none !important;
    background-color: transparent !important;
    min-height: 2.4rem;
}
/* the chat message box and the file-uploader keep their own look */
html body [data-testid="stChatInput"] [data-baseweb="base-input"],
html body [data-testid="stChatInput"] [data-baseweb="textarea"] {
    border: none !important;
    min-height: 0;
}
html body [data-testid="stFileUploader"] [data-baseweb="base-input"] {
    border: none !important;
}
</style>
"""

"""
splash.py
---------
Animated splash screen shown once, right after the system is opened (once per
browser session, not on every click): the logo fades in, the tagline slides up
under it, a thin bar fills, then the whole screen fades away into the app.

Both pages (user_app.py and admin_app.py) call show_once() straight after
st.set_page_config(). They share one flag, so whichever page is opened first
shows the splash and the other one does not repeat it.

To change it: edit TAGLINE, or SHOW_SECONDS for how long it stays up.
"""

import time

import streamlit as st

import ui_styles

TAGLINE = "We are in the business of poverty eradication"
SHOW_SECONDS = 3.6   # total time on screen, including the fade-out
FADE_SECONDS = 0.6   # last part of SHOW_SECONDS is the fade-out

_CSS = """
<style>
html, body { overflow: hidden !important; }
.splash {
    position: fixed; inset: 0; z-index: 1000000;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    background: #ffffff;
    animation: splash-out __FADE__s ease __FADE_AT__s forwards;
}
.splash-logo {
    width: min(340px, 74vw); height: auto;
    opacity: 0; transform: scale(0.86) translateY(10px);
    animation: splash-logo 0.95s cubic-bezier(0.2, 0.8, 0.2, 1) 0.15s forwards;
}
.splash-name {
    color: #04572d; font-size: 2rem; font-weight: 800; opacity: 0;
    animation: splash-logo 0.95s ease 0.15s forwards;
}
.splash-tag {
    margin-top: 1.4rem; padding: 0 1.5rem; text-align: center;
    color: #04572d; font-size: 1.1rem; font-weight: 600; letter-spacing: 0.04em;
    opacity: 0; transform: translateY(12px);
    animation: splash-tag 0.8s ease 1.05s forwards;
}
.splash-bar {
    width: min(230px, 55vw); height: 3px; margin-top: 1.8rem;
    background: #e3eae6; border-radius: 3px; overflow: hidden;
    opacity: 0; animation: splash-fade 0.4s ease 0.7s forwards;
}
.splash-bar::after {
    content: ""; display: block; width: 100%; height: 100%;
    background: #04572d; transform: translateX(-100%);
    animation: splash-load __LOAD__s ease-in-out 0.8s forwards;
}
@keyframes splash-logo { to { opacity: 1; transform: none; } }
@keyframes splash-tag  { to { opacity: 1; transform: none; } }
@keyframes splash-fade { to { opacity: 1; } }
@keyframes splash-load { to { transform: translateX(0); } }
@keyframes splash-out  { to { opacity: 0; visibility: hidden; } }
@media (prefers-reduced-motion: reduce) {
    .splash-logo, .splash-name, .splash-tag, .splash-bar {
        animation: splash-fade 0.3s ease 0s forwards; transform: none;
    }
    .splash-bar::after { animation: none; transform: none; }
}
</style>
"""


def _html() -> str:
    fade_at = max(0.0, SHOW_SECONDS - FADE_SECONDS - 0.1)
    css = (
        _CSS.replace("__FADE__", f"{FADE_SECONDS}")
        .replace("__FADE_AT__", f"{fade_at:.2f}")
        .replace("__LOAD__", f"{max(0.5, fade_at - 0.9):.2f}")
    )
    src = ui_styles._logo_data_uri()
    logo = (
        f'<img class="splash-logo" src="{src}" alt="CARD Inc.">'
        if src
        else '<div class="splash-name">CARD Inc.</div>'
    )
    # no blank lines / indentation inside the HTML block, or Markdown breaks it
    return (
        css
        + '<div class="splash">'
        + logo
        + f'<div class="splash-tag">{TAGLINE}</div>'
        + '<div class="splash-bar"></div>'
        + "</div>"
    )


def show_once():
    """Show the splash the first time this browser session opens the system."""
    if st.session_state.get("_splash_done"):
        return
    st.session_state["_splash_done"] = True  # set first: never repeats, even if interrupted
    holder = st.empty()
    holder.markdown(_html(), unsafe_allow_html=True)
    time.sleep(SHOW_SECONDS)
    holder.empty()

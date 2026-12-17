"""
input_guards.py
---------------
Small browser-side rules that Streamlit cannot express by itself:

  1. The "Contact number" box accepts digits only (typing, pasting or
     dropping a letter does nothing). The 11-digit limit is set on the box
     itself (max_chars) and is checked again on the server before saving.
  2. The loan-term number box (inside a "term_..." container) takes digits only (max 4).
  3. Money boxes (inside a "money_..." container) accept digits, commas and
     one decimal point only; number boxes do not take e / + either.
  4. Dropdowns (selectbox) are pick-only: nothing can be typed into them, and
     their clear ("x") button is hidden, so a chosen value cannot be erased.

The script is added once to the page itself (not to the tiny iframe that
carries it) and listens at document level, so it also covers the Edit dialog
and anything Streamlit redraws later.
"""

import json

import streamlit as st
import streamlit.components.v1 as components

_CSS = """
div[data-testid="stSelectbox"] input { caret-color: transparent !important; cursor: pointer !important; }
div[data-testid="stSelectbox"] div[data-baseweb="select"] { cursor: pointer; }
div[data-testid="stSelectbox"] button[aria-label="Clear value"],
div[data-testid="stSelectbox"] [data-baseweb="select"] svg[title="clear value"],
div[data-testid="stSelectbox"] [data-baseweb="select"] [aria-label="clear value"] {
    display: none !important;
}
"""

_JS = r"""
(function () {
  var d = document;
  if (d.getElementById('loan-input-guards')) return;
  var style = d.createElement('style');
  style.id = 'loan-input-guards';
  style.textContent = __CSS__;
  d.head.appendChild(style);

  function isContact(el) {
    return el && el.tagName === 'INPUT' &&
      /^Contact number/.test(el.getAttribute('aria-label') || '');
  }
  function isTerm(el) {
    return el && el.tagName === 'INPUT' && el.closest &&
      el.closest('[class*="st-key-term_"]');
  }
  function isMoney(el) {
    return el && el.tagName === 'INPUT' && el.closest &&
      el.closest('[class*="st-key-money_"]');
  }
  function isNumberBox(el) {
    return el && el.tagName === 'INPUT' && el.type === 'number';
  }
  function cleanMoney(v) {
    v = v.replace(/[^0-9.,]/g, '');
    var i = v.indexOf('.');
    return i < 0 ? v : v.slice(0, i + 1) + v.slice(i + 1).replace(/\./g, '');
  }
  function isSelect(el) {
    return el && el.tagName === 'INPUT' && el.closest &&
      el.closest('[data-testid="stSelectbox"]');
  }
  function setValue(el, value) {
    var setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  }

  // numeric keypad on phones
  d.addEventListener('focusin', function (e) {
    var el = e.target;
    if (isContact(el)) { el.setAttribute('inputmode', 'numeric'); }
    else if (isTerm(el)) { el.setAttribute('inputmode', 'numeric'); }
    else if (isMoney(el)) { el.setAttribute('inputmode', 'decimal'); }
    else if (isSelect(el)) { el.setAttribute('inputmode', 'none'); }
  }, true);

  // contact number: block anything that is not a digit
  d.addEventListener('beforeinput', function (e) {
    var el = e.target;
    if (isContact(el)) {
      if (e.data) {
        var selected = (el.selectionEnd || 0) - (el.selectionStart || 0);
        if (/\D/.test(e.data) || el.value.length - selected + e.data.length > 11) e.preventDefault();
      }
    } else if (isTerm(el)) {
      if (e.data) {
        var tsel = (el.selectionEnd || 0) - (el.selectionStart || 0);
        if (/\D/.test(e.data) || el.value.length - tsel + e.data.length > 4) e.preventDefault();
      }
    } else if (isMoney(el)) {
      if (e.data) {
        var sel = el.value.slice(el.selectionStart || 0, el.selectionEnd || 0);
        var rest = el.value.length - sel.length;
        var hasDot = el.value.replace(sel, '').indexOf('.') >= 0;
        if (/[^0-9.,]/.test(e.data) || (hasDot && e.data.indexOf('.') >= 0) || rest + e.data.length > 18) e.preventDefault();
      }
    } else if (isNumberBox(el)) {
      if (e.data && /[eE+]/.test(e.data)) e.preventDefault();
    } else if (isSelect(el)) {
      e.preventDefault();               // dropdowns: no typing, no deleting
    }
  }, true);
  d.addEventListener('input', function (e) {   // paste / drop fallback
    var el = e.target;
    if (isContact(el) && (/\D/.test(el.value) || el.value.length > 11)) {
      setValue(el, el.value.replace(/\D/g, '').slice(0, 11));
    } else if (isTerm(el) && (/\D/.test(el.value) || el.value.length > 4)) {
      setValue(el, el.value.replace(/\D/g, '').slice(0, 4));
    } else if (isMoney(el) && cleanMoney(el.value) !== el.value) {
      setValue(el, cleanMoney(el.value));
    }
  }, true);

  // dropdowns: Backspace / Delete / letters must not edit or clear the value
  d.addEventListener('keydown', function (e) {
    if (!isSelect(e.target)) return;
    if (e.key === 'Backspace' || e.key === 'Delete' ||
        (e.key.length === 1 && !e.ctrlKey && !e.metaKey && e.key !== ' ')) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  ['paste', 'cut', 'drop'].forEach(function (type) {
    d.addEventListener(type, function (e) {
      if (isSelect(e.target)) e.preventDefault();
    }, true);
  });
})();
"""

_LOADER = """
<script>
(function () {
  try {
    var p = window.parent;
    var doc = p.document;
    if (doc.getElementById('loan-input-guards-script')) return;
    var s = doc.createElement('script');
    s.id = 'loan-input-guards-script';
    s.textContent = %s;
    doc.head.appendChild(s);
  } catch (err) { /* the server-side checks still apply */ }
})();
</script>
""" % json.dumps(_JS.replace("__CSS__", json.dumps(_CSS)))


_HIDE_CARRIER = """
<style>
div[class*="st-key-loan_guards_carrier"] {
    position: absolute; width: 0; height: 0; overflow: hidden;
}
</style>
"""


def inject():
    """Put the guards on the page. The script stays in the browser page, so it
    is only sent once per session (not on every click)."""
    if st.session_state.get("_input_guards_sent"):
        return
    st.session_state["_input_guards_sent"] = True
    st.markdown(_HIDE_CARRIER, unsafe_allow_html=True)
    with st.container(key="loan_guards_carrier"):
        if hasattr(st, "iframe"):  # newer Streamlit: components.html is being removed
            st.iframe(_LOADER.strip(), height=1)
        else:
            components.html(_LOADER, height=0)

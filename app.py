"""
Loan App entry point
--------------------
    streamlit run app.py

    /            -> the loan app for registered users   (user_app.py)
    /admin67     -> the admin panel, with its own login  (admin_app.py)

There is no menu linking the two: the admin panel is only reachable by typing
/admin67 after the site address, and it still needs an admin login.
"""

import streamlit as st

import schema

# Adds the admin-panel tables/columns to an existing database (once per server
# process). Does nothing harmful if MySQL is down; the pages show their usual errors.
schema.ensure_schema()

pages = [
    st.Page("user_app.py", title="Loan App", default=True),
    st.Page("admin_app.py", title="Admin panel", url_path="admin67"),
]
st.navigation(pages, position="hidden").run()

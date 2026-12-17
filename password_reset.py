"""
password_reset.py
-----------------
"Change password" with an OTP that the ADMIN generates.

    1. The user (not logged in) types their username on the login page's
       "Change password" screen -> a request is created and the admin is notified
       (badge on "Password requests" in the admin panel).
    2. The admin opens the request, talks to the user in its chat (pictures
       allowed, e.g. to ask for proof) and presses "Generate OTP".
    3. The admin sends that code to the user through the chat.
    4. The user types the OTP + a new password (twice) -> password changed.

An OTP is 6 digits, valid for OTP_MINUTES, usable once, and locked after
MAX_ATTEMPTS wrong tries (the admin can generate a new one).
"""

import hmac
import secrets

from mysql.connector import Error

import messages
from auth import MIN_PASSWORD_LENGTH, hash_password
from db import get_connection

OTP_MINUTES = 15
MAX_ATTEMPTS = 5
OPEN_STATUSES = ("pending", "otp_sent")


def _run(fn, default=None):
    try:
        conn = get_connection()
        try:
            return fn(conn)
        finally:
            conn.close()
    except Error:
        return default


# ---------------------------- user side ---------------------------- #
def create_request(username: str):
    """Returns (True, request_id) or (False, error_message)."""
    username = (username or "").strip()
    if not username:
        return False, "Type your username first."

    def go(conn):
        cur = conn.cursor()
        cur.execute("SELECT id FROM users WHERE username = %s", (username,))
        row = cur.fetchone()
        if row is None:
            return False, "No account with that username."
        # a new request replaces any older open one for the same user
        cur.execute(
            "UPDATE password_requests SET status = 'cancelled', otp = NULL "
            "WHERE user_id = %s AND status IN ('pending', 'otp_sent')",
            (row[0],),
        )
        cur.execute("INSERT INTO password_requests (user_id) VALUES (%s)", (row[0],))
        conn.commit()
        return True, cur.lastrowid

    return _run(go, (False, "Cannot reach the database. Try again in a moment."))


def get_request(request_id):
    """The request with its username, or None."""
    if not request_id:
        return None

    def go(conn):
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT r.id, r.user_id, u.username, r.status, r.attempts, r.created_at, "
            "r.otp, r.otp_expires_at, "
            "(r.otp_expires_at IS NOT NULL AND r.otp_expires_at > NOW()) AS otp_valid "
            "FROM password_requests r JOIN users u ON u.id = r.user_id WHERE r.id = %s",
            (request_id,),
        )
        row = cur.fetchone()
        if row:
            row["otp_valid"] = bool(row["otp_valid"])
        return row

    return _run(go)


def cancel_request(request_id):
    def go(conn):
        cur = conn.cursor()
        cur.execute(
            "UPDATE password_requests SET status = 'cancelled', otp = NULL "
            "WHERE id = %s AND status IN ('pending', 'otp_sent')",
            (request_id,),
        )
        conn.commit()

    _run(go)


def reset_password(request_id, otp: str, new_password: str, confirm: str):
    """Check the OTP and set the new password. Returns (ok, message)."""
    otp = (otp or "").strip()
    if not otp:
        return False, "Enter the OTP the administrator sent you."
    if len(new_password or "") < MIN_PASSWORD_LENGTH:
        return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if new_password != confirm:
        return False, "The two passwords do not match."

    def go(conn):
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT user_id, status, otp, attempts, "
            "(otp_expires_at IS NOT NULL AND otp_expires_at > NOW()) AS valid "
            "FROM password_requests WHERE id = %s FOR UPDATE",
            (request_id,),
        )
        req = cur.fetchone()
        if req is None or req["status"] not in OPEN_STATUSES:
            return False, "This request is no longer open. Start a new one."
        if req["status"] != "otp_sent" or not req["otp"]:
            return False, "The administrator has not sent an OTP yet."
        if not req["valid"]:
            return False, "That OTP has expired. Ask the administrator for a new one."
        if req["attempts"] >= MAX_ATTEMPTS:
            return False, "Too many wrong tries. Ask the administrator for a new OTP."
        if not hmac.compare_digest(otp.encode(), req["otp"].encode()):
            cur.execute(
                "UPDATE password_requests SET attempts = attempts + 1 WHERE id = %s",
                (request_id,),
            )
            conn.commit()
            return False, "Incorrect OTP."
        # success: new password, sign out every open session, close the request
        cur.execute(
            "UPDATE users SET password_hash = %s, session_epoch = session_epoch + 1, "
            "last_seen = NULL WHERE id = %s",
            (hash_password(new_password), req["user_id"]),
        )
        cur.execute(
            "UPDATE password_requests SET status = 'completed', otp = NULL, "
            "completed_at = NOW() WHERE id = %s",
            (request_id,),
        )
        conn.commit()
        return True, "Password changed. You can now log in with your new password."

    return _run(go, (False, "Cannot reach the database. Try again in a moment."))


# ---------------------------- admin side ---------------------------- #
def generate_otp(request_id):
    """Admin: make a fresh random 6-digit OTP for an open request.
    Returns (True, otp) or (False, error_message)."""
    otp = f"{secrets.randbelow(1_000_000):06d}"

    def go(conn):
        cur = conn.cursor()
        cur.execute(
            "UPDATE password_requests SET status = 'otp_sent', otp = %s, attempts = 0, "
            "otp_expires_at = DATE_ADD(NOW(), INTERVAL %s MINUTE) "
            "WHERE id = %s AND status IN ('pending', 'otp_sent')",
            (otp, OTP_MINUTES, request_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return False, "This request is no longer open."
        return True, otp

    return _run(go, (False, "Cannot reach the database."))


def list_requests(limit: int = 50) -> list:
    """Open requests first, then the most recent finished ones."""

    def go(conn):
        cur = conn.cursor(dictionary=True)
        cur.execute(
            "SELECT r.id, r.user_id, u.username, r.status, r.created_at, "
            "(SELECT COUNT(*) FROM messages m WHERE m.request_id = r.id "
            " AND m.sender = 'user' AND m.read_at IS NULL) AS unread "
            "FROM password_requests r JOIN users u ON u.id = r.user_id "
            "ORDER BY (r.status IN ('pending', 'otp_sent')) DESC, r.id DESC LIMIT %s",
            (limit,),
        )
        return cur.fetchall()

    return _run(go, [])


def admin_badge() -> int:
    """What the admin should notice: requests still waiting for an OTP plus
    unread messages inside open requests."""

    def go(conn):
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM password_requests WHERE status = 'pending'")
        waiting = int(cur.fetchone()[0])
        cur.execute(
            "SELECT COUNT(*) FROM messages m JOIN password_requests r ON r.id = m.request_id "
            "WHERE m.sender = 'user' AND m.read_at IS NULL "
            "AND r.status IN ('pending', 'otp_sent')"
        )
        return waiting + int(cur.fetchone()[0])

    return _run(go, 0)


def delete_user_requests(user_id: int):
    def go(conn):
        cur = conn.cursor()
        cur.execute("DELETE FROM password_requests WHERE user_id = %s", (user_id,))
        conn.commit()

    _run(go)

"""
Authentication helpers: password hashing and user CRUD against MySQL.
"""

import hashlib
import hmac
import random
from mysql.connector import Error
from db import get_connection


def hash_password(password: str) -> str:
    """Simple SHA-256 hash (fine for a demo app; use bcrypt/argon2 for production)."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def username_exists(username: str) -> bool:
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM users WHERE username = %s", (username,))
        return cur.fetchone() is not None
    finally:
        conn.close()


# Sign-up is gated: on the login page, "Create account" first asks for this
# username + password. Only after they match does the real sign-up form open.
SIGNUP_GATE_USERNAME = "username"
SIGNUP_GATE_PASSWORD = "password123"

MIN_USERNAME_LENGTH = 3
MIN_PASSWORD_LENGTH = 8


def check_signup_gate(username: str, password: str) -> bool:
    return hmac.compare_digest(
        (username or "").encode("utf-8"), SIGNUP_GATE_USERNAME.encode("utf-8")
    ) & hmac.compare_digest(
        (password or "").encode("utf-8"), SIGNUP_GATE_PASSWORD.encode("utf-8")
    )


def generate_user_id(cur) -> int:
    """Random, unused 10-digit user id (e.g. 4829175306)."""
    while True:
        new_id = random.randint(1_000_000_000, 9_999_999_999)
        cur.execute("SELECT 1 FROM users WHERE id = %s", (new_id,))
        if cur.fetchone() is None:
            return new_id


def create_user(username: str, password: str, confirm_password: str = None):
    """Insert a new user with its own 10-digit id. Returns (success, message).
    Every user starts with no applicants, no messages and no dashboard data."""
    username = (username or "").strip()
    if len(username) < MIN_USERNAME_LENGTH:
        return False, f"Username must be at least {MIN_USERNAME_LENGTH} characters."
    if len(username) > 50:
        return False, "Username can be at most 50 characters."
    if len(password or "") < MIN_PASSWORD_LENGTH:
        return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
    if confirm_password is not None and password != confirm_password:
        return False, "The two passwords do not match."
    try:
        if username_exists(username):
            return False, "That username is already registered."

        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users (id, username, password_hash) VALUES (%s, %s, %s)",
                (generate_user_id(cur), username, hash_password(password)),
            )
            conn.commit()
            return True, "Account created successfully. You can now log in."
        finally:
            conn.close()
    except Error as e:
        return False, f"Database error: {e}"


def verify_user(username: str, password: str):
    """Check credentials. Returns (success: bool, message_or_user: str|dict)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                "SELECT id, username, password_hash, session_epoch "
                "FROM users WHERE username = %s",
                (username,),
            )
            user = cur.fetchone()

            if user is None:
                return False, "Incorrect username or password."

            if user["password_hash"] != hash_password(password):
                return False, "Incorrect username or password."

            # Mark the user as connected right away.
            cur.execute(
                "UPDATE users SET last_seen = NOW() WHERE id = %s", (user["id"],)
            )
            conn.commit()
        finally:
            conn.close()

        return True, {
            "id": user["id"],
            "username": user["username"],
            "epoch": user["session_epoch"],
        }
    except Error as e:
        return (
            False,
            f"Cannot reach MySQL. Start XAMPP MySQL and import database.sql. ({e})",
        )


def heartbeat(user_id: int, epoch: int) -> bool:
    """Called while a user is logged in. Refreshes their "last seen" time and
    returns False once an admin has disconnected them (session_epoch changed)
    or the account no longer exists. Database hiccups never log anyone out."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT session_epoch FROM users WHERE id = %s", (user_id,)
            )
            row = cur.fetchone()
            if row is None or row[0] != epoch:
                return False
            cur.execute("UPDATE users SET last_seen = NOW() WHERE id = %s", (user_id,))
            conn.commit()
            return True
        finally:
            conn.close()
    except Error:
        return True


def logout_user(user_id: int):
    """Mark the user as no longer connected (shows Inactive to admins)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE users SET last_seen = NULL WHERE id = %s", (user_id,))
            conn.commit()
        finally:
            conn.close()
    except Error:
        pass

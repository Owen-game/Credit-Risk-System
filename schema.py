"""
schema.py
---------
Upgrades an existing login_app_db for the admin panel, automatically, the first
time the app talks to it (same idea as loan_store's column upgrades), so nobody
has to re-import database.sql. Safe to run any number of times.

Adds:
    admins             -> admin-panel logins (separate from the `users` table)
    messages           -> admin <-> user conversations
    users.last_seen    -> presence (Active / Inactive in User management)
    branches           -> the named shelves (areas) users are filed under
    password_requests  -> "Change password" requests + the admin-generated OTP
    messages.image_path / request_id -> chat pictures, password-request chats
    users.branch       -> free-text branch / category of each user (editable)
    users.session_epoch-> bumped by "Disconnect user" to end that user's sessions
    applicants.user_id -> which user registered each applicant
"""

import threading
import time

from mysql.connector import Error

from auth import hash_password
from db import get_connection

DEFAULT_ADMIN_USERNAME = "superadmin"
DEFAULT_ADMIN_PASSWORD = "admin12345"

_lock = threading.Lock()
_ready = False
_last_failure = 0.0
RETRY_AFTER_SECONDS = 20  # after a failed attempt, do not retry on every click


def _columns(cur, table):
    cur.execute(
        "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s",
        (table,),
    )
    return {row[0] for row in cur.fetchall()}


def _upgrade(conn):
    cur = conn.cursor()

    user_cols = _columns(cur, "users")
    if not user_cols:  # database.sql has not been imported yet
        raise Error("users table not found")
    if "last_seen" not in user_cols:
        cur.execute("ALTER TABLE users ADD COLUMN last_seen DATETIME NULL")
    if "session_epoch" not in user_cols:
        cur.execute(
            "ALTER TABLE users ADD COLUMN session_epoch INT NOT NULL DEFAULT 0"
        )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS branches (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100) NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
        """
    )
    if "branch" not in user_cols:
        cur.execute("ALTER TABLE users ADD COLUMN branch VARCHAR(100) NULL")

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(50) NOT NULL UNIQUE,
            password_hash VARCHAR(255) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
        """
    )
    cur.execute("SELECT COUNT(*) FROM admins")
    if cur.fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO admins (username, password_hash) VALUES (%s, %s)",
            (DEFAULT_ADMIN_USERNAME, hash_password(DEFAULT_ADMIN_PASSWORD)),
        )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            user_id BIGINT NOT NULL,
            sender ENUM('user', 'admin') NOT NULL,
            body TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            read_at TIMESTAMP NULL DEFAULT NULL,
            INDEX idx_messages_thread (user_id, id)
        ) ENGINE=InnoDB
        """
    )

    message_cols = _columns(cur, "messages")
    if "image_path" not in message_cols:
        cur.execute("ALTER TABLE messages ADD COLUMN image_path VARCHAR(255) NULL")
    if "request_id" not in message_cols:  # set = belongs to a password-change request
        cur.execute("ALTER TABLE messages ADD COLUMN request_id BIGINT NULL")
        cur.execute("CREATE INDEX idx_messages_request ON messages (request_id)")

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS password_requests (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            user_id BIGINT NOT NULL,
            status ENUM('pending', 'otp_sent', 'completed', 'cancelled')
                NOT NULL DEFAULT 'pending',
            otp VARCHAR(6) NULL,
            otp_expires_at DATETIME NULL,
            attempts INT NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at DATETIME NULL,
            INDEX idx_pwreq_user (user_id)
        ) ENGINE=InnoDB
        """
    )

    applicant_cols = _columns(cur, "applicants")
    if applicant_cols and "user_id" not in applicant_cols:
        cur.execute("ALTER TABLE applicants ADD COLUMN user_id BIGINT NULL")
        cur.execute("CREATE INDEX idx_applicants_user ON applicants (user_id)")
        # Applicants saved before this upgrade belong to the account that was
        # being used then: the default `admin` user (else the oldest user).
        cur.execute("SELECT id FROM users WHERE username = 'admin'")
        row = cur.fetchone()
        if row is None:
            cur.execute("SELECT MIN(id) FROM users")
            row = cur.fetchone()
        if row and row[0] is not None:
            cur.execute(
                "UPDATE applicants SET user_id = %s WHERE user_id IS NULL",
                (row[0],),
            )

    conn.commit()


def ensure_schema() -> bool:
    """Run the upgrade once per server process. Returns True when done.
    A failed attempt (MySQL down, tables not imported yet) is retried at most
    every RETRY_AFTER_SECONDS, so a problem cannot slow down every click."""
    global _ready, _last_failure
    if _ready:
        return True
    if time.time() - _last_failure < RETRY_AFTER_SECONDS:
        return False
    with _lock:
        if _ready:
            return True
        try:
            conn = get_connection()
        except Error:
            _last_failure = time.time()
            return False
        try:
            _upgrade(conn)
            _ready = True
        except Exception:  # MySQL errors and anything unexpected: keep the app usable
            _last_failure = time.time()
            return False
        finally:
            conn.close()
    return _ready

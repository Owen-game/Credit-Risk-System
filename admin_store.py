"""
admin_store.py
--------------
Database helpers for the admin panel (/admin67): admin login, the user list
shown in User management, and disconnecting users.
"""

from mysql.connector import Error

from auth import hash_password
from db import get_connection

# A user counts as Active if their open session pinged the server this recently.
ONLINE_WINDOW_SECONDS = 45


def verify_admin(username: str, password: str):
    """Returns (True, {"id", "username"}) or (False, error_message)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                "SELECT id, username, password_hash FROM admins WHERE username = %s",
                (username,),
            )
            admin = cur.fetchone()
        finally:
            conn.close()
        if admin is None or admin["password_hash"] != hash_password(password):
            return False, "Incorrect username or password."
        return True, {"id": admin["id"], "username": admin["username"]}
    except Error as e:
        return False, f"Cannot reach MySQL. Start XAMPP MySQL and import database.sql. ({e})"


def _like_pattern(text: str) -> str:
    escaped = text.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


NO_BRANCH = "(No branch)"


def clean_branch(branch) -> str:
    """Branch names are free text: trim, collapse spaces, cap the length."""
    return " ".join(str(branch or "").split())[:100]


def create_branch(name: str):
    """Create an empty shelf. Returns (ok, message)."""
    name = clean_branch(name)
    if not name:
        return False, "Type a branch name first."
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM branches WHERE name = %s", (name,))
            if cur.fetchone():
                return False, f'The branch "{name}" already exists.'
            cur.execute("INSERT INTO branches (name) VALUES (%s)", (name,))
            conn.commit()
            return True, f'Branch "{name}" created.'
        finally:
            conn.close()
    except Error as e:
        return False, f"Could not create the branch ({e})."


def delete_branch(name: str) -> None:
    """Remove the shelf; its users stay, they just have no branch any more."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE users SET branch = NULL WHERE branch = %s", (name,))
            cur.execute("DELETE FROM branches WHERE name = %s", (name,))
            conn.commit()
        finally:
            conn.close()
    except Error:
        pass


def add_user_to_branch(username: str, branch: str):
    """File an existing user (by exact username) on a shelf. Returns (ok, message)."""
    username = (username or "").strip()
    if not username:
        return False, "Type a username first."
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE users SET branch = %s WHERE username = %s", (branch, username))
            conn.commit()
            if cur.rowcount == 0:
                cur.execute("SELECT 1 FROM users WHERE username = %s", (username,))
                if cur.fetchone() is None:
                    return False, f'No user named "{username}".'
            return True, f'{username} added to "{branch}".'
        finally:
            conn.close()
    except Error as e:
        return False, f"Could not add the user ({e})."


def branch_members(branch: str) -> list:
    try:
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                "SELECT id, username, "
                "(last_seen IS NOT NULL AND TIMESTAMPDIFF(SECOND, last_seen, NOW()) <= %s) AS is_active "
                "FROM users WHERE branch = %s ORDER BY username",
                (ONLINE_WINDOW_SECONDS, branch),
            )
            rows = cur.fetchall()
            for r in rows:
                r["is_active"] = bool(r["is_active"])
            return rows
        finally:
            conn.close()
    except Error:
        return []


def list_branches() -> list:
    """Every branch name currently in use (for the suggestions / filter)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT name FROM branches "
                "UNION SELECT branch FROM users WHERE branch IS NOT NULL AND branch <> '' "
                "ORDER BY 1"
            )
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()
    except Error:
        return []


def set_branch(user_ids, branch: str) -> int:
    """Move users into a branch (typed text; the shelf is created if new)."""
    user_ids = [int(i) for i in user_ids]
    if not user_ids:
        return 0
    branch = clean_branch(branch) or None
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            if branch:
                cur.execute("INSERT IGNORE INTO branches (name) VALUES (%s)", (branch,))
            marks = ", ".join(["%s"] * len(user_ids))
            cur.execute(
                f"UPDATE users SET branch = %s WHERE id IN ({marks})",
                [branch, *user_ids],
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
    except Error:
        return 0


def list_users(search: str = "", page: int = 1, page_size: int = 10, branch: str = ""):
    """Returns (rows, total_matching). Each row: id, username, branch, created_at,
    is_active, total_applicants, unread (messages from that user not yet read).
    `branch` filters to one branch ("" = all, NO_BRANCH = users without one)."""
    search = (search or "").strip()
    conds, params = [], []
    if search:
        conds.append("(u.username LIKE %s ESCAPE '!' OR CAST(u.id AS CHAR) = %s)")
        params += [_like_pattern(search), search]
    if branch == NO_BRANCH:
        conds.append("(u.branch IS NULL OR u.branch = '')")
    elif branch:
        conds.append("u.branch = %s")
        params.append(branch)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(f"SELECT COUNT(*) AS n FROM users u {where}", params)
            total = int(cur.fetchone()["n"])
            cur.execute(
                f"""
                SELECT u.id, u.username, u.branch, u.created_at,
                    (u.last_seen IS NOT NULL
                     AND TIMESTAMPDIFF(SECOND, u.last_seen, NOW()) <= %s) AS is_active,
                    (SELECT COUNT(*) FROM applicants a
                     WHERE a.user_id = u.id) AS total_applicants,
                    (SELECT COUNT(*) FROM messages m
                     WHERE m.user_id = u.id AND m.sender = 'user'
                       AND m.read_at IS NULL AND m.request_id IS NULL) AS unread
                FROM users u {where}
                ORDER BY u.created_at DESC, u.id DESC
                LIMIT %s OFFSET %s
                """,
                [ONLINE_WINDOW_SECONDS, *params, page_size, (page - 1) * page_size],
            )
            rows = cur.fetchall()
            for r in rows:
                r["is_active"] = bool(r["is_active"])
            return rows, total
        finally:
            conn.close()
    except Error:
        return [], 0


def username_map() -> dict:
    """{user id: username} for every account."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT id, username FROM users")
            return {row[0]: row[1] for row in cur.fetchall()}
        finally:
            conn.close()
    except Error:
        return {}


def get_user(user_id: int):
    try:
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                "SELECT id, username, branch, created_at FROM users WHERE id = %s", (user_id,)
            )
            return cur.fetchone()
        finally:
            conn.close()
    except Error:
        return None


def disconnect_users(user_ids) -> int:
    """End every open session of these users. They are signed out within a few
    seconds and can log in again. Returns how many accounts were updated."""
    user_ids = [int(i) for i in user_ids]
    if not user_ids:
        return 0
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            marks = ", ".join(["%s"] * len(user_ids))
            cur.execute(
                "UPDATE users SET session_epoch = session_epoch + 1, "
                f"last_seen = NULL WHERE id IN ({marks})",
                user_ids,
            )
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
    except Error:
        return 0


def delete_user(user_id: int) -> bool:
    """Permanently delete an account and everything it owns: applicants (and
    their uploaded documents), messages (and pictures), password requests.
    Any open session of that user ends within a few seconds."""
    import loan_store
    import messages
    import password_reset

    user_id = int(user_id)
    try:
        loan_store.delete_all_applicants(user_id)
        messages.delete_user_messages(user_id)
        password_reset.delete_user_requests(user_id)
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
    except Error:
        return False

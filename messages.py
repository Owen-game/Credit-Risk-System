"""
messages.py
-----------
Admin <-> user conversations. One normal thread per user, plus one small thread
per password-change request (`request_id` set) so a user who cannot log in can
still talk to the admin. A message has text and/or one picture.
`read_at` is set when the other side opens the thread.
"""

import io
import os
import uuid

from mysql.connector import Error

from db import get_connection

MAX_LENGTH = 2000
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_TYPES = ["png", "jpg", "jpeg", "webp"]

UPLOAD_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "uploads")
CHAT_DIR = os.path.join(UPLOAD_ROOT, "chat")


# ------------------------------------------------------------------ #
# Pictures
# ------------------------------------------------------------------ #
def save_chat_image(uploaded_file):
    """Validate + store a chat picture (shrunk, saved as JPEG).
    Returns (True, relative_path) or (False, error_message)."""
    data = uploaded_file.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        return False, "That picture is too large (max 5 MB)."
    try:
        from PIL import Image, ImageOps

        img = Image.open(io.BytesIO(data))
        img.load()
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            background = Image.new("RGB", img.size, (255, 255, 255))
            background.paste(img, mask=img.split()[-1])
            img = background
        else:
            img = img.convert("RGB")
        img.thumbnail((1280, 1280))
        os.makedirs(CHAT_DIR, exist_ok=True)
        name = f"{uuid.uuid4().hex}.jpg"
        img.save(os.path.join(CHAT_DIR, name), "JPEG", quality=85)
        return True, f"chat/{name}"
    except Exception:
        return False, "That file is not a valid picture."


def chat_image_bytes(rel_path):
    """Bytes of a stored chat picture, or None (missing / outside the folder)."""
    if not rel_path:
        return None
    root = os.path.abspath(CHAT_DIR)
    full = os.path.abspath(os.path.join(UPLOAD_ROOT, rel_path))
    if not full.startswith(root + os.sep) or not os.path.isfile(full):
        return None
    try:
        with open(full, "rb") as f:
            return f.read()
    except OSError:
        return None


def _delete_chat_image(rel_path):
    root = os.path.abspath(CHAT_DIR)
    full = os.path.abspath(os.path.join(UPLOAD_ROOT, rel_path or ""))
    if rel_path and full.startswith(root + os.sep):
        try:
            os.remove(full)
        except OSError:
            pass


# ------------------------------------------------------------------ #
# Messages
# ------------------------------------------------------------------ #
def send_message(user_id: int, sender: str, body: str, image_path=None, request_id=None):
    """Returns (ok, error_message). sender is 'user' or 'admin'."""
    if sender not in ("user", "admin"):
        return False, "Unknown sender."
    body = (body or "").strip()
    if not body and not image_path:
        return False, "Type a message first."
    if len(body) > MAX_LENGTH:
        return False, f"Messages can be at most {MAX_LENGTH} characters."
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO messages (user_id, sender, body, image_path, request_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (user_id, sender, body, image_path, request_id),
            )
            conn.commit()
            return True, ""
        finally:
            conn.close()
    except Error as e:
        return False, f"Could not send the message ({e})."


def get_thread(user_id: int, limit: int = 100, request_id=None) -> list:
    """The latest `limit` messages of a thread, oldest first. `request_id`
    None = the user's normal thread, otherwise that password request's chat."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(
                "SELECT id, sender, body, image_path, created_at FROM ("
                "  SELECT id, sender, body, image_path, created_at FROM messages "
                "  WHERE user_id = %s AND request_id <=> %s ORDER BY id DESC LIMIT %s"
                ") t ORDER BY id ASC",
                (user_id, request_id, limit),
            )
            return cur.fetchall()
        finally:
            conn.close()
    except Error:
        return []


def mark_read(user_id: int, reader: str, request_id=None):
    """`reader` opened the thread: everything the other side sent is now read."""
    other = "admin" if reader == "user" else "user"
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "UPDATE messages SET read_at = NOW() "
                "WHERE user_id = %s AND sender = %s AND read_at IS NULL "
                "AND request_id <=> %s",
                (user_id, other, request_id),
            )
            conn.commit()
        finally:
            conn.close()
    except Error:
        pass


def unread_for_user(user_id: int) -> int:
    """Admin messages this user has not opened yet (normal thread only)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM messages "
                "WHERE user_id = %s AND sender = 'admin' AND read_at IS NULL "
                "AND request_id IS NULL",
                (user_id,),
            )
            return int(cur.fetchone()[0])
        finally:
            conn.close()
    except Error:
        return 0


def unread_total_for_admin() -> int:
    """User messages no admin has opened yet (all users, normal threads)."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM messages "
                "WHERE sender = 'user' AND read_at IS NULL AND request_id IS NULL"
            )
            return int(cur.fetchone()[0])
        finally:
            conn.close()
    except Error:
        return 0


def delete_user_messages(user_id: int):
    """Remove every message of a user (all threads) and the pictures in them."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT image_path FROM messages WHERE user_id = %s AND image_path IS NOT NULL",
                (user_id,),
            )
            paths = [r[0] for r in cur.fetchall()]
            cur.execute("DELETE FROM messages WHERE user_id = %s", (user_id,))
            conn.commit()
        finally:
            conn.close()
        for path in paths:
            _delete_chat_image(path)
    except Error:
        pass


def delete_thread(user_id: int, request_id=None) -> bool:
    """Delete one conversation (the user's normal thread, or one password
    request's chat) together with its pictures. Returns True on success."""
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT image_path FROM messages "
                "WHERE user_id = %s AND request_id <=> %s AND image_path IS NOT NULL",
                (user_id, request_id),
            )
            paths = [r[0] for r in cur.fetchall()]
            cur.execute(
                "DELETE FROM messages WHERE user_id = %s AND request_id <=> %s",
                (user_id, request_id),
            )
            conn.commit()
        finally:
            conn.close()
        for path in paths:
            _delete_chat_image(path)
        return True
    except Error:
        return False

"""
Database connection helper for login + applicants.

Talks to the MySQL server bundled with XAMPP. Import database.sql first
to create login_app_db with the users and applicants tables.

Default XAMPP MySQL: 127.0.0.1:3306, user root, blank password.
Adjust DB_CONFIG if your setup differs.

Speed: the app runs many small queries per click. Opening a brand-new MySQL
connection for each of them is slow (on Windows, "localhost" can add about a
second per connection because it tries IPv6 first), so connections come from a
small pool and are reused. Code still does `conn = get_connection()` ...
`conn.close()` - close() just hands the connection back to the pool.
"""

import threading

import mysql.connector
from mysql.connector.pooling import MySQLConnectionPool, PoolError


DB_CONFIG = {
    "host": "127.0.0.1",     # not "localhost": avoids the slow IPv6 lookup on Windows
    "port": 3306,
    "user": "root",
    "password": "",          # default XAMPP MySQL root password is blank
    "database": "login_app_db",
    # No short time limit here on purpose: this value also limits how long a single
    # query may take, and slow ones (first-start upgrades, XAMPP on a slow disk)
    # then failed with "3024 The Read Operation timed out".
}

POOL_SIZE = 8

_pool = None
_pool_lock = threading.Lock()


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = MySQLConnectionPool(
                    pool_name="loan_app_pool", pool_size=POOL_SIZE, **DB_CONFIG
                )
    return _pool


def get_connection():
    """Return a MySQL connection (from the pool). Raises on failure."""
    try:
        return _get_pool().get_connection()
    except PoolError:
        # every pooled connection is busy: open a one-off connection instead
        return mysql.connector.connect(**DB_CONFIG)



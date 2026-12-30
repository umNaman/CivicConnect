"""
Dual-database connection layer for CivicConnect.

Supports local SQLite (default when DATABASE_URL is unset) and production
PostgreSQL (e.g., Neon) configured via the DATABASE_URL environment variable.
"""

import atexit
import os
import sqlite3
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from flask import g, has_app_context

DEFAULT_SQLITE_PATH = os.path.join(os.path.dirname(__file__), 'civic.db')

_pg_pool = None


def get_database_url():
    """Return configured PostgreSQL DATABASE_URL, or None for SQLite."""
    url = (os.environ.get('DATABASE_URL') or '').strip()
    if not url:
        return None
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url


def is_postgres():
    """Return True when configured to use PostgreSQL via DATABASE_URL."""
    url = get_database_url()
    return bool(url and url.startswith('postgresql://'))


def get_sqlite_path():
    """Return the SQLite database file path."""
    return os.environ.get('DB_PATH', DEFAULT_SQLITE_PATH)


def _normalize_pg_url(url):
    """Ensure sslmode=require is set for hosted PostgreSQL unless already specified."""
    parsed = urlparse(url)
    query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if 'sslmode' not in query_params:
        query_params['sslmode'] = 'require'
    new_query = urlencode(query_params)
    return urlunparse(parsed._replace(query=new_query))


def _get_pg_pool():
    """Lazily initialize and return the psycopg connection pool."""
    global _pg_pool
    if _pg_pool is not None:
        return _pg_pool

    url = get_database_url()
    if not url:
        raise RuntimeError('DATABASE_URL is not configured for PostgreSQL.')

    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    conninfo = _normalize_pg_url(url)
    _pg_pool = ConnectionPool(
        conninfo=conninfo,
        min_size=1,
        max_size=5,
        kwargs={'row_factory': dict_row},
        check=ConnectionPool.check_connection,
        open=True,
    )
    atexit.register(close_pool)
    return _pg_pool


def close_pool():
    """Close the PostgreSQL connection pool on shutdown."""
    global _pg_pool
    if _pg_pool is not None:
        try:
            _pg_pool.close()
        except Exception:
            pass
        _pg_pool = None


def ph():
    """Return the parameter placeholder for the active database engine."""
    return '%s' if is_postgres() else '?'


def get_integrity_error_types():
    """Return tuple of database IntegrityError classes for the active backend."""
    if is_postgres():
        import psycopg
        return (psycopg.IntegrityError,)
    return (sqlite3.IntegrityError,)


def insert_returning_id(conn, sql, params=()):
    """Execute an INSERT ... RETURNING id statement and return the new row id."""
    row = conn.execute(sql, params).fetchone()
    return row['id']


def table_has_column(conn, table_name, column_name):
    """Check whether a column exists on a table in SQLite or PostgreSQL."""
    if is_postgres():
        row = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s AND column_name = %s
            """,
            (table_name, column_name),
        ).fetchone()
        return row is not None
    cols = [r['name'] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()]
    return column_name in cols


def execute_ddl_statements(conn, statements):
    """Execute a sequence of DDL statements portably on SQLite or PostgreSQL."""
    for stmt in statements:
        stmt_clean = stmt.strip()
        if stmt_clean:
            conn.execute(stmt_clean)


class _ManagedConnection:
    """Idempotent connection wrapper that guarantees single close/pool-return."""

    def __init__(self, raw_conn, postgres):
        self._conn = raw_conn
        self._postgres = postgres
        self._closed = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._postgres:
            pool = _get_pg_pool()
            pool.putconn(self._conn)
        else:
            self._conn.close()


def get_connection():
    """Open or acquire a managed database connection for the active backend."""
    if is_postgres():
        pool = _get_pg_pool()
        wrapped = _ManagedConnection(pool.getconn(), postgres=True)
    else:
        conn = sqlite3.connect(get_sqlite_path())
        conn.row_factory = sqlite3.Row
        wrapped = _ManagedConnection(conn, postgres=False)

    if has_app_context():
        conns = g.get('_open_db_conns')
        if conns is None:
            conns = []
            g._open_db_conns = conns
        conns.append(wrapped)
    return wrapped


def release_connection(conn):
    """Safely close a SQLite connection or return a PostgreSQL connection to the pool."""
    if conn is None:
        return
    conn.close()


@contextmanager
def db_session():
    """Context manager yielding a database connection and guaranteeing cleanup."""
    conn = get_connection()
    try:
        yield conn
    finally:
        release_connection(conn)


def get_request_db():
    """Return a request-scoped database connection stored on flask.g."""
    if 'db_conn' not in g:
        g.db_conn = get_connection()
    return g.db_conn


def init_app(app):
    """Register Flask teardown handler to close any open request-scoped connections."""
    @app.teardown_appcontext
    def _close_request_db(exception=None):
        g.pop('db_conn', None)
        conns = g.pop('_open_db_conns', None) or []
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass

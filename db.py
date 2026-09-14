import sqlite3
import os
import json
import urllib.parse
from dotenv import load_dotenv

load_dotenv()  # Load environment variables if .env exists

DATABASE_URL = os.environ.get("DATABASE_URL", "")
if not DATABASE_URL:
    # Default to sqlite
    DB_PATH = os.path.join(os.path.dirname(__file__), 'data', 'app.db')
    DATABASE_URL = f"sqlite:///{DB_PATH}"

def convert_placeholders(query):
    """
    Safely converts SQLite '?' placeholders to PostgreSQL '%s' placeholders,
    ignoring any '?' characters inside string literals.
    """
    out = []
    in_single = False
    in_double = False
    i = 0
    n = len(query)
    while i < n:
        c = query[i]
        if c == "'" and not in_double:
            in_single = not in_single
            out.append(c)
        elif c == '"' and not in_single:
            in_double = not in_double
            out.append(c)
        elif c == '?' and not in_single and not in_double:
            out.append('%s')
        else:
            out.append(c)
        i += 1
    return "".join(out)

class PostgresWrapper:
    def __init__(self, conn):
        self.conn = conn
        self._is_broken = False

    def execute(self, query, params=()):
        import psycopg2.extras
        import psycopg2
        try:
            cur = self.conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
            converted_query = convert_placeholders(query)
            cur.execute(converted_query, params)
            return cur
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            self._is_broken = True
            raise
        
    def cursor(self):
        import psycopg2.extras
        return self.conn.cursor(cursor_factory=psycopg2.extras.DictCursor)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        global _pg_pool, _conn_last_used
        if '_pg_pool' in globals() and _pg_pool:
            conn_id = id(self.conn)
            if self._is_broken or getattr(self.conn, 'closed', 0) != 0:
                _conn_last_used.pop(conn_id, None)
                _pg_pool.putconn(self.conn, close=True)
                return

            try:
                import psycopg2.extensions
                # Rollback uncommitted transactions to return connection to clean IDLE state
                if getattr(self.conn, 'status', None) != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                    self.conn.rollback()
            except Exception:
                self._is_broken = True

            if self._is_broken or getattr(self.conn, 'closed', 0) != 0:
                _conn_last_used.pop(conn_id, None)
                _pg_pool.putconn(self.conn, close=True)
            else:
                import time
                _conn_last_used[conn_id] = time.time()
                _pg_pool.putconn(self.conn)
        else:
            self.conn.close()

_pg_pool = None
_conn_last_used = {}

def get_db():
    if DATABASE_URL.startswith("postgresql://") or DATABASE_URL.startswith("postgres://"):
        import psycopg2.pool
        import psycopg2.extras
        import psycopg2
        import time
        global _pg_pool, _conn_last_used
        if _pg_pool is None:
            _pg_pool = psycopg2.pool.ThreadedConnectionPool(1, 20, DATABASE_URL)
            
        last_exception = None
        now = time.time()
        for _ in range(3):
            conn = _pg_pool.getconn()
            conn_id = id(conn)
            if getattr(conn, 'closed', 0) != 0:
                _conn_last_used.pop(conn_id, None)
                _pg_pool.putconn(conn, close=True)
                last_exception = psycopg2.OperationalError("Connection natively closed")
                continue

            last_used = _conn_last_used.get(conn_id)
            # If connection was verified and cleanly returned within 15 seconds, reuse immediately
            if last_used is not None and (now - last_used) <= 15.0:
                return PostgresWrapper(conn)

            # Otherwise (idle > 15s or freshly created), perform active health check ping
            try:
                cur = conn.cursor()
                try:
                    cur.execute('SELECT 1')
                finally:
                    cur.close()
                conn.rollback()
                _conn_last_used[conn_id] = time.time()
                return PostgresWrapper(conn)
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as e:
                _conn_last_used.pop(conn_id, None)
                _pg_pool.putconn(conn, close=True)
                last_exception = e
                
        raise last_exception or psycopg2.OperationalError("Failed to acquire a healthy connection from the pool")
    else:
        # SQLite
        path = DATABASE_URL.replace("sqlite:///", "")
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

def init_db():
    conn = get_db()
    
    is_postgres = DATABASE_URL.startswith("postgres")
    
    # In Postgres, we use SERIAL or BIGSERIAL for auto-increment
    # In SQLite we use INTEGER PRIMARY KEY AUTOINCREMENT
    autoincrement_sql = "SERIAL PRIMARY KEY" if is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    
    # Users
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS users (
            username TEXT PRIMARY KEY,
            name TEXT,
            email TEXT,
            password_hash TEXT NOT NULL,
            is_active {"INTEGER" if is_postgres else "INTEGER"} DEFAULT 1,
            is_admin {"INTEGER" if is_postgres else "INTEGER"} DEFAULT 0,
            allowed_tests TEXT DEFAULT '[]',
            allowed_all_tests {"INTEGER" if is_postgres else "INTEGER"} DEFAULT 0
        )
    ''')

    # Active Sessions
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS active_sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            test_id TEXT,
            started_at {"BIGINT" if is_postgres else "INTEGER"} NOT NULL,
            last_activity {"BIGINT" if is_postgres else "INTEGER"} NOT NULL,
            ip_address TEXT,
            user_agent TEXT
        )
    ''')
    
    # Attempts
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS attempts (
            attempt_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            test_id TEXT NOT NULL,
            started_at {"BIGINT" if is_postgres else "INTEGER"} NOT NULL,
            submitted_at {"BIGINT" if is_postgres else "INTEGER"},
            status TEXT NOT NULL,
            score REAL DEFAULT 0,
            max_score REAL DEFAULT 0,
            accuracy REAL DEFAULT 0,
            answers_json TEXT,
            result_json TEXT
        )
    ''')
    
    # Bookmarks
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS bookmarks (
            user_id TEXT NOT NULL,
            test_id TEXT NOT NULL,
            question_index INTEGER NOT NULL,
            PRIMARY KEY (user_id, test_id, question_index)
        )
    ''')
    
    # Audit Log
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS audit_log (
            id {autoincrement_sql},
            timestamp {"BIGINT" if is_postgres else "INTEGER"} NOT NULL,
            admin_id TEXT NOT NULL,
            action TEXT NOT NULL,
            target_user TEXT,
            details TEXT
        )
    ''')
    
    # Provider Access
    conn.execute(f'''
        CREATE TABLE IF NOT EXISTS provider_access (
            user_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            year TEXT NOT NULL,
            granted_at {"BIGINT" if is_postgres else "INTEGER"} NOT NULL,
            PRIMARY KEY (user_id, provider, year)
        )
    ''')
    
    # Indexes based on EXPLAIN QUERY PLAN
    conn.execute('CREATE INDEX IF NOT EXISTS idx_attempts_user_status_started ON attempts(user_id, status, started_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_attempts_user_test_status ON attempts(user_id, test_id, status)')
    
    # Missing V4 profile indices
    conn.execute('CREATE INDEX IF NOT EXISTS idx_active_sessions_user ON active_sessions(user_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_attempts_user_started ON attempts(user_id, started_at)')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_users_lower_username ON users(LOWER(username))')
    
    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Database initialized.")

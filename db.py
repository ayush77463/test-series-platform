import sqlite3
import os
import json

DB_PATH = os.path.join(os.path.dirname(__file__), 'data', 'app.db')

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    
    # Active Sessions
    c.execute('''
        CREATE TABLE IF NOT EXISTS active_sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            test_id TEXT,
            started_at INTEGER NOT NULL,
            last_activity INTEGER NOT NULL,
            ip_address TEXT,
            user_agent TEXT
        )
    ''')
    
    # Attempts
    c.execute('''
        CREATE TABLE IF NOT EXISTS attempts (
            attempt_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            test_id TEXT NOT NULL,
            started_at INTEGER NOT NULL,
            submitted_at INTEGER,
            status TEXT NOT NULL,
            score REAL DEFAULT 0,
            max_score REAL DEFAULT 0,
            accuracy REAL DEFAULT 0,
            answers_json TEXT,
            result_json TEXT
        )
    ''')
    
    # Audit Log
    c.execute('''
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp INTEGER NOT NULL,
            admin_id TEXT NOT NULL,
            action TEXT NOT NULL,
            target_user TEXT,
            details TEXT
        )
    ''')
    
    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Database initialized.")

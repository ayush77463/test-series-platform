"""
Phoenix V4 — Explicit User Interaction Telemetry Schema Setup
============================================================
This script manually provisions the `user_interaction_events` table
and required indexes for Phoenix V4 User Intelligence.

Rule:
V4 never performs implicit DDL on startup or production request flows.
This script is the explicit, controlled mechanism for table provisioning.

Usage:
    python scripts/setup_v4_telemetry.py
"""

import os
import sys

# Ensure repository root is on sys.path
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import db

def setup_telemetry_schema():
    print("Connecting to database via db.get_db()...")
    conn = db.get_db()
    
    is_postgres = bool(db.DATABASE_URL.startswith("postgresql://") or db.DATABASE_URL.startswith("postgres://"))
    print(f"Database dialect: {'PostgreSQL' if is_postgres else 'SQLite'}")
    
    autoincrement_sql = "SERIAL PRIMARY KEY" if is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    timestamp_type = "BIGINT" if is_postgres else "INTEGER"
    
    table_sql = f"""
    CREATE TABLE IF NOT EXISTS user_interaction_events (
        id {autoincrement_sql},
        user_id TEXT,
        session_id TEXT,
        visitor_id TEXT,
        event_type TEXT NOT NULL,
        timestamp {timestamp_type} NOT NULL,
        page TEXT,
        metadata_json TEXT,
        ip_address TEXT,
        user_agent TEXT,
        event_source TEXT DEFAULT 'OBSERVED',
        created_at {timestamp_type} NOT NULL
    );
    """
    
    print("Provisioning `user_interaction_events` table...")
    conn.execute(table_sql)
    
    print("Creating performance indexes...")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uie_user_time ON user_interaction_events(user_id, timestamp);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uie_session ON user_interaction_events(session_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uie_event_time ON user_interaction_events(event_type, timestamp);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uie_visitor ON user_interaction_events(visitor_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_uie_created_at ON user_interaction_events(created_at);")
    
    conn.commit()
    conn.close()
    print("Telemetry schema setup complete! Table `user_interaction_events` is ready.")

if __name__ == "__main__":
    setup_telemetry_schema()

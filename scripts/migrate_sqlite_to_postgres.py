import sqlite3
import psycopg2
import psycopg2.extras
import os
from dotenv import load_dotenv

load_dotenv()

SQLITE_DB = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'app.db')
POSTGRES_URL = os.environ.get('DATABASE_URL')

def migrate():
    print("Starting migration from SQLite to PostgreSQL...")
    if not POSTGRES_URL or not POSTGRES_URL.startswith("postgres"):
        print("Error: DATABASE_URL must be a valid PostgreSQL connection string in .env")
        return

    print(f"Connecting to SQLite: {SQLITE_DB}")
    sqlite_conn = sqlite3.connect(SQLITE_DB)
    sqlite_conn.row_factory = sqlite3.Row
    sqlite_cur = sqlite_conn.cursor()

    print(f"Connecting to PostgreSQL: {POSTGRES_URL}")
    pg_conn = psycopg2.connect(POSTGRES_URL)
    pg_cur = pg_conn.cursor()

    # Tables to migrate
    tables = ['active_sessions', 'attempts', 'audit_log']

    for table in tables:
        print(f"\nMigrating table: {table}")
        
        sqlite_cur.execute(f"SELECT * FROM {table}")
        rows = sqlite_cur.fetchall()
        print(f"Found {len(rows)} records in SQLite.")
        
        if not rows:
            print("Skipping empty table.")
            continue
            
        columns = list(rows[0].keys())
        cols_str = ', '.join(columns)
        placeholders = ', '.join(['%s'] * len(columns))
        
        # Optionally TRUNCATE first, or assume fresh database
        pg_cur.execute(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE")
        
        insert_query = f"INSERT INTO {table} ({cols_str}) VALUES ({placeholders})"
        for row in rows:
            values = [row[c] for c in columns]
            pg_cur.execute(insert_query, values)
            
        pg_cur.execute(f"SELECT COUNT(*) FROM {table}")
        pg_count = pg_cur.fetchone()[0]
        print(f"Verified {pg_count} records in PostgreSQL.")
        
        if pg_count != len(rows):
            print(f"WARNING: Row count mismatch for {table}!")

    pg_conn.commit()
    sqlite_conn.close()
    pg_conn.close()
    print("\nMigration completed successfully. SQLite database was completely untouched.")

if __name__ == '__main__':
    migrate()

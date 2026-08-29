import db
conn = db.get_db()
if db.DATABASE_URL.startswith('postgres'):
    conn.execute("SELECT setval(pg_get_serial_sequence('audit_log', 'id'), (SELECT MAX(id) FROM audit_log));")
    conn.commit()
    print("Sequence reset!")

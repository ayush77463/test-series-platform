import db
conn = db.get_db()
cur = conn.cursor()
cur.execute('SELECT current_database(), current_user, inet_server_addr(), inet_server_port()')
print("DATABASE IDENTITY:", cur.fetchone())
conn.close()

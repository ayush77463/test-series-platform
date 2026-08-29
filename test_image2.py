import urllib.request
import time
import os
import subprocess
import sqlite3
import uuid

# Inject session
conn = sqlite3.connect('data/database.db')
c = conn.cursor()
sess_id = str(uuid.uuid4())
c.execute("INSERT INTO active_sessions (session_id, user_id, started_at, last_activity, ip_address, user_agent) VALUES (?, 'admin', ?, ?, '127.0.0.1', 'test')", (sess_id, int(time.time()), int(time.time())))
conn.commit()
conn.close()

proc = subprocess.Popen(['.\\.venv\\Scripts\\python.exe', 'app.py'], env=dict(os.environ, FLASK_ENV='production'))
time.sleep(3)

try:
    base = 'http://127.0.0.1:5000'
    opener = urllib.request.build_opener()
    opener.addheaders.append(('Cookie', f'session={sess_id}'))

    # I can't just set the session cookie to the DB session_id, because Flask uses signed cookies for session.
    # Wait, the auth system uses the Flask session object session['user_id'] = username.
    # So creating active_sessions in DB does NOT authenticate the user if the signed cookie is missing!
    

import requests
import time
import os
import subprocess
import re

# We will test both sqlite and postgres
for db_url in [None, 'postgres://layerbase']:
    env = dict(os.environ, FLASK_ENV='development')
    if db_url:
        # Actually I can't test Postgres easily unless I have the connection string.
        # But wait, SQLite is enough if the syntax is wrong!
        pass

proc = subprocess.Popen(['.\\.venv\\Scripts\\python.exe', 'app.py'], env=dict(os.environ, FLASK_ENV='development'))
time.sleep(3)

try:
    session = requests.Session()
    base = 'http://127.0.0.1:5000'
    
    res = session.get(f'{base}/login')
    csrf_match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', res.text)
    csrf_token = csrf_match.group(1) if csrf_match else ''
    
    login_data = {
        'username': 'admin',
        'password': 'password',
        'csrf_token': csrf_token
    }
    res = session.post(f'{base}/login', data=login_data)
    print("Login status:", res.status_code)
    
    res = session.post(f'{base}/master-controls/user/testuser/set_all_access', data={'grant': 'true', 'csrf_token': csrf_token})
    print("Set all access status:", res.status_code)
    if res.status_code == 500:
        print("ERROR 500!")
        print(res.text[:1000])
finally:
    proc.terminate()

import requests
import time
import os
import subprocess
import re

proc = subprocess.Popen(['.\\.venv\\Scripts\\python.exe', 'app.py'], env=dict(os.environ, FLASK_ENV='production'))
time.sleep(3)

try:
    session = requests.Session()
    base = 'http://127.0.0.1:5000'
    
    # 1. Get login page to grab CSRF token
    res = session.get(f'{base}/login')
    csrf_match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', res.text)
    csrf_token = csrf_match.group(1) if csrf_match else ''
    
    # 2. Login
    login_data = {
        'username': 'testuser',
        'password': 'password',
        'csrf_token': csrf_token
    }
    res = session.post(f'{base}/login', data=login_data)
    print("Login status:", res.status_code)
    
    # 3. Request an image using url encoding
    import urllib.parse
    test_path = urllib.parse.quote('CSE 2027-Full Test-1 (Mock test-1)/01_Aptitude/assets/115fbe80ae35.png')
    img_url = f'{base}/questions/{test_path}'
    print("Fetching image:", img_url)
    
    res = session.get(img_url)
    print("Image fetch status:", res.status_code)
    print("Content length:", len(res.content))
    
finally:
    proc.terminate()

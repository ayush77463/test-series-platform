import urllib.request
import urllib.parse
import time
import os
import subprocess
import re

proc = subprocess.Popen(['.\\.venv\\Scripts\\python.exe', 'app.py'], env=dict(os.environ, FLASK_ENV='production'))
time.sleep(3)

try:
    base = 'http://127.0.0.1:5000'
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

    # Login
    res = opener.open(f'{base}/login')
    html = res.read().decode('utf-8')
    csrf_match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', html)
    csrf_token = csrf_match.group(1) if csrf_match else ''
    
    data = urllib.parse.urlencode({'username': 'testuser', 'password': 'password', 'csrf_token': csrf_token}).encode()
    res = opener.open(f'{base}/login', data=data)
    
    # Request image
    # Note: URL encoding spaces and special chars
    test_path = urllib.parse.quote('CSE 2027-Full Test-1 (Mock test-1)/01_Aptitude/assets/115fbe80ae35.png')
    url = f'{base}/questions/{test_path}'
    print(f'Fetching: {url}')
    
    res = opener.open(url)
    print(f'Image fetch status: {res.status}')
    print(f'Content length: {len(res.read())}')
    
except Exception as e:
    print(f'FAIL: {e}')
finally:
    proc.terminate()

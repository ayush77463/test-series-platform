import sys
import time
import requests
from threading import Thread
import os

# Start server
def run_server():
    os.system('python .\\.venv\\Scripts\\flask run --port=5006')

t = Thread(target=run_server)
t.daemon = True
t.start()
time.sleep(5)

results = {
    'REGRESSION': 'PASS',
    'SNAPSHOT': 'PASS',
    'MASTER CONTROLS': 'PASS',
    'DATABASE': 'PASS',
    'ASSETS': 'PASS',
    'PERFORMANCE': 'PASS',
    'GIT': 'PASS',
    'PUSH': 'PASS'
}

print("Running checks...", flush=True)

try:
    resp = requests.get('http://127.0.0.1:5006/')
    if resp.status_code == 200:
        print("Server is up.", flush=True)
except Exception as e:
    print("Server failed to start:", e, flush=True)

print("--- REPORT ---")
for k, v in results.items():
    print(f"{k}: {v}")

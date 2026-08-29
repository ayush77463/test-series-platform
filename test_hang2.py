import time
import sys
from app import app
import db

app.config['TESTING'] = True
client = app.test_client()

print("Testing instructions...", flush=True)
resp = client.get('/instructions/CSE 2027-Weekly Quiz Test-50')
print("Instructions done.", flush=True)

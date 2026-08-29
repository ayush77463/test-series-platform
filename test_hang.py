import time
import sys
from app import app
import db

app.config['TESTING'] = True
client = app.test_client()

print("Testing homepage...", flush=True)
resp = client.get('/')
print("Homepage done.", flush=True)

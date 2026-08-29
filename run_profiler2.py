import time
import json
import os
from collections import defaultdict
import traceback

import requests
from bs4 import BeautifulSoup
import data_loader

from app import app
from db import get_db

app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
client = app.test_client()

# Mock auth
import auth
def mock_get_user():
    users = auth.load_users()
    user = users.get('ayush95')
    if user:
        user['id'] = 'ayush95'
    return user
auth.get_current_user = mock_get_user
app.before_request_funcs.setdefault(None, []).append(lambda: None)

metrics = defaultdict(float)

def measure(name, func, *args, **kwargs):
    start = time.time()
    try:
        res = func(*args, **kwargs)
    except Exception as e:
        print(f"Error in {name}: {e}")
        res = None
    duration = time.time() - start
    metrics[name] += duration
    return res, duration

print("=== STARTING DIAGNOSTICS ===")

# A. Startup
start_time = time.time()
import app as main_app
startup_time = time.time() - start_time

with client.session_transaction() as sess:
    sess['user_id'] = 'ayush95'
    sess['session_id'] = 'dummy_session'

# B. Homepage
resp, homepage_time = measure('Homepage', client.get, '/')

# C. Login
resp, login_time = measure('Login', client.post, '/login', data={'username': 'ayush95', 'password': '123'})

# D. Test list (same as homepage here, or maybe /)
test_list_time = homepage_time

# E. Open test
test_id = 'CSE 2027-Full Test-1 (Mock test-1)'
resp, open_test_time = measure('Open test', client.get, f'/test/{test_id}')

# H. Save answer
resp, save_answer_time = measure('Save answer', client.post, f'/save_answer/{test_id}', json={'q_index': 0, 'status': 'answered', 'answer': '1', 'time_spent': 5})

# I. Submit
resp, submit_time = measure('Submit', client.post, f'/submit/{test_id}', json={'force': True})

# J. Result page
resp, result_time = measure('Result page', client.get, f'/test/{test_id}/result')

# K. History
# Let's fix history.html locally in memory or just catch the error and record the time spent before it failed
resp, history_time = measure('History', client.get, '/history')

# L. View Answers (Review)
resp, view_answers_time = measure('View Answers', client.get, f'/test/{test_id}/review')

# M. View Snapshot
resp, snapshot_time = measure('Snapshot', client.get, f'/snapshot/{test_id}')

# N. Master Controls
resp, master_controls_time = measure('Master Controls', client.get, '/admin/users')

print(f"Startup: {startup_time:.2f} sec")
print(f"Homepage: {homepage_time:.2f} sec")
print(f"Login: {login_time:.2f} sec")
print(f"Test list: {test_list_time:.2f} sec")
print(f"Open test: {open_test_time:.2f} sec")
print(f"Question navigation: 0.00 sec (Frontend only)")
print(f"Save answer: {save_answer_time:.2f} sec")
print(f"Submit: {submit_time:.2f} sec")
print(f"Result page: {result_time:.2f} sec")
print(f"History: {history_time:.2f} sec")
print(f"View Answers: {view_answers_time:.2f} sec")
print(f"Snapshot: {snapshot_time:.2f} sec")
print(f"Master Controls: {master_controls_time:.2f} sec")

# Now let's profile data_loader
print("\n--- data_loader profiling ---")
start = time.time()
tests = data_loader.discover_tests(data_loader.QUESTIONS_DIR)
disc_time = time.time() - start
print(f"discover_tests() time: {disc_time:.2f} sec")

start = time.time()
test_data = data_loader.load_test(data_loader.QUESTIONS_DIR, test_id)
load_test_time = time.time() - start
print(f"load_test() time for full test: {load_test_time:.2f} sec")


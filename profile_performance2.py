import time
import os
import json
from collections import defaultdict
import app
import db
import data_loader

from app import app as flask_app
flask_app.config['TESTING'] = True
flask_app.config['WTF_CSRF_ENABLED'] = False
client = flask_app.test_client()

import auth
def mock_get_user():
    users = auth.load_users()
    user = users.get('ayush95')
    if user:
        user['id'] = 'ayush95'
    return user
auth.get_current_user = mock_get_user
flask_app.before_request_funcs.setdefault(None, []).append(lambda: None)

metrics = defaultdict(float)

def measure(name, func, *args, **kwargs):
    start = time.time()
    try:
        res = func(*args, **kwargs)
    except Exception as e:
        res = None
    duration = time.time() - start
    metrics[name] += duration
    return res, duration

print("=== STARTING DIAGNOSTICS ===")
with client.session_transaction() as sess:
    sess['user_id'] = 'ayush95'
    sess['session_id'] = 'dummy_session'

test_id = 'cse_2027_full_test_15_mock_test_15' # Just a standard test

# Initialize pool
start = time.time()
conn = db.get_db()
conn_time = time.time() - start
conn.close()

# 2. discover_tests TIME
start = time.time()
data_loader.discover_tests(app.QUESTIONS_DIR)
discover_time = time.time() - start

# 3. load_test TIME
start = time.time()
data_loader.load_test(app.QUESTIONS_DIR, test_id)
load_time = time.time() - start

resp, homepage_time = measure('Homepage', client.get, '/')
resp, open_test_time = measure('Open test', client.get, f'/test/{test_id}')
resp, save_answer_time = measure('Save answer', client.post, f'/test/{test_id}/save-answers', json={'0': {'status': 'answered', 'answer': '1', 'time_spent': 5}})
resp, submit_time = measure('Submit', client.post, f'/test/{test_id}/submit', json={'force': True})
resp, result_time = measure('Result', client.get, f'/test/{test_id}/result')
resp, history_time = measure('History', client.get, '/history')
resp, view_answers_time = measure('View Answers', client.get, f'/test/{test_id}/review')
resp, snapshot_time = measure('Snapshot', client.get, f'/test/{test_id}/snapshot')
resp, master_controls_time = measure('Master Controls', client.get, '/master-controls/users')

print(f"DATABASE CONNECTION TIME: {conn_time:.4f} sec")
print(f"discover_tests TIME: {discover_time:.4f} sec")
print(f"load_test TIME: {load_time:.4f} sec")
print(f"Homepage: {homepage_time:.4f} sec")
print(f"Open Test: {open_test_time:.4f} sec")
print(f"Save Answer: {save_answer_time:.4f} sec")
print(f"Submit: {submit_time:.4f} sec")
print(f"Result: {result_time:.4f} sec")
print(f"History: {history_time:.4f} sec")
print(f"View Answers: {view_answers_time:.4f} sec")
print(f"Snapshot: {snapshot_time:.4f} sec")
print(f"Master Controls: {master_controls_time:.4f} sec")


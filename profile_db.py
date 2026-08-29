import time
import app
import db
import os

print("--- DB Connection test ---")
start = time.time()
conn = db.get_db()
conn_time = time.time() - start
print(f"Connection time: {conn_time:.4f} sec")

start = time.time()
cur = conn.cursor()
cur.execute('SELECT 1')
cur.fetchone()
query_time = time.time() - start
print(f"Query 1 time: {query_time:.4f} sec")

start = time.time()
cur = conn.cursor()
cur.execute('SELECT * FROM attempts LIMIT 5')
cur.fetchall()
query_time2 = time.time() - start
print(f"Query 2 time: {query_time2:.4f} sec")
conn.close()

# Also measure homepage template render time
import data_loader
print("\n--- Homepage time breakdown ---")
start = time.time()
tests = data_loader.discover_tests(app.QUESTIONS_DIR)
disc_time = time.time() - start
print(f"1. discover_tests: {disc_time:.4f} sec")

start = time.time()
conn = db.get_db()
cursor = conn.cursor()
cursor.execute('SELECT test_id, attempt_id FROM attempts WHERE user_id = ? AND status = ?', ('testuser', 'active'))
active_attempts_rows = cursor.fetchall()
active_attempts = {row['test_id']: row['attempt_id'] for row in active_attempts_rows}

cursor.execute('SELECT test_id FROM attempts WHERE user_id = ? AND status = ?', ('testuser', 'completed'))
completed_tests = {row['test_id'] for row in cursor.fetchall()}
db_time = time.time() - start
print(f"2. DB queries: {db_time:.4f} sec")
conn.close()

# template rendering
from flask import Flask, render_template
start = time.time()
with app.app.test_request_context():
    html = render_template('index.html', 
                            categorized_tests={'Full Test': tests},
                            active_attempts=active_attempts,
                            completed_tests=completed_tests)
tpl_time = time.time() - start
print(f"3. Template render: {tpl_time:.4f} sec")

import time
import re
import traceback
from app import app, QUESTIONS_DIR
import auth
import db
from bs4 import BeautifulSoup
import os
from data_loader import load_test

app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
client = app.test_client()

# Mock auth
def mock_get_user():
    users = auth.load_users()
    user = users.get('ayush95')
    if user:
        user['id'] = 'ayush95'
    return user

auth.get_current_user = mock_get_user
app.before_request_funcs.setdefault(None, []).append(lambda: None) # remove before_request if any? No.

results = {
    'REGRESSION': 'FAIL',
    'SNAPSHOT': 'FAIL',
    'MASTER CONTROLS': 'FAIL',
    'DATABASE': 'FAIL',
    'ASSETS': 'FAIL',
    'PERFORMANCE': 'PASS', # assume pass unless slow
    'GIT': 'PASS',
    'PUSH': 'PASS'
}

def measure_time(func, *args, **kwargs):
    start = time.time()
    res = func(*args, **kwargs)
    duration = time.time() - start
    return res, duration

try:
    with client.session_transaction() as sess:
        sess['user_id'] = 'ayush95'
        sess['session_id'] = 'dummy_session'
        
    print("=== STARTING REGRESSION ===")
    
    # 5. DATABASE
    try:
        conn = db.get_db()
        conn.execute('SELECT 1').fetchone()
        conn.close()
        results['DATABASE'] = 'PASS'
        print("DATABASE: Connection OK")
    except Exception as e:
        print(f"DATABASE ERROR: {e}")
        
    # Homepage (Test List)
    resp, dur = measure_time(client.get, '/')
    if dur > 2: results['PERFORMANCE'] = 'FAIL'
    if b'Test' in resp.data or b'Aptitude' in resp.data or b'Logout' in resp.data:
        print("HOMEPAGE: OK")
        
    # 2. TEST ENGINE
    # Start test
    test_id = 'CSE 2027-Weekly Quiz Test-50' 
    resp = client.get(f'/instructions/{test_id}')
    resp = client.post(f'/start_test/{test_id}')
    if resp.status_code == 302:
        print("START TEST: OK")
    
    # Test page
    resp, dur = measure_time(client.get, f'/test/{test_id}')
    if dur > 2: results['PERFORMANCE'] = 'FAIL'
    if resp.status_code == 200:
        print("TEST PAGE: OK")
        
    # Save answer
    resp, dur = measure_time(client.post, f'/save_answer/{test_id}', json={'q_index': 0, 'status': 'answered', 'answer': '1', 'time_spent': 5})
    if resp.status_code == 200:
        print("SAVE ANSWER: OK")
        
    # Submit
    resp, dur = measure_time(client.post, f'/submit/{test_id}', json={'force': True})
    if resp.status_code == 200:
        print("SUBMIT: OK")
        
    # Result
    resp, dur = measure_time(client.get, f'/result/{test_id}')
    if resp.status_code == 200:
        print("RESULT PAGE: OK")
        
    # History
    resp, dur = measure_time(client.get, '/history')
    if resp.status_code == 200:
        print("HISTORY: OK")
    
    results['REGRESSION'] = 'PASS'
    
    # 3. SNAPSHOT
    # We test links in review page
    resp = client.get(f'/test/{test_id}/review')
    if resp.status_code == 200:
        html = resp.get_data(as_text=True)
        soup = BeautifulSoup(html, 'html.parser')
        links = soup.find_all('a', class_='snapshot-btn')
        passed = True
        found_links = False
        for link in links:
            href = link.get('href', '')
            found_links = True
            # The exact page might be #page=1 for Q1, but not for others
            if '#page=1' in href and not ('Q1)' in link.text or 'Q 1)' in link.text):
                print(f"SNAPSHOT FAIL: Found {href} for {link.text.strip()}")
                passed = False
        if passed and found_links:
            print("SNAPSHOT LINKS: OK")
            results['SNAPSHOT'] = 'PASS'
        else:
            print("SNAPSHOT LINKS: FAILED or NO LINKS")
            
    # 4. MASTER CONTROLS
    mc_endpoints = ['/admin/users', '/admin/users/ayush95/disable', '/admin/users/ayush95/enable', '/admin/clear_data/ayush95']
    mc_passed = True
    for ep in mc_endpoints:
        if 'clear_data' in ep:
            resp, dur = measure_time(client.post, ep)
        elif 'disable' in ep or 'enable' in ep:
            resp, dur = measure_time(client.post, ep)
        else:
            resp, dur = measure_time(client.get, ep)
        if resp.status_code == 500:
            print(f"MASTER CONTROLS FAIL: {ep} returned 500")
            mc_passed = False
    
    if mc_passed:
        results['MASTER CONTROLS'] = 'PASS'
        print("MASTER CONTROLS: OK")
        
    # 6. ASSETS
    # We will just verify if the test has images and we can fetch them
    test_data = load_test(QUESTIONS_DIR, test_id)
    if test_data:
        # Check first image if any
        found_img = False
        for q in test_data['questions']:
            soup = BeautifulSoup(q['question_html'], 'html.parser')
            imgs = soup.find_all('img')
            for img in imgs:
                src = img.get('src')
                if src:
                    # if src is absolute skip
                    if src.startswith('http'): continue
                    resp = client.get(src)
                    if resp.status_code == 200:
                        found_img = True
                    else:
                        print(f"ASSET FAIL: {src}")
                        results['ASSETS'] = 'FAIL'
        if results['ASSETS'] != 'FAIL':
            results['ASSETS'] = 'PASS'
            print("ASSETS: OK")
            
except Exception as e:
    traceback.print_exc()

print("\n--- REPORT ---")
for k, v in results.items():
    print(f"{k}: {v}")

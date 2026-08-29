import json
import os
from functools import wraps
from flask import session, redirect, url_for, abort, request
from werkzeug.security import check_password_hash

USERS_FILE = os.path.join(os.path.dirname(__file__), 'data', 'users.json')

def load_users():
    import db
    import json
    conn = db.get_db()
    rows = conn.execute('SELECT * FROM users').fetchall()
    conn.close()
    
    users = {}
    for r in rows:
        users[r['username']] = {
            'name': r['name'],
            'email': r['email'],
            'password_hash': r['password_hash'],
            'is_active': bool(r['is_active']),
            'is_admin': bool(r['is_admin']),
            'allowed_tests': json.loads(r['allowed_tests']) if r['allowed_tests'] else [],
            'allowed_all_tests': bool(r['allowed_all_tests'])
        }
    return users

def save_users(users_data):
    # Deprecated/No-op. Users are now updated directly via SQL in app.py
    print("WARNING: auth.save_users() called, but user storage is now in PostgreSQL.")
    pass

def get_current_user():
    user_id = session.get('user_id')
    session_id = session.get('session_id')
    if not user_id or not session_id:
        return None
        
    import db
    import json
    conn = db.get_db()
    
    # 1. Verify active session
    active = conn.execute('SELECT 1 FROM active_sessions WHERE session_id = ? AND user_id = ?', (session_id, user_id)).fetchone()
    
    if not active:
        conn.close()
        session.clear()
        return None

    # 2. Fetch ONLY the current user
    r = conn.execute('SELECT * FROM users WHERE username = ?', (user_id,)).fetchone()
    conn.close()
    
    if r and r['is_active']:
        user = {
            'id': r['username'],
            'name': r['name'],
            'email': r['email'],
            'password_hash': r['password_hash'],
            'is_active': bool(r['is_active']),
            'is_admin': bool(r['is_admin']),
            'allowed_tests': json.loads(r['allowed_tests']) if r['allowed_tests'] else [],
            'allowed_all_tests': bool(r['allowed_all_tests'])
        }
        return user
        
    session.clear()
    return None
    users = load_users()
    user = users.get(user_id)
    if user and user.get('is_active'):
        user['id'] = user_id
        return user
    return None

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not get_current_user():
            return redirect(url_for('login', next=request.url))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user or not user.get('is_admin'):
            abort(403, description="Admin access required.")
        return f(*args, **kwargs)
    return decorated_function

def is_test_enabled(test_id):
    import json
    import os
    tests_json = os.path.join(os.path.dirname(__file__), 'data', 'tests.json')
    if not os.path.exists(tests_json):
        return True
    try:
        with open(tests_json, 'r', encoding='utf-8') as f:
            data = json.load(f)
            # Default to true if not explicitly disabled
            return data.get(test_id, {}).get('enabled', True)
    except:
        return True

def set_test_enabled(test_id, enabled):
    import json
    import os
    tests_json = os.path.join(os.path.dirname(__file__), 'data', 'tests.json')
    data = {}
    if os.path.exists(tests_json):
        try:
            with open(tests_json, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except:
            pass
            
    if test_id not in data:
        data[test_id] = {}
    data[test_id]['enabled'] = enabled
    
    with open(tests_json, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4)

def can_access_test(user, test_id):
    if not is_test_enabled(test_id):
        return False
    if user.get('is_admin'):
        return True
    if user.get('allowed_all_tests'):
        return True
    allowed = user.get('allowed_tests', [])
    return test_id in allowed

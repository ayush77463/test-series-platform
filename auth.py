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

def _fetch_current_user_from_db():
    user_id = session.get('user_id')
    session_id = session.get('session_id')
    if not user_id or not session_id:
        return None
        
    import db
    import json
    conn = db.get_db()
    
    # 1. Verify active session and fetch user in a single query
    r = conn.execute('''
        SELECT u.* 
        FROM users u 
        JOIN active_sessions s ON s.user_id = u.username 
        WHERE s.session_id = ? AND s.user_id = ? AND u.is_active = 1
    ''', (session_id, user_id)).fetchone()
    
    if r:
        # Fetch provider access list cleanly
        pa_rows = conn.execute('SELECT provider, year FROM provider_access WHERE user_id = ?', (user_id,)).fetchall()
        provider_access = [(row['provider'], str(row['year'])) for row in pa_rows]
        conn.close()
        
        user = {
            'id': r['username'],
            'name': r['name'],
            'email': r['email'],
            'password_hash': r['password_hash'],
            'is_active': bool(r['is_active']),
            'is_admin': bool(r['is_admin']),
            'allowed_tests': json.loads(r['allowed_tests']) if r['allowed_tests'] else [],
            'allowed_all_tests': bool(r['allowed_all_tests']),
            'provider_access': provider_access
        }
        return user
        
    conn.close()
    session.clear()
    return None

def get_current_user():
    from flask import has_request_context, g
    if has_request_context() and hasattr(g, '_current_user'):
        return g._current_user

    user = _fetch_current_user_from_db()
    if has_request_context():
        g._current_user = user
    return user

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

_tests_json_cache = None
_tests_json_mtime = 0

def _get_tests_metadata():
    global _tests_json_cache, _tests_json_mtime
    tests_json = os.path.join(os.path.dirname(__file__), 'data', 'tests.json')
    if not os.path.exists(tests_json):
        return {}
    try:
        current_mtime = os.path.getmtime(tests_json)
        if _tests_json_cache is not None and current_mtime == _tests_json_mtime:
            return _tests_json_cache

        with open(tests_json, 'r', encoding='utf-8') as f:
            data = json.load(f)

        _tests_json_cache = data
        _tests_json_mtime = current_mtime
        return _tests_json_cache
    except Exception:
        return _tests_json_cache if _tests_json_cache is not None else {}

def is_test_enabled(test_id):
    data = _get_tests_metadata()
    return data.get(test_id, {}).get('enabled', True)

def set_test_enabled(test_id, enabled):
    global _tests_json_cache, _tests_json_mtime
    import tempfile
    tests_json = os.path.join(os.path.dirname(__file__), 'data', 'tests.json')
    data = dict(_get_tests_metadata())

    if test_id not in data:
        data[test_id] = {}
    data[test_id]['enabled'] = enabled

    data_dir = os.path.dirname(tests_json)
    os.makedirs(data_dir, exist_ok=True)
    temp_fd, temp_path = tempfile.mkstemp(dir=data_dir, prefix='tests_', suffix='.tmp')
    try:
        with os.fdopen(temp_fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4)
        os.replace(temp_path, tests_json)
        _tests_json_cache = data
        _tests_json_mtime = os.path.getmtime(tests_json)
    except Exception:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        raise

def can_access_test(user, test_id, test_provider=None, test_year=None):
    if not is_test_enabled(test_id):
        return False
    if user.get('is_admin'):
        return True
    if user.get('allowed_all_tests'):
        return True
    allowed = user.get('allowed_tests', [])
    if test_id in allowed:
        return True
        
    # Provider + Year based access control
    # If not provided, fallback to finding it (expensive if called in loop, but routes use it sparingly)
    if test_provider is None or test_year is None:
        import data_loader
        from app import QUESTIONS_DIR, EXPANDED_DIR
        all_tests = data_loader.discover_tests(QUESTIONS_DIR) + data_loader.discover_tests(EXPANDED_DIR)
        test_meta = next((t for t in all_tests if t['test_id'] == test_id), None)
        if test_meta:
            test_provider = test_meta.get('provider')
            test_year = test_meta.get('year')
            
    if test_provider and test_year:
        if (test_provider, str(test_year)) in user.get('provider_access', []):
            return True
            
    return False

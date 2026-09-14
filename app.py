"""
GATE Practice Test Platform — Phase 2 (Migrated to Scraped Data)
================================================================
Full examination engine with:
- Dynamic test discovery from questions/ folder
- Server-side scoring (marks from config, 0-leak active test)
- Session-based timer
- Dynamic section awareness
- MCQ / MSQ / NAT support

Run:  python app.py
Open: http://127.0.0.1:5000
"""

import json
import os
import time
from flask import (
    Flask, render_template, send_from_directory, abort,
    request, session, redirect, url_for, jsonify
)

import data_loader

import uuid
from functools import wraps
from flask_wtf.csrf import CSRFProtect
from werkzeug.security import check_password_hash
import db
import auth


# ──────────────────────────────────────────────────────────────
# Flask Application
# ──────────────────────────────────────────────────────────────
import os
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

# Security: Provide fallback for local dev so existing sessions aren't invalidated, but require it in production.
app.secret_key = os.environ.get('SECRET_KEY', 'gate-practice-platform-secret-key-2027')

if os.environ.get('FLASK_ENV') == 'production' and os.environ.get('USE_HTTPS') == 'true':
    app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

csrf = CSRFProtect(app)

# Phoenix V4 — User Interaction Intelligence Blueprint Registration
try:
    from user_intelligence import user_intelligence_bp, record_event, telemetry_event_ingest
    app.register_blueprint(user_intelligence_bp)
    csrf.exempt(telemetry_event_ingest)
except Exception as e:
    import logging
    logging.getLogger(__name__).warning("Failed to register Phoenix V4 user_intelligence_bp: %s", e)

@app.context_processor
def inject_user():
    return dict(current_user=auth.get_current_user())

@app.template_filter('clean_title')
def clean_title_filter(s):
    if not s:
        return ''
    import re
    # Remove BIJZLI_ prefix/suffix
    s = re.sub(r'(?i)BIJZLI_?(?:Classes_)?', '', s)
    # Remove trailing hashes like _e4ed75
    s = re.sub(r'_[a-f0-9]{6}$', '', s)
    s = s.replace('_', ' ').strip()
    return s

try:
    from zoneinfo import ZoneInfo
    IST_TZ = ZoneInfo('Asia/Kolkata')
except Exception:
    import datetime
    IST_TZ = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

def format_ist_timestamp(ts, fmt='%d %b %Y, %I:%M %p'):
    """Deterministically formats integer Unix epoch timestamp in Indian Standard Time (IST, UTC+05:30)."""
    if not ts:
        return ''
    try:
        import datetime
        ts_int = int(ts)
        dt = datetime.datetime.fromtimestamp(ts_int, tz=IST_TZ)
        return dt.strftime(fmt)
    except Exception:
        return ''

@app.template_filter('format_ist')
def format_ist_filter(ts):
    return format_ist_timestamp(ts)


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUESTIONS_DIR = os.path.join(BASE_DIR, 'questions')
SESSIONS_DIR = os.path.join(BASE_DIR, 'sessions')
EXPANDED_DIR = os.path.join(BASE_DIR, 'phoenix_expanded_tests')
os.makedirs(SESSIONS_DIR, exist_ok=True)
os.makedirs(EXPANDED_DIR, exist_ok=True)

def prewarm_folder_cache():
    """Ensure data_loader's cache has both standard and expanded test IDs."""
    if not data_loader._folder_id_cache:
        # Trigger standard cache build
        data_loader._find_folder_for_test_id(QUESTIONS_DIR, 'dummy')
    
    # Inject expanded tests
    if os.path.isdir(EXPANDED_DIR):
        for name in os.listdir(EXPANDED_DIR):
            path = os.path.join(EXPANDED_DIR, name)
            if os.path.isdir(path):
                fid = data_loader._make_test_id(name)
                data_loader._folder_id_cache[fid] = name

def load_test_from_any_source(test_id):
    """Safely loads from existing questions/ first, falls back to expanded."""
    prewarm_folder_cache()
    test = data_loader.load_test(QUESTIONS_DIR, test_id)
    if not test:
        test = data_loader.load_test(EXPANDED_DIR, test_id)
    return test

def save_local_data(test_id, key, data):
    filepath = os.path.join(SESSIONS_DIR, f"{test_id}_{key}.json")
    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(data, f)


def load_local_data(test_id, key, default=None):
    filepath = os.path.join(SESSIONS_DIR, f"{test_id}_{key}.json")
    if os.path.exists(filepath):
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    return default

def enforce_max_active_sessions(user_id, conn=None):
    """
    Guarantees that for user_id, COUNT(active_sessions) <= 2.
    If count > 2, identifies the oldest active sessions (by started_at ASC, session_id ASC)
    and deletes them from active_sessions, retaining strictly the newest 2.
    Once deleted, any request using an invalidated session fails verification and redirects to login.
    """
    should_close = False
    if conn is None:
        conn = db.get_db()
        should_close = True
    try:
        session_rows = conn.execute(
            "SELECT session_id, started_at FROM active_sessions WHERE user_id = ? ORDER BY started_at ASC, session_id ASC",
            (user_id,)
        ).fetchall()
        if len(session_rows) > 2:
            to_remove_count = len(session_rows) - 2
            for r in session_rows[:to_remove_count]:
                conn.execute("DELETE FROM active_sessions WHERE session_id = ?", (r['session_id'],))
            conn.commit()
    except Exception as e:
        import logging
        logging.getLogger(__name__).error("Error enforcing max active sessions: %s", e)
    finally:
        if should_close:
            conn.close()

def reconcile_all_active_sessions():
    """Startup reconciliation to ensure active_sessions <= 2 for all users in the database."""
    try:
        conn = db.get_db()
        users_with_sessions = conn.execute("SELECT DISTINCT user_id FROM active_sessions").fetchall()
        for u in users_with_sessions:
            enforce_max_active_sessions(u['user_id'], conn)
        conn.close()
    except Exception:
        pass

reconcile_all_active_sessions()


def get_attempt_state(attempt):
    """
    Parses answers_json and guarantees it adheres to the new V3.7 schema.
    """
    try:
        state = json.loads(attempt['answers_json'] or '{}')
    except Exception:
        state = {}
        
    if 'state_version' not in state:
        # Migrate old format or initialize new
        state = {
            'answers': state,
            'question_states': {},
            'bookmarks': {},
            'current_question': 0,
            'remaining_seconds': None,
            'status': attempt['status'],
            'last_saved_at': int(time.time()),
            'state_version': 1,
            'total_paused_seconds': 0,
            'last_paused_at': None
        }
    return state

def update_timer_state(attempt, duration):
    """
    Returns (state, active_elapsed_seconds).
    Authoritative server timer: handles paused attempts and retroactively pauses stale attempts.
    """
    now = int(time.time())
    state = get_attempt_state(attempt)
    
    # 1. If currently marked paused with last_paused_at, fold the paused duration into total_paused_seconds
    if state.get('last_paused_at'):
        paused_duration = max(0, now - state['last_paused_at'])
        state['total_paused_seconds'] = state.get('total_paused_seconds', 0) + paused_duration
        state['last_paused_at'] = None
        state['status'] = 'active'
        state['last_saved_at'] = now
    elif attempt['status'] == 'active':
        # 2. Server-side safety layer: if user closed browser without clean pause
        stale_limit = 60 # 60 seconds without save/heartbeat
        if state.get('last_saved_at') and (now - state['last_saved_at']) > stale_limit:
            offline_duration = max(0, now - state['last_saved_at'])
            state['total_paused_seconds'] = state.get('total_paused_seconds', 0) + offline_duration
            state['last_saved_at'] = now
            
    active_elapsed = max(0, (now - attempt['started_at']) - state.get('total_paused_seconds', 0))
    return state, active_elapsed


# ──────────────────────────────────────────────────────────────
# Server-Side Scoring Engine
# ──────────────────────────────────────────────────────────────

def evaluate_mcq(student_answer, correct_answer):
    if student_answer is None:
        return 'unattempted'
    try:
        if int(student_answer) == int(correct_answer):
            return 'correct'
    except (ValueError, TypeError):
        pass
    return 'incorrect'


def evaluate_msq(student_answer, correct_options):
    if not student_answer:
        return 'unattempted'
    try:
        student_set = set(int(x) for x in student_answer)
        correct_set = set(int(x) for x in correct_options)
        if student_set == correct_set:
            return 'correct'
    except (ValueError, TypeError):
        pass
    return 'incorrect'


def evaluate_nat(student_answer, answer_min, answer_max):
    if student_answer is None or student_answer == '':
        return 'unattempted'
    try:
        val = float(student_answer)
        fmin = float(answer_min)
        fmax = float(answer_max)
        if fmin - 0.001 <= val <= fmax + 0.001:
            return 'correct'
    except (ValueError, TypeError):
        pass
    return 'incorrect'


def calculate_result(test, submitted_answers, time_taken_seconds=None):
    """
    Central scoring function. Evaluates all answers against the test data.
    """
    questions = test.get('questions', [])
    result_questions = []
    
    total_score = 0
    max_score = 0
    correct_count = 0
    incorrect_count = 0
    unattempted_count = 0

    sections = {}

    for q in questions:
        qtype = q.get('type', 'unknown')
        answer_data = q.get('answer', {})
        marks = q.get('marks', 1)
        negative_marks = q.get('negative_marks', 0)
        
        max_score += marks
        student_answer = submitted_answers.get(str(q['global_index']))
        status = 'unattempted'
        correct_display = ''
        student_display = ''

        if qtype == 'mcq':
            correct_answer = answer_data.get('correct_option')
            status = evaluate_mcq(student_answer, correct_answer)
            correct_display = answer_data.get('correct_label', str(correct_answer) if correct_answer is not None else '')
            if student_answer is not None:
                try:
                    student_display = chr(ord('A') + int(student_answer))
                except (ValueError, TypeError):
                    student_display = str(student_answer)

        elif qtype == 'msq':
            correct_options = answer_data.get('correct_options', [])
            status = evaluate_msq(student_answer, correct_options)
            correct_labels = answer_data.get('correct_labels', [])
            correct_display = ', '.join(correct_labels) if correct_labels else ', '.join(str(x) for x in correct_options)
            
            if student_answer:
                try:
                    student_display = ', '.join(chr(ord('A') + int(x)) for x in student_answer)
                except (ValueError, TypeError):
                    student_display = str(student_answer)

        elif qtype == 'nat':
            ans_min = answer_data.get('min')
            ans_max = answer_data.get('max')
            if ans_min is not None and ans_max is not None:
                status = evaluate_nat(student_answer, ans_min, ans_max)
                if ans_min == ans_max:
                    correct_display = str(ans_min)
                else:
                    correct_display = f"{ans_min} to {ans_max}"
            elif 'raw_answer' in answer_data:
                correct_display = answer_data['raw_answer']
            
            student_display = str(student_answer) if student_answer else ''

        # Calculate awarded marks
        awarded = 0
        neg = 0
        if status == 'correct':
            awarded = marks
            correct_count += 1
        elif status == 'incorrect':
            neg = negative_marks
            incorrect_count += 1
        else:
            unattempted_count += 1

        total_score += (awarded - neg)

        # Track section-wise
        sec_key = str(q['section_index'])
        if sec_key not in sections:
            sections[sec_key] = {
                'name': q['section_name'] or test.get('title', ''),
                'total_questions': 0,
                'attempted': 0,
                'correct': 0,
                'incorrect': 0,
                'unattempted': 0,
                'score': 0,
                'max_score': 0
            }
            
        sections[sec_key]['total_questions'] += 1
        sections[sec_key]['max_score'] += marks
        sections[sec_key]['score'] += (awarded - neg)
        
        if status == 'correct':
            sections[sec_key]['correct'] += 1
            sections[sec_key]['attempted'] += 1
        elif status == 'incorrect':
            sections[sec_key]['incorrect'] += 1
            sections[sec_key]['attempted'] += 1
        else:
            sections[sec_key]['unattempted'] += 1

        has_sections = len(test.get('sections', [])) > 1
        display_number = (q['global_index'] + 1) if has_sections else q['local_number']

        result_questions.append({
            'index': q['global_index'],
            'section': sec_key,
            'section_name': q['section_name'],
            'question_number': display_number,
            'type': qtype,
            'marks': marks,
            'negative_marks': negative_marks,
            'student_answer': student_display,
            'student_answer_raw': student_answer,
            'correct_answer': correct_display,
            'status': status,
            'awarded_marks': round(awarded - neg, 4),
            'question_html': q['question_html'],
            'options': q['options'],
            'solution_html': q['solution_html'],
            'answer_data': answer_data
        })

    total_attempted = correct_count + incorrect_count
    accuracy = round((correct_count / total_attempted * 100), 2) if total_attempted > 0 else 0

    return {
        'test_id': test.get('test_id', ''),
        'title': test.get('title', ''),
        'score': round(total_score, 4),
        'max_score': max_score,
        'correct': correct_count,
        'incorrect': incorrect_count,
        'unattempted': unattempted_count,
        'total_questions': len(questions),
        'accuracy': accuracy,
        'time_taken_seconds': time_taken_seconds,
        'sections': sections,
        'questions': result_questions,
        'has_sections': len(test.get('sections', [])) > 1
    }


# ──────────────────────────────────────────────────────────────
# Routes
# ──────────────────────────────────────────────────────────────


@app.route('/health')
def health_check():
    return jsonify({"status": "ok"}), 200

def get_client_ip(req):
    remote = req.remote_addr
    # Trust X-Forwarded-For only if originating from localhost/private network
    if remote and (remote == '127.0.0.1' or remote == '::1' or remote.startswith('10.') or remote.startswith('192.168.') or remote.startswith('172.')):
        forwarded = req.headers.get('X-Forwarded-For')
        if forwarded:
            return forwarded.split(',')[0].strip()
    return remote

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        raw_username = request.form.get('username', '')
        password = request.form.get('password', '')
        
        # Consistent normalization: lowercase and strip whitespace
        username = raw_username.strip().lower()
        
        conn = db.get_db()
        try:
            # Query the user using case-insensitive match
            row = conn.execute('SELECT * FROM users WHERE LOWER(username) = ?', (username,)).fetchone()
            
            if row:
                if not bool(row['is_active']):
                    conn.close()
                    return render_template('login.html', error="Account is deactivated.")
                    
                if check_password_hash(row['password_hash'], password):
                    # Use the exact DB username case for session
                    actual_username = row['username']
                    session['user_id'] = actual_username
                    session.permanent = True
                    
                    # create active session
                    session_id = str(uuid.uuid4())
                    session['session_id'] = session_id
                    
                    if db.DATABASE_URL.startswith("postgres"):
                        conn.execute('SELECT 1 FROM users WHERE username = ? FOR UPDATE', (actual_username,))
                        
                    conn.execute(
                        'INSERT INTO active_sessions (session_id, user_id, started_at, last_activity, ip_address, user_agent) VALUES (?, ?, ?, ?, ?, ?)',
                        (session_id, actual_username, int(time.time()), int(time.time()), get_client_ip(request), request.user_agent.string)
                    )
                    
                    enforce_max_active_sessions(actual_username, conn)
                    
                    conn.commit()
                    
                    # Phoenix V4 Telemetry: Server-derived login event
                    try:
                        record_event(
                            event_type='login_success',
                            user_id=actual_username,
                            session_id=session_id,
                            page='/login',
                            event_source='OBSERVED'
                        )
                    except Exception:
                        pass

                    next_page = request.args.get('next')
                    return redirect(next_page or url_for('home'))
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()
            
        return render_template('login.html', error="Invalid username or password.")
    return render_template('login.html')

@app.route('/signup', methods=['POST'])
def signup():
    raw_username = request.form.get('username', '')
    raw_name = request.form.get('name', '')
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')

    username = raw_username.strip().lower()
    name = raw_name.strip()

    if not username or not password or not name:
        return render_template('login.html', signup_error="All fields are required.", show_signup=True, signup_name=raw_name, signup_username=raw_username)

    if password != confirm_password:
        return render_template('login.html', signup_error="Passwords do not match.", show_signup=True, signup_name=raw_name, signup_username=raw_username)

    conn = db.get_db()
    try:
        # Check duplicate
        exists = conn.execute('SELECT 1 FROM users WHERE LOWER(username) = ?', (username,)).fetchone()
        if exists:
            return render_template('login.html', signup_error="An account with this username already exists. Please log in instead.", show_signup=True, signup_name=raw_name, signup_username=raw_username)

        # Hash password securely
        from werkzeug.security import generate_password_hash
        hashed = generate_password_hash(password)
        
        # Insert relying on database constraints to prevent race conditions
        try:
            conn.execute(
                'INSERT INTO users (username, name, email, password_hash, is_active, is_admin, allowed_tests, allowed_all_tests) VALUES (?, ?, ?, ?, 1, 0, ?, 0)',
                (username, name, f"{username}@example.com", hashed, '[]')
            )
            conn.commit()
        except Exception as e:
            conn.rollback()
            # If it's a unique violation (IntegrityError), catch it
            return render_template('login.html', signup_error="An account with this username already exists. Please log in instead.", show_signup=True, signup_name=raw_name, signup_username=raw_username)

        return render_template('login.html', success="Account created successfully! Please log in.")
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

@app.route('/logout', methods=['POST'])
@auth.login_required
def logout():
    session_id = session.get('session_id')
    user_id_val = session.get('user_id')
    if session_id:
        conn = db.get_db()
        conn.execute('DELETE FROM active_sessions WHERE session_id = ?', (session_id,))
        conn.commit()
        conn.close()

    # Phoenix V4 Telemetry: Server-derived logout event
    try:
        record_event(
            event_type='logout',
            user_id=user_id_val,
            session_id=session_id,
            page='/logout',
            event_source='OBSERVED'
        )
    except Exception:
        pass

    session.clear()
    return redirect(url_for('login'))


@app.route('/')
@auth.login_required
def home():
    """Home page — categorized test listing."""
    user = auth.get_current_user()
    tests = data_loader.discover_tests(QUESTIONS_DIR)

    categories = {}
    
    total_tests_attempted = 0
    total_score = 0
    total_max_score = 0
    
    global_history = []
    
    conn = db.get_db()
    enforce_max_ongoing_attempts(user['id'], conn)
    
    # Bulk query with selective column projection
    if db.DATABASE_URL.startswith("postgres"):
        json_extract_expr = "CAST(result_json::json->>'time_taken_seconds' AS INTEGER)"
    else:
        json_extract_expr = "json_extract(result_json, '$.time_taken_seconds')"

    all_rows = conn.execute(
        f'SELECT test_id, started_at, submitted_at, score, max_score, accuracy, {json_extract_expr} as stored_time FROM attempts WHERE user_id = ? AND status = ? ORDER BY submitted_at ASC',
        (user['id'], 'submitted')
    ).fetchall()
    
    attempts_by_test = {}
    for r in all_rows:
        tid = r['test_id']
        score_val = r['score'] if r['score'] is not None else 0
        max_score_val = r['max_score'] if r['max_score'] is not None else 1
        acc_val = r['accuracy'] if r['accuracy'] is not None else 0
        timestamp_val = r['submitted_at'] if r['submitted_at'] else r['started_at']
        
        # Use server-authoritative timer state saved during submission
        if r.get('stored_time') is not None:
            time_taken = r['stored_time']
        else:
            time_taken = (r['submitted_at'] - r['started_at']) if (r['submitted_at'] and r['started_at']) else 0

        hist_entry = {
            'test_id': tid,
            'title': clean_title_filter(tid),
            'score': score_val,
            'max_score': max_score_val,
            'accuracy': acc_val,
            'timestamp': timestamp_val,
            'time_taken_seconds': time_taken
        }
        global_history.append(hist_entry)
        if tid not in attempts_by_test:
            attempts_by_test[tid] = []
        attempts_by_test[tid].append(hist_entry)

    for t in tests:
        test_id = t['test_id']
        t['allowed'] = auth.can_access_test(user, test_id, t.get('provider'), t.get('year'))
            
        rows = attempts_by_test.get(test_id, [])
        if rows:
            best_attempt = max(rows, key=lambda x: x.get('score', 0))
            t['best_score'] = best_attempt.get('score', 0)
            t['best_max'] = best_attempt.get('max_score', 0)
            t['best_accuracy'] = best_attempt.get('accuracy', 0)
            t['attempts'] = len(rows)
            
            total_score += best_attempt.get('score', 0)
            total_max_score += best_attempt.get('max_score', 0)
        else:
            t['attempts'] = 0

        cat = t['category']
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(t)
        
    conn.close()

    total_tests_attempted = len(attempts_by_test)

    import re
    def natural_sort_key(t):
        return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', t['title'])]
        
    for cat in categories:
        categories[cat].sort(key=natural_sort_key)
        
    ordered_cats = sorted(categories.items(), key=lambda x: x[1][0]['category_order'])
    
    overall_accuracy = round((total_score / total_max_score * 100), 2) if total_max_score > 0 else 0
    total_minutes_spent = sum(h.get('time_taken_seconds', 0) for h in global_history) // 60
    
    global_history.sort(key=lambda x: x.get('timestamp', 0))
    chart_labels = [h.get('title', 'Test') for h in global_history]
    chart_data = [round((h.get('score', 0) / (h.get('max_score', 1) or 1)) * 100, 1) for h in global_history]
    chart_dates = [format_ist_timestamp(h.get('timestamp', 0)) for h in global_history]

    user = auth.get_current_user()
    return render_template('index.html', categories=ordered_cats, total_tests="500+", total_attempted=total_tests_attempted, overall_accuracy=overall_accuracy, total_minutes_spent=total_minutes_spent, chart_labels=chart_labels, chart_data=chart_data, chart_dates=chart_dates, user=user, needs_chartjs=True)

@app.route('/more-tests')
@auth.login_required
def more_tests():
    """Gateway to the 550 Expanded Tests Library."""
    user = auth.get_current_user()
    tests = data_loader.discover_tests(QUESTIONS_DIR) + data_loader.discover_tests(EXPANDED_DIR)
    
    seen = set()
    total_count = 0
    for t in tests:
        if t['test_id'] not in seen:
            seen.add(t['test_id'])
            total_count += 1
        
    return render_template('more_tests.html', user=user, total_tests=total_count)

def _get_user_performance_data(user_id):
    """Canonical performance history data provider for both Home and Master Control."""
    conn = db.get_db()
    all_rows = conn.execute(
        'SELECT test_id, started_at, submitted_at, score, max_score FROM attempts WHERE user_id = ? AND status = ? ORDER BY submitted_at ASC',
        (user_id, 'submitted')
    ).fetchall()
    conn.close()
    
    global_history = []
    for r in all_rows:
        tid = r['test_id']
        timestamp = r['submitted_at'] if r['submitted_at'] else r['started_at']
        score = r['score'] if r['score'] is not None else 0
        max_score = r['max_score'] if r['max_score'] is not None else 1
        global_history.append({
            'title': clean_title_filter(tid),
            'score': score,
            'max_score': max_score,
            'timestamp': timestamp
        })
            
    global_history.sort(key=lambda x: x.get('timestamp', 0))
    chart_labels = [h.get('title', 'Test') for h in global_history]
    chart_data = [round((h.get('score', 0) / (h.get('max_score', 1) or 1)) * 100, 1) for h in global_history]
    chart_dates = [format_ist_timestamp(h.get('timestamp', 0)) for h in global_history]
    
    return jsonify({
        'labels': chart_labels,
        'data': chart_data,
        'dates': chart_dates,
        'count': len(global_history)
    })

@app.route('/api/performance/user')
@auth.login_required
def api_performance_user():
    user = auth.get_current_user()
    return _get_user_performance_data(user['id'])

@app.route('/api/performance/admin/<user_id>')
@auth.login_required
@auth.admin_required
def api_performance_admin(user_id):
    # Verify current user is an active admin (enforced by @auth.admin_required)
    return _get_user_performance_data(user_id)

@app.route('/api/tests/meta')
@auth.login_required
def api_tests_meta():
    tests = data_loader.discover_tests(QUESTIONS_DIR) + data_loader.discover_tests(EXPANDED_DIR)
    
    unique_tests = []
    seen = set()
    for t in tests:
        if t['test_id'] not in seen:
            seen.add(t['test_id'])
            unique_tests.append(t)
    tests = unique_tests
    
    return jsonify({
        'branches': sorted(list(set(t.get('branch') for t in tests if t.get('branch')))),
        'providers': sorted(list(set(t.get('provider') for t in tests if t.get('provider')))),
        'years': sorted(list(set(str(t.get('year')) for t in tests if t.get('year'))), reverse=True),
        'types': sorted(list(set(t.get('test_type') for t in tests if t.get('test_type'))))
    })

@app.route('/api/tests')
@auth.login_required
def api_tests():
    user = auth.get_current_user()
    
    all_discovered = data_loader.discover_tests(QUESTIONS_DIR) + data_loader.discover_tests(EXPANDED_DIR)
    unique_tests = []
    seen = set()
    for t in all_discovered:
        if t['test_id'] not in seen:
            seen.add(t['test_id'])
            unique_tests.append(t.copy())
    tests = unique_tests
    
    conn = db.get_db()
    enforce_max_ongoing_attempts(user['id'], conn)
    attempts_rows = conn.execute(
        'SELECT test_id, status, score, max_score FROM attempts WHERE user_id = ?',
        (user['id'],)
    ).fetchall()
    conn.close()
    
    status_map = {}
    best_scores = {}
    for row in attempts_rows:
        tid, status = row['test_id'], row['status']
        if tid not in status_map:
            status_map[tid] = set()
        status_map[tid].add(status)
        if status == 'submitted' and row['score'] is not None and row['max_score']:
            pct = round((row['score'] / row['max_score']) * 100, 1)
            if tid not in best_scores or pct > best_scores[tid]:
                best_scores[tid] = pct
        
    for t in tests:
        t['allowed'] = auth.can_access_test(user, t['test_id'], t.get('provider'), t.get('year'))
        statuses = status_map.get(t['test_id'], set())
        if 'active' in statuses or 'paused' in statuses:
            t['status'] = 'ongoing'
            t['attempted'] = True
        elif 'submitted' in statuses:
            t['status'] = 'completed'
            t['attempted'] = True
            t['best_score'] = best_scores.get(t['test_id'])
        else:
            t['status'] = 'unattempted'
            t['attempted'] = False
            
    import re
    def natural_sort_key(t):
        return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', t['title'])]
    
    tests.sort(key=natural_sort_key)
    
    # 1. Branch
    branches = sorted(list(set(t.get('branch') for t in tests if t.get('branch'))))
    # 2. Provider
    providers = sorted(list(set(t.get('provider') for t in tests if t.get('provider'))))
    # 3. Year
    years = sorted(list(set(str(t.get('year')) for t in tests if t.get('year'))), reverse=True)
    # 4. Type
    types = sorted(list(set(t.get('test_type') for t in tests if t.get('test_type'))))

    # Fast-path for single-fetch Test Library catalog
    if request.args.get('catalog') == '1':
        return jsonify({
            'tests': tests,
            'meta': {
                'branches': branches,
                'providers': providers,
                'years': years,
                'types': types,
                'statuses': ['Ongoing', 'Completed', 'Not Attempted']
            }
        })
    
    # Filtering for paginated legacy calls
    branch = request.args.get('branch', '')
    provider = request.args.get('provider', '')
    year = request.args.get('year', '')
    test_type = request.args.get('type', '')
    status = request.args.get('status', '')
    search = request.args.get('search', '').lower()
    
    filtered_by_branch = [t for t in tests if t.get('branch') == branch] if branch else tests
    filtered_by_prov = [t for t in filtered_by_branch if t.get('provider') == provider] if provider else filtered_by_branch
    filtered_by_year = [t for t in filtered_by_prov if str(t.get('year')) == year] if year else filtered_by_prov
    filtered_by_type = [t for t in filtered_by_year if t.get('test_type') == test_type] if test_type else filtered_by_year
    filtered = filtered_by_type
    
    if status:
        status_lower = status.lower()
        if status_lower == 'ongoing':
            filtered = [t for t in filtered if t.get('status') == 'ongoing']
        elif status_lower == 'completed':
            filtered = [t for t in filtered if t.get('status') == 'completed']
        elif status_lower == 'not attempted' or status_lower == 'unattempted':
            filtered = [t for t in filtered if t.get('status') == 'unattempted']
            
    if search:
        filtered = [t for t in filtered if 
                    search in (t.get('title') or '').lower() or
                    search in (t.get('provider') or '').lower() or
                    search in (t.get('test_type') or '').lower() or
                    search in (t.get('branch') or '').lower() or
                    search in str(t.get('year') or '')]
                    
    # Pagination
    page = int(request.args.get('page', 1))
    limit = int(request.args.get('limit', 24))
    start_idx = (page - 1) * limit
    end_idx = start_idx + limit
    
    paginated = filtered[start_idx:end_idx]
    
    return jsonify({
        'tests': paginated,
        'pagination': {
            'page': page,
            'limit': limit,
            'total': len(filtered),
            'has_more': end_idx < len(filtered)
        },
        'meta': {
            'branches': branches,
            'providers': providers,
            'years': years,
            'types': types,
            'statuses': ['Ongoing', 'Completed', 'Not Attempted']
        }
    })


@app.route('/questions/<path:filepath>')
@auth.login_required
def serve_question_file(filepath):
    """Serve files from either standard questions/ or phoenix_expanded_tests/ directory (assets only)."""
    if '/assets/' not in filepath and '\\assets\\' not in filepath:
        abort(403, description="Access denied. Only asset files can be served directly.")
        
    target_path = os.path.join(QUESTIONS_DIR, filepath)
    if os.path.exists(target_path):
        return send_from_directory(QUESTIONS_DIR, filepath)
        
    expanded_path = os.path.join(EXPANDED_DIR, filepath)
    if os.path.exists(expanded_path):
        return send_from_directory(EXPANDED_DIR, filepath)
        
    abort(404)

@app.route('/saved')
@auth.login_required
def saved_questions():
    """Display all saved/bookmarked questions for the user."""
    user = auth.get_current_user()
    conn = db.get_db()
    bookmarks = conn.execute('SELECT test_id, question_index FROM bookmarks WHERE user_id = ? ORDER BY test_id, question_index', (user['id'],)).fetchall()
    conn.close()
    
    saved_questions = []
    from collections import defaultdict
    by_test = defaultdict(list)
    for b in bookmarks:
        by_test[b['test_id']].append(b['question_index'])
        
    global_idx = 0
    bookmarks_dict = {}
    for test_id, q_indices in by_test.items():
        if auth.can_access_test(user, test_id):
            test = load_test_from_any_source(test_id)
            if test:
                for q_idx in q_indices:
                    if q_idx < len(test.get('questions', [])):
                        q = test['questions'][q_idx]
                        
                        clean_options = []
                        for opt in q.get('options', []):
                            clean_options.append({
                                'index': opt['index'],
                                'label': opt['label'],
                                'html': opt['html'],
                                'text': opt['text']
                            })
                            
                        saved_q = {
                            'index': global_idx,          # Remapped index for the saved engine
                            'real_test_id': test_id,      # For API calls
                            'real_q_index': q_idx,
                            'type': q.get('type', ''),
                            'question_html': q.get('question_html', ''),
                            'options': clean_options,
                            'marks': q.get('marks', 1),
                            'negative_marks': q.get('negative_marks', 0),
                            'section': test.get('title', 'Saved'),
                            'section_name': test.get('title', 'Saved'),
                            'question_number': q.get('question_number', q_idx + 1),
                            'render_status': 'good',
                            'solution_html': q.get('solution_html', ''),
                            'correct_answer': q.get('answer', {}).get('raw_answer', '') or q.get('answer', {}).get('value', '')
                        }
                        saved_questions.append(saved_q)
                        bookmarks_dict[global_idx] = True
                        global_idx += 1
    
    return render_template('saved_questions.html',
                           test_id='saved',
                           title='Saved Questions',
                           questions_json=json.dumps(saved_questions, ensure_ascii=False),
                           bookmarks_json=json.dumps(bookmarks_dict),
                           needs_mathjax=True,
                           needs_chartjs=True)


@app.route('/test/<test_id>/instructions')
@auth.login_required
def instructions(test_id):
    """Instructions page before starting the test."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    test = load_test_from_any_source(test_id)
    if test is None:
        abort(404)

    total_marks = sum(q['marks'] for q in test['questions'])
    
    type_counts = {}
    for q in test['questions']:
        t = q['type']
        type_counts[t] = type_counts.get(t, 0) + 1

    conn = db.get_db()
    enforce_max_ongoing_attempts(user['id'], conn)
    ongoing_attempt = conn.execute(
        "SELECT attempt_id FROM attempts WHERE user_id = ? AND test_id = ? AND status IN ('active', 'paused')",
        (user['id'], test_id)
    ).fetchone()
    conn.close()

    return render_template('instructions.html',
                           test=test,
                           test_id=test_id,
                           total_marks=total_marks,
                           type_counts=type_counts,
                           is_ongoing=bool(ongoing_attempt),
                           needs_mathjax=True,
                           needs_chartjs=True)

def enforce_max_ongoing_attempts(user_id, conn=None):
    """
    Guarantees that for user_id, COUNT(active + paused) <= 3.
    If count > 3, identifies the oldest ongoing attempts (by started_at ASC, attempt_id ASC)
    and transitions them to 'abandoned', retaining strictly the newest 3.
    Never affects submitted or completed attempts.
    """
    should_close = False
    if conn is None:
        conn = db.get_db()
        should_close = True
    try:
        ongoing_rows = conn.execute(
            "SELECT attempt_id, started_at FROM attempts WHERE user_id = ? AND status IN ('active', 'paused') ORDER BY started_at ASC, attempt_id ASC",
            (user_id,)
        ).fetchall()
        if len(ongoing_rows) > 3:
            to_abandon_count = len(ongoing_rows) - 3
            for r in ongoing_rows[:to_abandon_count]:
                conn.execute("UPDATE attempts SET status = 'abandoned' WHERE attempt_id = ?", (r['attempt_id'],))
            conn.commit()
    except Exception as e:
        import logging
        logging.getLogger(__name__).error("Error enforcing max ongoing attempts: %s", e)
    finally:
        if should_close:
            conn.close()

@app.route('/test/<test_id>/start', methods=['POST'])
@auth.login_required
def start_test(test_id):
    """Start a test — create attempt in DB."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    test = load_test_from_any_source(test_id)
    if test is None:
        abort(404)
        
    conn = db.get_db()
    # Check if there's already an active attempt for this user on this test
    active = conn.execute(
        "SELECT attempt_id, started_at FROM attempts WHERE user_id = ? AND test_id = ? AND status IN ('active', 'paused')",
        (user['id'], test_id)
    ).fetchone()
    
    duration = test.get('duration_minutes', 180) * 60
    now = int(time.time())
    
    if active:
        # Check if the active attempt has expired
        if now - active['started_at'] > duration:
            # It's expired, abandon it and create a new attempt
            conn.execute("UPDATE attempts SET status = 'abandoned' WHERE attempt_id = ?", (active['attempt_id'],))
            conn.commit()
            active = None # proceed to create new
        else:
            attempt_id = active['attempt_id']
            
    if not active:
        # Enforce max 3 ongoing attempts rule across all tests:
        # If adding 1 new attempt would exceed 3 (i.e. currently >= 3), prune oldest so at most 2 remain before inserting
        ongoing_rows = conn.execute(
            "SELECT attempt_id FROM attempts WHERE user_id = ? AND status IN ('active', 'paused') ORDER BY started_at ASC",
            (user['id'],)
        ).fetchall()
        if len(ongoing_rows) >= 3:
            to_prune = len(ongoing_rows) - 2
            for r in ongoing_rows[:to_prune]:
                conn.execute("UPDATE attempts SET status = 'abandoned' WHERE attempt_id = ?", (r['attempt_id'],))
        
        attempt_id = str(uuid.uuid4())
        initial_state = {
            'answers': {},
            'question_states': {},
            'bookmarks': {},
            'current_question': 0,
            'remaining_seconds': duration,
            'status': 'active',
            'last_saved_at': now,
            'state_version': 1,
            'total_paused_seconds': 0,
            'last_paused_at': None
        }
        conn.execute(
            'INSERT INTO attempts (attempt_id, user_id, test_id, started_at, status, answers_json) VALUES (?, ?, ?, ?, ?, ?)',
            (attempt_id, user['id'], test_id, now, 'active', json.dumps(initial_state))
        )
        conn.commit()
        enforce_max_ongoing_attempts(user['id'], conn)
    else:
        enforce_max_ongoing_attempts(user['id'], conn)
    conn.close()
    
    session[f'active_attempt_{test_id}'] = attempt_id
    session[f'test_{test_id}_duration'] = duration

    # Phoenix V4 Telemetry: Server-derived exam start event
    try:
        record_event(
            event_type='exam_start',
            user_id=user['id'],
            session_id=session.get('session_id'),
            page=f"/test/{test_id}",
            metadata={'test_id': test_id, 'attempt_id': attempt_id},
            event_source='OBSERVED'
        )
    except Exception:
        pass

    return redirect(url_for('take_test', test_id=test_id))



@app.route('/test/<test_id>/restart', methods=['POST'])
@auth.login_required
def restart_test(test_id):
    """Restart a test — abandon current ongoing attempt and create a fresh one."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    test = load_test_from_any_source(test_id)
    if test is None:
        abort(404)
        
    conn = db.get_db()
    # Abandon any active/paused attempts on this test
    conn.execute(
        "UPDATE attempts SET status = 'abandoned' WHERE user_id = ? AND test_id = ? AND status IN ('active', 'paused')",
        (user['id'], test_id)
    )
    # Clear any saved bookmarks for this test to guarantee a completely fresh attempt
    conn.execute(
        "DELETE FROM bookmarks WHERE user_id = ? AND test_id = ?",
        (user['id'], test_id)
    )
    
    # Enforce max 3 ongoing attempts rule
    ongoing_rows = conn.execute(
        "SELECT attempt_id FROM attempts WHERE user_id = ? AND status IN ('active', 'paused') ORDER BY started_at ASC, attempt_id ASC",
        (user['id'],)
    ).fetchall()
    if len(ongoing_rows) >= 3:
        to_prune = len(ongoing_rows) - 2
        for r in ongoing_rows[:to_prune]:
            conn.execute("UPDATE attempts SET status = 'abandoned' WHERE attempt_id = ?", (r['attempt_id'],))
            
    attempt_id = str(uuid.uuid4())
    now = int(time.time())
    duration = test.get('duration_minutes', 180) * 60
    initial_state = {
        'answers': {},
        'question_states': {},
        'bookmarks': {},
        'current_question': 0,
        'remaining_seconds': duration,
        'status': 'active',
        'last_saved_at': now,
        'state_version': 1,
        'total_paused_seconds': 0,
        'last_paused_at': None
    }
    conn.execute(
        'INSERT INTO attempts (attempt_id, user_id, test_id, started_at, status, answers_json) VALUES (?, ?, ?, ?, ?, ?)',
        (attempt_id, user['id'], test_id, now, 'active', json.dumps(initial_state))
    )
    conn.commit()
    enforce_max_ongoing_attempts(user['id'], conn)
    conn.close()
    
    session[f'active_attempt_{test_id}'] = attempt_id
    session[f'test_{test_id}_duration'] = duration
    
    return redirect(url_for('take_test', test_id=test_id))


@app.route('/test/<test_id>/state')
@auth.login_required
def get_test_state(test_id):
    """Authoritative test state endpoint for client reconciliation and recovery."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return jsonify({'status': 'error', 'message': 'Access denied'}), 403
        
    attempt_id = session.get(f'active_attempt_{test_id}')
    conn = db.get_db()
    enforce_max_ongoing_attempts(user['id'], conn)
    if not attempt_id:
        active_row = conn.execute(
            "SELECT attempt_id FROM attempts WHERE user_id = ? AND test_id = ? AND status IN ('active', 'paused') ORDER BY started_at DESC, attempt_id DESC LIMIT 1",
            (user['id'], test_id)
        ).fetchone()
        if active_row:
            attempt_id = active_row['attempt_id']
            session[f'active_attempt_{test_id}'] = attempt_id
            
    if not attempt_id:
        conn.close()
        return jsonify({'status': 'error', 'message': 'No active attempt'}), 404
        
    attempt = conn.execute("SELECT * FROM attempts WHERE attempt_id = ? AND status IN ('active', 'paused')", (attempt_id,)).fetchone()
    conn.close()
    if not attempt:
        return jsonify({'status': 'error', 'message': 'Attempt not found'}), 404
        
    duration = session.get(f'test_{test_id}_duration', 180 * 60)
    state, active_elapsed = update_timer_state(attempt, duration)
    remaining = max(0, int(duration - active_elapsed))
    
    return jsonify({
        'status': 'ok',
        'answers': state.get('answers', {}),
        'question_states': state.get('question_states', {}),
        'bookmarks': state.get('bookmarks', {}),
        'current_question': state.get('current_question', 0),
        'remaining_seconds': remaining,
        'state_version': state.get('state_version', 1)
    })


@app.route('/test/<test_id>')
@auth.login_required
def take_test(test_id):
    """The actual exam interface."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    test = load_test_from_any_source(test_id)
    if test is None:
        abort(404)

    attempt_id = session.get(f'active_attempt_{test_id}')
    conn = db.get_db()
    enforce_max_ongoing_attempts(user['id'], conn)
    if not attempt_id:
        active_row = conn.execute(
            "SELECT attempt_id FROM attempts WHERE user_id = ? AND test_id = ? AND status IN ('active', 'paused') ORDER BY started_at DESC, attempt_id DESC LIMIT 1",
            (user['id'], test_id)
        ).fetchone()
        if active_row:
            attempt_id = active_row['attempt_id']
            session[f'active_attempt_{test_id}'] = attempt_id
        else:
            conn.close()
            return redirect(url_for('instructions', test_id=test_id))

    attempt = conn.execute("SELECT * FROM attempts WHERE attempt_id = ? AND status IN ('active', 'paused')", (attempt_id,)).fetchone()
    conn.close()
    
    if not attempt:
        # Check if it was submitted
        conn = db.get_db()
        submitted = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND status = ?', (attempt_id, 'submitted')).fetchone()
        conn.close()
        if submitted:
            return redirect(url_for('result', test_id=test_id))
        return redirect(url_for('instructions', test_id=test_id))

    start_time = attempt['started_at']
    duration = session.get(f'test_{test_id}_duration', 180 * 60)
    state, active_elapsed = update_timer_state(attempt, duration)
    remaining = max(0, duration - active_elapsed)

    if remaining <= 0:
        return redirect(url_for('submit_test', test_id=test_id))

    # Update attempt with migrated state if needed
    conn = db.get_db()
    conn.execute('UPDATE attempts SET answers_json = ?, status = ? WHERE attempt_id = ?', (json.dumps(state), 'active', attempt_id))
    conn.commit()
    conn.close()

    # Get sanitized questions for the client
    client_questions = data_loader.get_questions_for_client(test)
    
    # Get user bookmarks
    conn = db.get_db()
    user_bookmarks = conn.execute('SELECT question_index FROM bookmarks WHERE user_id = ? AND test_id = ?', (user['id'], test_id)).fetchall()
    conn.close()
    
    # Merge DB bookmarks with JSON state bookmarks
    bookmarks_dict = {row['question_index']: True for row in user_bookmarks}
    if state.get('bookmarks'):
        for k, v in state['bookmarks'].items():
            if v: bookmarks_dict[int(k)] = True

    return render_template('test.html',
                           test=test,
                           test_id=test_id,
                           attempt_id=attempt_id,
                           questions_json=json.dumps(client_questions, ensure_ascii=False),
                           saved_answers_json=json.dumps(state['answers']),
                           saved_states_json=json.dumps(state.get('question_states', {})),
                           current_question=state.get('current_question', 0),
                           state_version=state.get('state_version', 1),
                           bookmarks_json=json.dumps(bookmarks_dict),
                           remaining_seconds=int(remaining),
                           start_time=start_time,
                           duration=duration,
                           has_sections=len(test['sections']) > 1,
                           needs_mathjax=True,
                           needs_chartjs=True)


@app.route('/test/<test_id>/submit', methods=['POST', 'GET'])
@auth.login_required
def submit_test(test_id):
    """Submit test answers for scoring."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    test = load_test_from_any_source(test_id)
    if test is None:
        abort(404)

    attempt_id = session.get(f'active_attempt_{test_id}')
    if not attempt_id:
        return redirect(url_for('home'))

    conn = db.get_db()
    attempt = conn.execute("SELECT * FROM attempts WHERE attempt_id = ? AND status IN ('active', 'paused')", (attempt_id,)).fetchone()
    
    if not attempt:
        conn.close()
        # Might already be submitted (double submit)
        if request.method == 'POST':
            return jsonify({'status': 'ok', 'redirect': url_for('result', test_id=test_id)})
        return redirect(url_for('result', test_id=test_id))

    start_time = attempt['started_at']
    duration = test.get('duration_minutes', 180) * 60
    state, active_elapsed = update_timer_state(attempt, duration)
    time_taken = min(int(active_elapsed), duration)

    if request.method == 'POST':
        try:
            payload = request.get_json() or {}
            submitted_answers = payload.get('answers', payload) if 'answers' in payload else payload
        except Exception:
            submitted_answers = {}
    else:
        submitted_answers = state.get('answers', {})

    result = calculate_result(test, submitted_answers, time_taken)
    
    conn.execute(
        'UPDATE attempts SET status = ?, submitted_at = ?, score = ?, max_score = ?, accuracy = ?, answers_json = ?, result_json = ? WHERE attempt_id = ?',
        ('submitted', int(time.time()), result['score'], result['max_score'], result['accuracy'], json.dumps(submitted_answers), json.dumps(result), attempt_id)
    )
    conn.commit()
    conn.close()

    # Phoenix V4 Telemetry: Server-derived exam submit event (zero-leak: no question/answer data logged)
    try:
        record_event(
            event_type='exam_submit',
            user_id=user['id'],
            session_id=session.get('session_id'),
            page=f"/test/{test_id}",
            metadata={'test_id': test_id, 'attempt_id': attempt_id, 'score': result.get('score'), 'accuracy': result.get('accuracy')},
            event_source='OBSERVED'
        )
    except Exception:
        pass

    if request.method == 'POST':
        return jsonify({'status': 'ok', 'redirect': url_for('result', test_id=test_id)})
    return redirect(url_for('result', test_id=test_id))


@app.route('/test/<test_id>/result')
@auth.login_required
def result(test_id):
    """Result / report card page."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    attempt_id = request.args.get('attempt_id')
    
    conn = db.get_db()
    if attempt_id:
        attempt = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND user_id = ?', (attempt_id, user['id'])).fetchone()
    else:
        attempt = conn.execute('SELECT * FROM attempts WHERE test_id = ? AND user_id = ? AND status = ? ORDER BY submitted_at DESC LIMIT 1', (test_id, user['id'], 'submitted')).fetchone()
    conn.close()
    
    if not attempt:
        return redirect(url_for('home'))

    result_data = json.loads(attempt['result_json'])
    return render_template('result.html', result=result_data, test_id=test_id, needs_mathjax=True, needs_chartjs=True)


@app.route('/test/<test_id>/reattempt', methods=['POST'])
@auth.login_required
def reattempt_test(test_id):
    """
    Start a fresh attempt. Old unsubmitted attempts are marked abandoned.
    """
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    conn = db.get_db()
    # Abandon any currently active attempt
    conn.execute('UPDATE attempts SET status = ? WHERE user_id = ? AND test_id = ? AND status = ?', ('abandoned', user['id'], test_id, 'active'))
    conn.commit()
    conn.close()
    
    session.pop(f'active_attempt_{test_id}', None)
    
    return redirect(url_for('start_test', test_id=test_id)), 307



@app.route('/test/<test_id>/review')
@auth.login_required
def review(test_id):
    """Question-by-question review with solutions."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        return render_template('locked.html', test_id=test_id)
        
    attempt_id = request.args.get('attempt_id')
    
    conn = db.get_db()
    if attempt_id:
        attempt = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND user_id = ?', (attempt_id, user['id'])).fetchone()
    else:
        attempt = conn.execute('SELECT * FROM attempts WHERE test_id = ? AND user_id = ? AND status = ? ORDER BY submitted_at DESC LIMIT 1', (test_id, user['id'], 'submitted')).fetchone()
    
    # Get bookmarks for this test
    bookmarks = conn.execute('SELECT question_index FROM bookmarks WHERE user_id = ? AND test_id = ?', (user['id'], test_id)).fetchall()
    bookmarked_indices = [b['question_index'] for b in bookmarks]
    conn.close()
    
    if not attempt:
        return redirect(url_for('home'))

    result_data = json.loads(attempt['result_json'])

    # Re-fetch fresh solution_html from data_loader to override stale stored values
    test = load_test_from_any_source(test_id)
    if test:
        test_questions = test.get('questions', [])
        for rq in result_data.get('questions', []):
            q_idx = rq.get('index', -1)
            if 0 <= q_idx < len(test_questions):
                fresh_solution = test_questions[q_idx].get('solution_html', '')
                if fresh_solution:
                    rq['solution_html'] = fresh_solution

    return render_template('review.html', result=result_data, test_id=test_id, bookmarked_indices=bookmarked_indices, has_pdf=test.get('has_pdf', False) if test else False, needs_mathjax=True)


@app.route('/test/<test_id>/save-answers', methods=['POST'])
@app.route('/test/<test_id>/save', methods=['POST'])
@auth.login_required
def save_answers(test_id):
    """Periodically save answers from the client (for crash recovery)."""
    try:
        user = auth.get_current_user()
        if not auth.can_access_test(user, test_id):
            return jsonify({'status': 'error', 'message': 'Access denied'}), 403
            
        attempt_id = session.get(f'active_attempt_{test_id}')
        if not attempt_id:
            return jsonify({'status': 'error', 'message': 'No active attempt'}), 400
            
        payload = request.get_json() or {}
        
        conn = db.get_db()
        attempt = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND status = ?', (attempt_id, 'active')).fetchone()
        if not attempt:
            conn.close()
            return jsonify({'status': 'error', 'message': 'Attempt not active'}), 400
            
        current_state = get_attempt_state(attempt)
        client_version = payload.get('state_version', 0)
        
        if client_version <= current_state.get('state_version', 0):
            # Stale request, reject with 409 conflict to prevent overwriting newer state
            conn.close()
            return jsonify({
                'status': 'conflict',
                'conflict': True,
                'message': 'Stale state version rejected',
                'server_state_version': current_state.get('state_version', 0)
            }), 409
            
        # Merge new state
        current_state['answers'] = payload.get('answers', current_state.get('answers', {}))
        current_state['question_states'] = payload.get('question_states', current_state.get('question_states', {}))
        current_state['bookmarks'] = payload.get('bookmarks', current_state.get('bookmarks', {}))
        current_state['current_question'] = payload.get('current_question', current_state.get('current_question', 0))
        current_state['remaining_seconds'] = payload.get('remaining_seconds', current_state.get('remaining_seconds'))
        current_state['state_version'] = client_version
        current_state['last_saved_at'] = int(time.time())
        
        conn.execute('UPDATE attempts SET answers_json = ? WHERE attempt_id = ? AND user_id = ? AND status = ?', (json.dumps(current_state), attempt_id, user['id'], 'active'))
        conn.commit()
        conn.close()
        
        return jsonify({'status': 'ok'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/test/<test_id>/pause', methods=['POST'])
@auth.login_required
def pause_test(test_id):
    """Pause the test (e.g. tab closed or beforeunload)."""
    try:
        user = auth.get_current_user()
        attempt_id = session.get(f'active_attempt_{test_id}')
        if not attempt_id:
            return jsonify({'status': 'ok'})
            
        conn = db.get_db()
        attempt = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND status = ?', (attempt_id, 'active')).fetchone()
        if attempt:
            state = get_attempt_state(attempt)
            state['status'] = 'paused'
            state['last_paused_at'] = int(time.time())
            conn.execute('UPDATE attempts SET status = ?, answers_json = ? WHERE attempt_id = ?', ('paused', json.dumps(state), attempt_id))
            conn.commit()
        conn.close()
        return jsonify({'status': 'ok'})
    except Exception:
        return jsonify({'status': 'error'}), 500


@app.route('/test/<test_id>/bookmark/<int:q_index>', methods=['POST'])
@auth.login_required
def toggle_bookmark(test_id, q_index):
    """Toggle a bookmark for a specific question."""
    try:
        user = auth.get_current_user()
        if not auth.can_access_test(user, test_id) and test_id != 'saved':
            return jsonify({'status': 'error', 'message': 'Access denied'}), 403
            
        data = request.get_json() or {}
        is_bookmarked = data.get('bookmarked', False)
        
        conn = db.get_db()
        if is_bookmarked:
            conn.execute('DELETE FROM bookmarks WHERE user_id = ? AND test_id = ? AND question_index = ?', (user['id'], test_id, q_index))
            conn.execute('INSERT INTO bookmarks (user_id, test_id, question_index) VALUES (?, ?, ?)', (user['id'], test_id, q_index))
        else:
            conn.execute('DELETE FROM bookmarks WHERE user_id = ? AND test_id = ? AND question_index = ?', (user['id'], test_id, q_index))
        conn.commit()
        conn.close()
        return jsonify({'status': 'ok', 'bookmarked': is_bookmarked})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/test/<test_id>/time-remaining')
@auth.login_required
def time_remaining(test_id):
    """Get server-side remaining time."""
    attempt_id = session.get(f'active_attempt_{test_id}')
    if not attempt_id:
        return jsonify({'remaining': 0})
        
    conn = db.get_db()
    attempt = conn.execute("SELECT * FROM attempts WHERE attempt_id = ? AND status IN ('active', 'paused')", (attempt_id,)).fetchone()
    conn.close()
    
    if not attempt:
        return jsonify({'remaining': 0})
        
    duration = session.get(f'test_{test_id}_duration', 180 * 60)
    state, active_elapsed = update_timer_state(attempt, duration)
    remaining = max(0, int(duration - active_elapsed))
    
    return jsonify({'remaining': remaining, 'status': state.get('status', 'active')})




@app.route('/snapshot/<test_id>')
@auth.login_required
def serve_snapshot(test_id):
    """Serve the original PDF snapshot for a test."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        abort(403, description="You do not have access to this test.")
        
    folder_name = data_loader._find_folder_for_test_id(QUESTIONS_DIR, test_id)
    folder_name_exp = data_loader._find_folder_for_test_id(EXPANDED_DIR, test_id)
    
    if not folder_name and not folder_name_exp:
        abort(404)
        
    snapshot_dir = os.path.join(BASE_DIR, 'questions_snapshot')
    
    # Check standard snapshot directory
    if folder_name and os.path.exists(os.path.join(snapshot_dir, f"{folder_name}.pdf")):
        return send_from_directory(snapshot_dir, f"{folder_name}.pdf")
    if folder_name_exp and os.path.exists(os.path.join(snapshot_dir, f"{folder_name_exp}.pdf")):
        return send_from_directory(snapshot_dir, f"{folder_name_exp}.pdf")
    if os.path.exists(os.path.join(snapshot_dir, f"{test_id}.pdf")):
        return send_from_directory(snapshot_dir, f"{test_id}.pdf")
        
    # Check within expanded test folder directly
    if folder_name_exp:
        exp_dir = os.path.join(EXPANDED_DIR, folder_name_exp)
        if os.path.exists(os.path.join(exp_dir, f"{folder_name_exp}.pdf")):
            return send_from_directory(exp_dir, f"{folder_name_exp}.pdf")
        if os.path.exists(os.path.join(exp_dir, f"{test_id}.pdf")):
            return send_from_directory(exp_dir, f"{test_id}.pdf")

    abort(404, description="Original snapshot not available for this test.")



# ──────────────────────────────────────────────────────────────
# Admin Routes
# ──────────────────────────────────────────────────────────────

@app.route('/admin')
@auth.admin_required
def admin_redirect():
    return redirect(url_for('master_controls_dashboard'))



@app.route('/master-controls')
@auth.admin_required
def master_controls_dashboard():
    conn = db.get_db()
    
    # Reconcile all users' active sessions to strictly guarantee <= 2
    users_with_sessions = conn.execute("SELECT DISTINCT user_id FROM active_sessions").fetchall()
    for u in users_with_sessions:
        enforce_max_active_sessions(u['user_id'], conn)
    
    # Active sessions
    rows = conn.execute('SELECT * FROM active_sessions ORDER BY started_at DESC').fetchall()
    active_sessions = []
    for r in rows:
        d = dict(r)
        d['formatted_time'] = format_ist_timestamp(d.get('started_at'))
        active_sessions.append(d)
        
    audit_logs = conn.execute("SELECT * FROM audit_log ORDER BY timestamp DESC LIMIT 50").fetchall()
    conn.close()
    
    users = auth.load_users()
    all_tests = data_loader.discover_tests(QUESTIONS_DIR) + data_loader.discover_tests(EXPANDED_DIR)
    
    # attach 'enabled' status to tests
    for t in all_tests:
        t['enabled'] = auth.is_test_enabled(t['test_id'])
        
    # Gather unique provider/year combinations and their branches
    provider_access_inventory = {}
    for t in all_tests:
        p = t.get('provider')
        y = t.get('year')
        b = t.get('branch')
        if p and y and b:
            key = (p, y)
            if key not in provider_access_inventory:
                provider_access_inventory[key] = set()
            provider_access_inventory[key].add(b)
            
    provider_years = []
    for (p, y), branches in provider_access_inventory.items():
        branch_str = ", ".join(sorted(list(branches)))
        provider_years.append({'provider': p, 'year': y, 'branches': branch_str})
    provider_years.sort(key=lambda x: (x['provider'], x['year']))
    
    # Load all provider access rules
    conn = db.get_db()
    access_rows = conn.execute('SELECT user_id, provider, year FROM provider_access').fetchall()
    
    user_access = {}
    for r in access_rows:
        uid = r['user_id']
        if uid not in user_access:
            user_access[uid] = []
        p, y = r['provider'], r['year']
        b = ""
        for py in provider_years:
            if py['provider'] == p and py['year'] == y:
                b = py['branches']
                break
        user_access[uid].append({'provider': p, 'year': y, 'branches': b})
        
    conn.close()
    
    return render_template('admin.html', active_sessions=active_sessions, users=users, audit_logs=audit_logs, all_tests=all_tests, provider_years=provider_years, user_access=user_access)

@app.route('/master-controls/clear_logs', methods=['POST'])
@auth.admin_required
def admin_clear_logs():
    conn = db.get_db()
    try:
        conn.execute('DELETE FROM audit_log')
        conn.execute("INSERT INTO audit_log (timestamp, admin_id, action, target_user, details) VALUES (?, ?, ?, ?, ?)",
                     (int(time.time()), auth.get_current_user()['id'], 'Clear Logs', 'SYSTEM', "Cleared all audit logs"))
        conn.commit()
    except Exception:
        conn.rollback()
    finally:
        conn.close()
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/provider-access/grant', methods=['POST'])
@auth.admin_required
def admin_grant_provider_access():
    user_id = request.form.get('user_id')
    provider_years = request.form.getlist('provider_year')
    if user_id and provider_years:
        conn = db.get_db()
        try:
            for py in provider_years:
                if '|' not in py: continue
                provider, year = py.split('|')
                
                # Check existence to avoid unique constraint errors breaking the transaction
                row = conn.execute('SELECT 1 FROM provider_access WHERE user_id = ? AND provider = ? AND year = ?', (user_id, provider, year)).fetchone()
                if not row:
                    conn.execute('INSERT INTO provider_access (user_id, provider, year, granted_at) VALUES (?, ?, ?, ?)',
                                 (user_id, provider, year, int(time.time())))
                    conn.execute("INSERT INTO audit_log (timestamp, admin_id, action, target_user, details) VALUES (?, ?, ?, ?, ?)",
                                 (int(time.time()), auth.get_current_user()['id'], 'Grant Provider Access', user_id, f"Granted access to {provider} {year}"))
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/provider-access/revoke', methods=['POST'])
@auth.admin_required
def admin_revoke_provider_access():
    user_id = request.form.get('user_id')
    provider_years = request.form.getlist('provider_year')
    if user_id and provider_years:
        conn = db.get_db()
        try:
            for py in provider_years:
                if '|' not in py: continue
                provider, year = py.split('|')
                conn.execute('DELETE FROM provider_access WHERE user_id = ? AND provider = ? AND year = ?',
                             (user_id, provider, year))
                conn.execute("INSERT INTO audit_log (timestamp, admin_id, action, target_user, details) VALUES (?, ?, ?, ?, ?)",
                             (int(time.time()), auth.get_current_user()['id'], 'Revoke Provider Access', user_id, f"Revoked access to {provider} {year}"))
            conn.commit()
        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()
    return redirect(url_for('master_controls_dashboard'))


@app.route('/master-controls/test/<test_id>/toggle', methods=['POST'])
@auth.admin_required
def admin_toggle_test(test_id):
    import json
    tests_json = os.path.join(os.path.dirname(__file__), 'data', 'tests.json')
    if not os.path.exists(tests_json):
        with open(tests_json, 'w') as f:
            json.dump({}, f)
    with open(tests_json, 'r') as f:
        data = json.load(f)
        
    if test_id not in data:
        data[test_id] = {'enabled': True}
    data[test_id]['enabled'] = not data[test_id]['enabled']
    
    with open(tests_json, 'w') as f:
        json.dump(data, f, indent=4)
        
    conn = db.get_db()
    conn.execute("INSERT INTO audit_log (admin_user, action, target_test, details) VALUES (?, ?, ?, ?)",
                 (auth.get_current_user()['id'], 'Toggle Test Enabled', test_id, f"Set enabled to {data[test_id]['enabled']}"))
    conn.commit()
    conn.close()
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/user/<user_id>/test/<test_id>/grant', methods=['POST'])
@auth.admin_required
def admin_grant_test_user(user_id, test_id):
    conn = db.get_db()
    row = conn.execute('SELECT allowed_tests FROM users WHERE username = ?', (user_id,)).fetchone()
    if row:
        import json
        allowed = json.loads(row['allowed_tests']) if row['allowed_tests'] else []
        if test_id not in allowed:
            allowed.append(test_id)
            conn.execute('UPDATE users SET allowed_tests = ? WHERE username = ?', (json.dumps(allowed), user_id))
            conn.commit()
    conn.close()
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/user/<user_id>/test/<test_id>/revoke', methods=['POST'])
@auth.admin_required
def admin_revoke_test_user(user_id, test_id):
    conn = db.get_db()
    row = conn.execute('SELECT allowed_tests FROM users WHERE username = ?', (user_id,)).fetchone()
    if row:
        import json
        allowed = json.loads(row['allowed_tests']) if row['allowed_tests'] else []
        if test_id in allowed:
            allowed.remove(test_id)
            conn.execute('UPDATE users SET allowed_tests = ? WHERE username = ?', (json.dumps(allowed), user_id))
            conn.commit()
    conn.close()
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/user/create', methods=['POST'])
@auth.admin_required
def admin_create_user():
    username = request.form.get('username')
    name = request.form.get('name')
    password = request.form.get('password')
    
    if username and name and password:
        conn = db.get_db()
        exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (username,)).fetchone()
        if not exists:
            from werkzeug.security import generate_password_hash
            conn.execute('INSERT INTO users (username, name, email, password_hash, is_active, is_admin, allowed_tests, allowed_all_tests) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                         (username, name, f"{username}@example.com", generate_password_hash(password), 1, 0, '[]', 0))
            conn.commit()
        conn.close()
            
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/user/<user_id>/toggle', methods=['POST'])
@auth.admin_required
def admin_toggle_user(user_id):
    conn = db.get_db()
    row = conn.execute('SELECT is_active FROM users WHERE username = ?', (user_id,)).fetchone()
    if row and user_id != 'admin':
        new_active = 0 if row['is_active'] else 1
        conn.execute('UPDATE users SET is_active = ? WHERE username = ?', (new_active, user_id))
        conn.commit()
        
        if not new_active:
            conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
            conn.commit()
    conn.close()
            
    return redirect(url_for('master_controls_dashboard'))





@app.route('/history')
@auth.login_required
def attempt_history():
    user = auth.get_current_user()
    if not user:
        return redirect(url_for('login'))
        
    conn = db.get_db()
    rows = conn.execute('SELECT attempt_id, test_id, started_at, score, max_score, submitted_at FROM attempts WHERE user_id = ? ORDER BY started_at DESC', (user['id'],)).fetchall()
    
    # We need test titles. Let's load data loader test index briefly or just pass test_ids.
    # Actually, we can just load the test metadata.
    tests = data_loader.discover_tests(QUESTIONS_DIR) + data_loader.discover_tests(EXPANDED_DIR)
    test_dict = {t['test_id']: t['title'] for t in tests}
    
    history_data = []
    # group attempts by test to calculate attempt number
    test_attempt_counts = {}
    
    # Reversing rows so we can count attempts correctly, then re-reversing for display
    reversed_rows = list(reversed(rows))
    for r in reversed_rows:
        tid = r['test_id']
        test_attempt_counts[tid] = test_attempt_counts.get(tid, 0) + 1
        
        acc = 0
        if r['max_score'] and r['max_score'] > 0:
            acc = (r['score'] / r['max_score']) * 100
            
        date_str = format_ist_timestamp(r['started_at'])
        history_data.append({
            'attempt_id': r['attempt_id'],
            'test_id': tid,
            'title': test_dict.get(tid, 'Unknown Test'),
            'attempt_num': test_attempt_counts[tid],
            'score': r['score'],
            'max_score': r['max_score'],
            'accuracy': acc,
            'date': date_str,
            'completed': bool(r['submitted_at'])
        })
        
    history_data.reverse()
    conn.close()
    
    return render_template('history.html', history=history_data)

@app.route('/master-controls/user/<user_id>/clear_data', methods=['POST'])
@auth.admin_required
def master_clear_user_data(user_id):
    users = auth.load_users()
    if user_id not in users:
        abort(404, description="User not found")
        
    conn = db.get_db()
    try:
        # Delete attempts and sessions
        conn.execute('DELETE FROM attempts WHERE user_id = ?', (user_id,))
        conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
        
        # Audit log
        admin_id = auth.get_current_user()['id']
        conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                     (admin_id, 'USER_DATA_CLEARED', user_id, f'Cleared all test data for {user_id}', int(time.time())))
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()
    
    return jsonify({"status": "success"})

@app.route('/master-controls/user/<user_id>/delete', methods=['POST'])
@auth.admin_required
def master_delete_user(user_id):
    conn = db.get_db()
    row = conn.execute('SELECT is_admin FROM users WHERE username = ?', (user_id,)).fetchone()
    if not row:
        abort(404, description="User not found")
        
    admin_count = conn.execute('SELECT COUNT(*) as c FROM users WHERE is_admin = 1').fetchone()['c']
    if row['is_admin'] and admin_count <= 1:
        return jsonify({"status": "error", "message": "Cannot delete the last admin"}), 400
        
    conn.execute('DELETE FROM users WHERE username = ?', (user_id,))
    conn.execute('DELETE FROM attempts WHERE user_id = ?', (user_id,))
    conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
    
    admin_id = auth.get_current_user()['id']
    conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                 (admin_id, 'USER_DELETED', user_id, f'Deleted user {user_id}', int(time.time())))
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success"})

@app.route('/master-controls/user/<user_id>/edit', methods=['POST'])
@auth.admin_required
def master_edit_user(user_id):
    data = request.get_json()
    admin_id = auth.get_current_user()['id']
    conn = db.get_db()
    
    exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (user_id,)).fetchone()
    if not exists:
        abort(404)
        
    if 'name' in data:
        conn.execute('UPDATE users SET name = ? WHERE username = ?', (data['name'], user_id))
        
    if 'password' in data and data['password']:
        new_hash = auth.hash_password(data['password'])
        conn.execute('UPDATE users SET password_hash = ? WHERE username = ?', (new_hash, user_id))
        # Kill active sessions for this user since password changed
        conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
        conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                     (admin_id, 'PASSWORD_CHANGED', user_id, f'Password changed by admin', int(time.time())))
    
    conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                 (admin_id, 'USER_UPDATED', user_id, f'Updated details for {user_id}', int(time.time())))
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success"})

@app.route('/master-controls/user/<user_id>/set_all_access', methods=['POST'])
@auth.admin_required
def master_set_all_access(user_id):
    grant = request.form.get('grant') == 'true'
    
    conn = db.get_db()
    exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (user_id,)).fetchone()
    if not exists:
        conn.close()
        abort(404, description="User not found")
        
    conn.execute('UPDATE users SET allowed_all_tests = ? WHERE username = ?', (1 if grant else 0, user_id))
    conn.commit()
    conn.close()
    
    action = 'GRANTED_ALL_TESTS' if grant else 'REVOKED_ALL_TESTS'
    admin_id = auth.get_current_user()['id']
    
    conn = db.get_db()
    conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                 (admin_id, action, user_id, f'{"Granted" if grant else "Revoked"} access to all tests', int(time.time())))
    conn.commit()
    conn.close()
    return redirect(url_for('master_controls_dashboard'))

@app.route('/master-controls/test/<test_id>/toggle', methods=['POST'])
@auth.admin_required
def master_toggle_test(test_id):
    data = request.get_json()
    enabled = data.get('enabled', False)
    
    auth.set_test_enabled(test_id, enabled)
    
    action = 'TEST_ENABLED' if enabled else 'TEST_DISABLED'
    admin_id = auth.get_current_user()['id']
    
    conn = db.get_db()
    conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                 (admin_id, action, test_id, f'Test {test_id} set to enabled={enabled}', int(time.time())))
    conn.commit()
    conn.close()
    
    return jsonify({"status": "success"})

@app.route('/master-controls/session/<session_id>/terminate', methods=['POST'])
@auth.admin_required
def admin_terminate_session(session_id):
    conn = db.get_db()
    conn.execute('DELETE FROM active_sessions WHERE session_id = ?', (session_id,))
    conn.commit()
    conn.close()
    return redirect(url_for('master_controls_dashboard'))

if __name__ == '__main__':

    print()
    print("  +-----------------------------------------------+")
    print("  |     GATE Practice Test Platform - Phase 2      |")
    print("  |                                                |")
    print("  |  Open:  http://127.0.0.1:5000                  |")
    print("  |  Stop:  Press Ctrl+C                           |")
    print("  +-----------------------------------------------+")
    print()
    app.run(debug=True, port=5000)


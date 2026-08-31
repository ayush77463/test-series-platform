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

if os.environ.get('FLASK_ENV') == 'production':
    app.config['SESSION_COOKIE_SECURE'] = True
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

csrf = CSRFProtect(app)

@app.context_processor
def inject_user():
    return dict(current_user=auth.get_current_user())


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUESTIONS_DIR = os.path.join(BASE_DIR, 'questions')
SESSIONS_DIR = os.path.join(BASE_DIR, 'sessions')
os.makedirs(SESSIONS_DIR, exist_ok=True)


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
    try:
        conn = db.get_db()
        conn.execute('SELECT 1')
        conn.close()
        return jsonify({"status": "ok"}), 200
    except Exception as e:
        return jsonify({"status": "error"}), 503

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
            
            if row and bool(row['is_active']) and check_password_hash(row['password_hash'], password):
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
                    (session_id, actual_username, int(time.time()), int(time.time()), request.remote_addr, request.user_agent.string)
                )
                
                conn.execute(
                    '''DELETE FROM active_sessions 
                       WHERE user_id = ? 
                         AND session_id NOT IN (
                             SELECT session_id FROM active_sessions 
                             WHERE user_id = ? 
                             ORDER BY started_at DESC 
                             LIMIT 2
                         )''',
                    (actual_username, actual_username)
                )
                
                conn.commit()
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
    if session_id:
        conn = db.get_db()
        conn.execute('DELETE FROM active_sessions WHERE session_id = ?', (session_id,))
        conn.commit()
        conn.close()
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
    
    # Bulk query to eliminate N+1 problem on homepage
    all_rows = conn.execute('SELECT * FROM attempts WHERE user_id = ? AND status = ? ORDER BY submitted_at ASC', (user['id'], 'submitted')).fetchall()
    
    attempts_by_test = {}
    for r in all_rows:
        tid = r['test_id']
        if tid not in attempts_by_test:
            attempts_by_test[tid] = []
        attempts_by_test[tid].append(r)

    for t in tests:
        test_id = t['test_id']
        t['allowed'] = auth.can_access_test(user, test_id)
        
        # Use pre-fetched results from memory instead of hitting the DB
        rows = attempts_by_test.get(test_id, [])
        
        history = []
        for r in rows:
            res = json.loads(r['result_json'])
            res['timestamp'] = r['submitted_at']
            history.append(res)
            global_history.append(res)
            
        if history:
            total_tests_attempted += 1
            best_attempt = max(history, key=lambda x: x.get('score', 0))
            t['best_score'] = best_attempt.get('score', 0)
            t['best_max'] = best_attempt.get('max_score', 0)
            t['best_accuracy'] = best_attempt.get('accuracy', 0)
            t['attempts'] = len(history)
            
            total_score += best_attempt.get('score', 0)
            total_max_score += best_attempt.get('max_score', 0)
        else:
            t['attempts'] = 0

        cat = t['category']
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(t)
        
    conn.close()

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
    chart_data = [round((h.get('score', 0) / h.get('max_score', 1)) * 100, 1) for h in global_history]

    user = auth.get_current_user()
    return render_template('index.html', categories=ordered_cats, total_tests=len(tests), total_attempted=total_tests_attempted, overall_accuracy=overall_accuracy, total_minutes_spent=total_minutes_spent, chart_labels=chart_labels, chart_data=chart_data, user=user)


@app.route('/test/<test_id>/instructions')
@auth.login_required
def instructions(test_id):
    """Instructions page before starting the test."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        abort(403, description="You do not have access to this test.")
        
    test = data_loader.load_test(QUESTIONS_DIR, test_id)
    if test is None:
        abort(404)

    total_marks = sum(q['marks'] for q in test['questions'])
    
    type_counts = {}
    for q in test['questions']:
        t = q['type']
        type_counts[t] = type_counts.get(t, 0) + 1

    return render_template('instructions.html',
                           test=test,
                           test_id=test_id,
                           total_marks=total_marks,
                           type_counts=type_counts)

@app.route('/test/<test_id>/start', methods=['POST'])
@auth.login_required
def start_test(test_id):
    """Start a test — create attempt in DB."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        abort(403, description="You do not have access to this test.")
        
    test = data_loader.load_test(QUESTIONS_DIR, test_id)
    if test is None:
        abort(404)
        
    conn = db.get_db()
    # Check if there's already an active attempt for this user on this test
    active = conn.execute('SELECT attempt_id FROM attempts WHERE user_id = ? AND test_id = ? AND status = ?', (user['id'], test_id, 'active')).fetchone()
    
    if active:
        attempt_id = active['attempt_id']
    else:
        attempt_id = str(uuid.uuid4())
        duration = test.get('duration_minutes', 180) * 60
        conn.execute(
            'INSERT INTO attempts (attempt_id, user_id, test_id, started_at, status, answers_json) VALUES (?, ?, ?, ?, ?, ?)',
            (attempt_id, user['id'], test_id, int(time.time()), 'active', '{}')
        )
        conn.commit()
    conn.close()
    
    session[f'active_attempt_{test_id}'] = attempt_id
    session[f'test_{test_id}_duration'] = test.get('duration_minutes', 180) * 60

    return redirect(url_for('take_test', test_id=test_id))


@app.route('/test/<test_id>')
@auth.login_required
def take_test(test_id):
    """The actual exam interface."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        abort(403, description="You do not have access to this test.")
        
    test = data_loader.load_test(QUESTIONS_DIR, test_id)
    if test is None:
        abort(404)

    attempt_id = session.get(f'active_attempt_{test_id}')
    if not attempt_id:
        return redirect(url_for('instructions', test_id=test_id))

    conn = db.get_db()
    attempt = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND status = ?', (attempt_id, 'active')).fetchone()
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
    elapsed = time.time() - start_time
    remaining = max(0, duration - elapsed)

    if remaining <= 0:
        return redirect(url_for('submit_test', test_id=test_id))

    # Get sanitized questions for the client
    client_questions = data_loader.get_questions_for_client(test)
    
    answers = attempt['answers_json'] or '{}'

    return render_template('test.html',
                           test=test,
                           test_id=test_id,
                           questions_json=json.dumps(client_questions, ensure_ascii=False),
                           saved_answers_json=answers,
                           remaining_seconds=int(remaining),
                           start_time=start_time,
                           duration=duration,
                           has_sections=len(test['sections']) > 1)


@app.route('/test/<test_id>/submit', methods=['POST', 'GET'])
@auth.login_required
def submit_test(test_id):
    """Submit test answers for scoring."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        abort(403, description="You do not have access to this test.")
        
    test = data_loader.load_test(QUESTIONS_DIR, test_id)
    if test is None:
        abort(404)

    attempt_id = session.get(f'active_attempt_{test_id}')
    if not attempt_id:
        return redirect(url_for('home'))

    conn = db.get_db()
    attempt = conn.execute('SELECT * FROM attempts WHERE attempt_id = ? AND status = ?', (attempt_id, 'active')).fetchone()
    
    if not attempt:
        conn.close()
        # Might already be submitted (double submit)
        if request.method == 'POST':
            return jsonify({'status': 'ok', 'redirect': url_for('result', test_id=test_id)})
        return redirect(url_for('result', test_id=test_id))

    start_time = attempt['started_at']
    time_taken = int(time.time() - start_time)

    if request.method == 'POST':
        try:
            submitted_answers = request.get_json() or {}
        except Exception:
            submitted_answers = {}
    else:
        submitted_answers = json.loads(attempt['answers_json'] or '{}')

    result = calculate_result(test, submitted_answers, time_taken)
    
    conn.execute(
        'UPDATE attempts SET status = ?, submitted_at = ?, score = ?, max_score = ?, accuracy = ?, answers_json = ?, result_json = ? WHERE attempt_id = ?',
        ('submitted', int(time.time()), result['score'], result['max_score'], result['accuracy'], json.dumps(submitted_answers), json.dumps(result), attempt_id)
    )
    conn.commit()
    conn.close()

    if request.method == 'POST':
        return jsonify({'status': 'ok', 'redirect': url_for('result', test_id=test_id)})
    return redirect(url_for('result', test_id=test_id))


@app.route('/test/<test_id>/result')
@auth.login_required
def result(test_id):
    """Result / report card page."""
    user = auth.get_current_user()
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
    return render_template('result.html', result=result_data, test_id=test_id)


@app.route('/test/<test_id>/reattempt', methods=['POST'])
@auth.login_required
def reattempt_test(test_id):
    """
    Start a fresh attempt. Old unsubmitted attempts are marked abandoned.
    """
    user = auth.get_current_user()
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
    return render_template('review.html', result=result_data, test_id=test_id)


@app.route('/test/<test_id>/save-answers', methods=['POST'])
@auth.login_required
def save_answers(test_id):
    """Periodically save answers from the client (for crash recovery)."""
    try:
        user = auth.get_current_user()
        attempt_id = session.get(f'active_attempt_{test_id}')
        if not attempt_id:
            return jsonify({'status': 'error', 'message': 'No active attempt'}), 400
            
        answers = request.get_json() or {}
        conn = db.get_db()
        conn.execute('UPDATE attempts SET answers_json = ? WHERE attempt_id = ? AND user_id = ? AND status = ?', (json.dumps(answers), attempt_id, user['id'], 'active'))
        conn.commit()
        conn.close()
        
        return jsonify({'status': 'ok'})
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
    attempt = conn.execute('SELECT started_at FROM attempts WHERE attempt_id = ? AND status = ?', (attempt_id, 'active')).fetchone()
    conn.close()
    
    if not attempt:
        return jsonify({'remaining': 0})
        
    start_time = attempt['started_at']
    duration = session.get(f'test_{test_id}_duration', 180 * 60)
    elapsed = time.time() - start_time
    remaining = max(0, int(duration - elapsed))
    return jsonify({'remaining': remaining})


@app.route('/questions/<path:filepath>')
@auth.login_required
def serve_question_file(filepath):
    """Serve files from the questions/ directory (assets only)."""
    # Security: Only allow serving files from assets/ directories
    if '/assets/' not in filepath and '\\assets\\' not in filepath:
        abort(403, description="Access denied. Only asset files can be served directly.")
        
    return send_from_directory(QUESTIONS_DIR, filepath)


@app.route('/snapshot/<test_id>')
@auth.login_required
def serve_snapshot(test_id):
    """Serve the original PDF snapshot for a test."""
    user = auth.get_current_user()
    if not auth.can_access_test(user, test_id):
        abort(403, description="You do not have access to this test.")
        
    folder_name = data_loader._find_folder_for_test_id(QUESTIONS_DIR, test_id)
    if not folder_name:
        abort(404)
        
    pdf_filename = f"{folder_name}.pdf"
    snapshot_dir = os.path.join(BASE_DIR, 'questions_snapshot')
    
    if not os.path.exists(os.path.join(snapshot_dir, pdf_filename)):
        abort(404, description="Original snapshot not available for this test.")
        
    return send_from_directory(snapshot_dir, pdf_filename)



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
    
    
    # Active sessions
    rows = conn.execute('SELECT * FROM active_sessions ORDER BY started_at DESC').fetchall()
    active_sessions = []
    for r in rows:
        active_sessions.append(dict(r))
        
    audit_logs = conn.execute("SELECT * FROM audit_log ORDER BY timestamp DESC LIMIT 50").fetchall()
    conn.close()
    
    users = auth.load_users()
    all_tests = data_loader.discover_tests(QUESTIONS_DIR)
    
    # attach 'enabled' status to tests
    for t in all_tests:
        t['enabled'] = auth.is_test_enabled(t['test_id'])
    
    return render_template('admin.html', active_sessions=active_sessions, users=users, audit_logs=audit_logs, all_tests=all_tests)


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
    tests = data_loader.discover_tests(QUESTIONS_DIR)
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
            
        history_data.append({
            'attempt_id': r['attempt_id'],
            'test_id': tid,
            'title': test_dict.get(tid, 'Unknown Test'),
            'attempt_num': test_attempt_counts[tid],
            'score': r['score'],
            'max_score': r['max_score'],
            'accuracy': acc,
            'date': r['started_at'],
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


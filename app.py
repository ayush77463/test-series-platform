"""
GATE Practice Test Platform — Phase 2
======================================
Full examination engine with:
- Dynamic test discovery from data/ folder
- Server-side scoring with GATE CS marking scheme
- Session-based timer
- Section awareness (GA + CS for Full Mock Tests)
- MCQ / MSQ / NAT support

Run:  python app.py
Open: http://127.0.0.1:5000
"""

import json
import os
import time
import glob
import math
from flask import (
    Flask, render_template, send_from_directory, abort,
    request, session, redirect, url_for, jsonify
)

# ──────────────────────────────────────────────────────────────
# Flask Application
# ──────────────────────────────────────────────────────────────
app = Flask(__name__)
app.secret_key = 'gate-practice-platform-secret-key-2027'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')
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
# GATE CS Marking Configuration
# ──────────────────────────────────────────────────────────────

def is_full_mock_test(test):
    """Determine if a test is a Full Mock Test (65 questions, GA+CS)."""
    return (
        test.get('total_questions') == 65
        and 'full_test' in test.get('test_id', '').lower()
    )


def get_section_info(test, internal_index):
    """
    For Full Mock Tests, determine the section and section-local question number.

    GA: questions 0-9 (internal index), displayed as Q1-Q10
    CS: questions 10-64 (internal index), displayed as Q1-Q55

    For non-full-mock tests, section is the test category and
    question number is sequential.
    """
    if is_full_mock_test(test):
        if internal_index < 10:
            return {
                'section': 'GA',
                'section_name': 'General Aptitude',
                'question_number': internal_index + 1,
                'section_total': 10
            }
        else:
            return {
                'section': 'CS',
                'section_name': 'Computer Science',
                'question_number': internal_index - 10 + 1,
                'section_total': 55
            }
    else:
        return {
            'section': None,
            'section_name': None,
            'question_number': internal_index + 1,
            'section_total': test.get('total_questions', len(test.get('questions', [])))
        }


def get_gate_marks(test, internal_index, question_type):
    """
    Determine marks and negative marks for a question using
    the official GATE CS marking scheme.

    For Full Mock Tests:
        GA Q1-Q5:  1 mark     GA Q6-Q10:  2 marks
        CS Q1-Q25: 1 mark     CS Q26-Q55: 2 marks

    Negative marking (MCQ only):
        1-mark MCQ: -1/3
        2-mark MCQ: -2/3
        MSQ/NAT:    0

    For non-full-mock tests, use the marks from the JSON.
    """
    if is_full_mock_test(test):
        sec = get_section_info(test, internal_index)
        qnum = sec['question_number']

        if sec['section'] == 'GA':
            marks = 1 if qnum <= 5 else 2
        else:  # CS
            marks = 1 if qnum <= 25 else 2
    else:
        # Use marks from JSON data, default to 1
        question = test['questions'][internal_index]
        marks = question.get('marks', 1)

    # Determine negative marks
    if question_type == 'mcq':
        negative_marks = round(marks / 3, 4)
    else:
        # MSQ and NAT have no negative marking
        negative_marks = 0

    return marks, negative_marks


# ──────────────────────────────────────────────────────────────
# Test Discovery & Loading
# ──────────────────────────────────────────────────────────────

def discover_tests():
    """
    Discover all test JSON files in data/ directory.
    Returns a list of test metadata (without questions) for the listing page.
    """
    tests = []
    pattern = os.path.join(DATA_DIR, '*.json')

    for filepath in sorted(glob.glob(pattern)):
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # Determine category from test_id
            test_id = data.get('test_id', '')
            if 'full_test' in test_id:
                category = 'Full Test'
                category_order = 0
            elif 'subjectwise' in test_id:
                category = 'Subjectwise'
                category_order = 1
            elif 'topicwise' in test_id:
                category = 'Topicwise'
                category_order = 2
            elif 'weekly_quiz' in test_id:
                category = 'Weekly Quiz'
                category_order = 3
            elif 'demo' in test_id:
                category = 'Demo'
                category_order = 4
            else:
                category = 'Other'
                category_order = 5

            # Calculate total marks
            total_marks = 0
            if is_full_mock_test(data):
                total_marks = 100
            else:
                for i, q in enumerate(data.get('questions', [])):
                    m, _ = get_gate_marks(data, i, q.get('type', 'mcq'))
                    total_marks += m

            # Count question types
            type_counts = {}
            for q in data.get('questions', []):
                t = q.get('type', 'unknown')
                type_counts[t] = type_counts.get(t, 0) + 1

            tests.append({
                'test_id': test_id,
                'title': data.get('title', test_id),
                'total_questions': data.get('total_questions', 0),
                'duration_minutes': data.get('duration_minutes', 180),
                'total_marks': total_marks,
                'category': category,
                'category_order': category_order,
                'type_counts': type_counts,
                'filename': os.path.basename(filepath)
            })
        except Exception as e:
            print(f"Error loading {filepath}: {e}")

    # Sort by category order, then by title
    tests.sort(key=lambda t: (t['category_order'], t['title']))
    return tests


def load_test(test_id):
    """Load a full test JSON by test_id."""
    filepath = os.path.join(DATA_DIR, f'{test_id}.json')
    if not os.path.exists(filepath):
        return None
    with open(filepath, 'r', encoding='utf-8') as f:
        return json.load(f)


def get_questions_for_client(test):
    """
    Prepare questions for the browser — WITHOUT correct answers.
    Uses internal array index as the unique ID.
    """
    client_questions = []
    is_mock = is_full_mock_test(test)

    for i, q in enumerate(test.get('questions', [])):
        sec = get_section_info(test, i)
        marks, neg = get_gate_marks(test, i, q.get('type', 'mcq'))

        client_q = {
            'index': i,
            'type': q.get('type', 'unknown'),
            'question_html': q.get('question_html', ''),
            'question': q.get('question', ''),
            'question_images': q.get('question_images', []),
            'options': q.get('options', []),
            'marks': marks,
            'negative_marks': neg,
            'section': sec['section'],
            'section_name': sec['section_name'],
            'question_number': sec['question_number'],
            'section_total': sec['section_total'],
            'original_id': q.get('id')
        }
        client_questions.append(client_q)

    return client_questions


# ──────────────────────────────────────────────────────────────
# Server-Side Scoring Engine
# ──────────────────────────────────────────────────────────────

def evaluate_mcq(student_answer, correct_answer):
    """
    Evaluate MCQ. student_answer is an option index (int) or None.
    correct_answer is the correct option index (int).
    Returns: 'correct', 'incorrect', or 'unattempted'
    """
    if student_answer is None:
        return 'unattempted'
    try:
        if int(student_answer) == int(correct_answer):
            return 'correct'
    except (ValueError, TypeError):
        pass
    return 'incorrect'


def evaluate_msq(student_answer, correct_options):
    """
    Evaluate MSQ. Exact set match required.
    student_answer: list of option indexes
    correct_options: list of correct option indexes
    Returns: 'correct', 'incorrect', or 'unattempted'
    """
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
    """
    Evaluate NAT. Check if student answer falls within [min, max].
    Returns: 'correct', 'incorrect', or 'unattempted'
    """
    if student_answer is None or student_answer == '':
        return 'unattempted'
    try:
        val = float(student_answer)
        fmin = float(answer_min)
        fmax = float(answer_max)
        # Use tolerance for floating point comparison at boundaries
        if fmin - 0.001 <= val <= fmax + 0.001:
            return 'correct'
    except (ValueError, TypeError):
        pass
    return 'incorrect'


def calculate_result(test, submitted_answers, time_taken_seconds=None):
    """
    Central scoring function. Evaluates all answers against the test data.

    Parameters:
        test: full test JSON data
        submitted_answers: dict mapping str(internal_index) -> answer value
        time_taken_seconds: time spent on the test

    Returns: complete result dict
    """
    questions = test.get('questions', [])
    is_mock = is_full_mock_test(test)

    result_questions = []
    total_score = 0
    max_score = 0
    correct_count = 0
    incorrect_count = 0
    unattempted_count = 0

    # Section-wise tracking
    sections = {}

    for i, q in enumerate(questions):
        qtype = q.get('type', 'unknown')
        answer_data = q.get('answer', {})
        sec = get_section_info(test, i)
        marks, negative_marks = get_gate_marks(test, i, qtype)

        max_score += marks

        # Get student's answer
        student_answer = submitted_answers.get(str(i))

        # Evaluate
        if qtype == 'mcq':
            correct_answer = answer_data.get('correct_option')
            status = evaluate_mcq(student_answer, correct_answer)
            correct_display = answer_data.get('correct_label', '')
            if not correct_display and correct_answer is not None:
                try:
                    correct_display = chr(ord('A') + int(correct_answer))
                except (ValueError, TypeError):
                    correct_display = str(correct_answer)
                    
            student_display = ''
            if student_answer is not None:
                try:
                    student_display = chr(ord('A') + int(student_answer))
                except (ValueError, TypeError):
                    student_display = str(student_answer)

        elif qtype == 'msq':
            correct_options = answer_data.get('correct_options', [])
            status = evaluate_msq(student_answer, correct_options)
            correct_labels = answer_data.get('correct_labels', [])
            
            if not correct_labels and correct_options:
                try:
                    correct_labels = [chr(ord('A') + int(x)) for x in correct_options]
                except (ValueError, TypeError):
                    correct_labels = [str(x) for x in correct_options]
            correct_display = ', '.join(correct_labels)
            
            if student_answer:
                try:
                    student_display = ', '.join(
                        chr(ord('A') + int(x)) for x in student_answer
                    )
                except (ValueError, TypeError):
                    student_display = str(student_answer)
            else:
                student_display = ''

        elif qtype == 'nat':
            ans_min = answer_data.get('min')
            ans_max = answer_data.get('max')
            status = evaluate_nat(student_answer, ans_min, ans_max)
            if ans_min == ans_max:
                correct_display = str(ans_min)
            else:
                correct_display = f"{ans_min} to {ans_max}"
            student_display = str(student_answer) if student_answer else ''

        else:
            status = 'unattempted'
            correct_display = ''
            student_display = ''

        # Calculate awarded marks
        if status == 'correct':
            awarded = marks
            neg = 0
            correct_count += 1
        elif status == 'incorrect':
            awarded = 0
            neg = negative_marks
            incorrect_count += 1
        else:
            awarded = 0
            neg = 0
            unattempted_count += 1

        total_score += awarded - neg

        # Track section-wise
        sec_key = sec['section'] or 'ALL'
        if sec_key not in sections:
            sections[sec_key] = {
                'name': sec['section_name'] or test.get('title', ''),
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
        sections[sec_key]['score'] += awarded - neg
        if status == 'correct':
            sections[sec_key]['correct'] += 1
            sections[sec_key]['attempted'] += 1
        elif status == 'incorrect':
            sections[sec_key]['incorrect'] += 1
            sections[sec_key]['attempted'] += 1
        else:
            sections[sec_key]['unattempted'] += 1

        result_questions.append({
            'index': i,
            'section': sec['section'],
            'section_name': sec['section_name'],
            'question_number': sec['question_number'],
            'type': qtype,
            'marks': marks,
            'negative_marks': negative_marks,
            'student_answer': student_display,
            'student_answer_raw': student_answer,
            'correct_answer': correct_display,
            'status': status,
            'awarded_marks': round(awarded - neg, 4),
            'question_html': q.get('question_html', ''),
            'question': q.get('question', ''),
            'question_images': q.get('question_images', []),
            'options': q.get('options', []),
            'solution_image': q.get('solution_image'),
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
        'is_full_mock': is_mock
    }


# ──────────────────────────────────────────────────────────────
# Routes
# ──────────────────────────────────────────────────────────────

@app.route('/')
def home():
    """Home page — categorized test listing."""
    tests = discover_tests()

    # Group by category
    categories = {}
    for t in tests:
        cat = t['category']
        if cat not in categories:
            categories[cat] = []
        categories[cat].append(t)

    # Order categories
    ordered_cats = sorted(
        categories.items(),
        key=lambda x: {'Full Test': 0, 'Subjectwise': 1, 'Topicwise': 2,
                        'Weekly Quiz': 3, 'Demo': 4, 'Other': 5}.get(x[0], 9)
    )

    return render_template('index.html',
                           categories=ordered_cats,
                           total_tests=len(tests))


@app.route('/test/<test_id>/instructions')
def instructions(test_id):
    """Instructions page before starting the test."""
    test = load_test(test_id)
    if test is None:
        abort(404)

    is_mock = is_full_mock_test(test)

    # Calculate total marks
    total_marks = 0
    if is_mock:
        total_marks = 100
    else:
        for i, q in enumerate(test.get('questions', [])):
            m, _ = get_gate_marks(test, i, q.get('type', 'mcq'))
            total_marks += m

    # Count question types
    type_counts = {}
    for q in test.get('questions', []):
        t = q.get('type', 'unknown')
        type_counts[t] = type_counts.get(t, 0) + 1

    return render_template('instructions.html',
                           test=test,
                           test_id=test_id,
                           is_full_mock=is_mock,
                           total_marks=total_marks,
                           type_counts=type_counts)


@app.route('/test/<test_id>/start', methods=['POST'])
def start_test(test_id):
    """Start a test — record start time in session."""
    test = load_test(test_id)
    if test is None:
        abort(404)

    # Store test session data
    session[f'test_{test_id}_start'] = time.time()
    session[f'test_{test_id}_duration'] = test.get('duration_minutes', 180) * 60

    return redirect(url_for('take_test', test_id=test_id))


@app.route('/test/<test_id>')
def take_test(test_id):
    """The actual exam interface."""
    test = load_test(test_id)
    if test is None:
        abort(404)

    # Check if test has been started
    start_time = session.get(f'test_{test_id}_start')
    if not start_time:
        return redirect(url_for('instructions', test_id=test_id))

    # Check if already submitted
    if session.get(f'test_{test_id}_submitted'):
        return redirect(url_for('result', test_id=test_id))

    duration = session.get(f'test_{test_id}_duration', 180 * 60)
    elapsed = time.time() - start_time
    remaining = max(0, duration - elapsed)

    # If time is up, auto-submit
    if remaining <= 0:
        return redirect(url_for('submit_test', test_id=test_id))

    # Prepare questions for client (no answers)
    client_questions = get_questions_for_client(test)

    return render_template('test.html',
                           test=test,
                           test_id=test_id,
                           questions_json=json.dumps(client_questions, ensure_ascii=False),
                           remaining_seconds=int(remaining),
                           start_time=start_time,
                           duration=duration,
                           is_full_mock=is_full_mock_test(test))


@app.route('/test/<test_id>/submit', methods=['POST', 'GET'])
def submit_test(test_id):
    """Submit test answers for scoring."""
    test = load_test(test_id)
    if test is None:
        abort(404)

    start_time = session.get(f'test_{test_id}_start')

    # Calculate time taken
    time_taken = None
    if start_time:
        time_taken = int(time.time() - start_time)

    # Get submitted answers
    if request.method == 'POST':
        try:
            submitted_answers = request.get_json() or {}
        except Exception:
            submitted_answers = {}
    else:
        # GET request (auto-submit on timer expiry)
        submitted_answers = load_local_data(test_id, 'answers', {})

    # Save answers
    save_local_data(test_id, 'answers', submitted_answers)
    session[f'test_{test_id}_submitted'] = True

    # Calculate result
    result = calculate_result(test, submitted_answers, time_taken)

    # Store result
    save_local_data(test_id, 'result', result)

    return jsonify({'status': 'ok', 'redirect': url_for('result', test_id=test_id)})


@app.route('/test/<test_id>/result')
def result(test_id):
    """Result / report card page."""
    result_data = load_local_data(test_id, 'result')
    if not result_data:
        return redirect(url_for('home'))

    return render_template('result.html',
                           result=result_data,
                           test_id=test_id)


@app.route('/test/<test_id>/review')
def review(test_id):
    """Question-by-question review with solutions."""
    result_data = load_local_data(test_id, 'result')
    if not result_data:
        return redirect(url_for('home'))

    return render_template('review.html',
                           result=result_data,
                           test_id=test_id)


@app.route('/test/<test_id>/save-answers', methods=['POST'])
def save_answers(test_id):
    """Periodically save answers from the client (for crash recovery)."""
    try:
        answers = request.get_json() or {}
        save_local_data(test_id, 'answers', answers)
        return jsonify({'status': 'ok'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/test/<test_id>/time-remaining')
def time_remaining(test_id):
    """Get server-side remaining time."""
    start_time = session.get(f'test_{test_id}_start')
    duration = session.get(f'test_{test_id}_duration', 180 * 60)

    if not start_time:
        return jsonify({'remaining': 0})

    elapsed = time.time() - start_time
    remaining = max(0, int(duration - elapsed))
    return jsonify({'remaining': remaining})


@app.route('/questions/<path:filepath>')
def serve_question_file(filepath):
    """Serve files from the questions/ directory."""
    return send_from_directory(QUESTIONS_DIR, filepath)


# ──────────────────────────────────────────────────────────────
# Start Server
# ──────────────────────────────────────────────────────────────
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

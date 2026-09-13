"""
Data Loader for GATE Practice Test Platform
=============================================
Reads test data from the new scraped format:

    questions/<test_name>/test.json     — test manifest
    questions/<test_name>/<section>/    — question HTML files + assets

This module is the ONLY place that reads from the questions/ directory.
The rest of the application uses the data structures returned by these
functions.

HTML files are NEVER modified — they are read-only source artifacts.
"""

import os
import re
import json
import logging
from functools import lru_cache
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────────
# Configuration: marks and duration defaults
# ──────────────────────────────────────────────────────────────
# These are configurable fallbacks. The old system used 1 mark for
# everything. If actual marks data becomes available in test.json
# or elsewhere, this can be overridden per-test.

DEFAULT_MARKS_CONFIG = {
    # Default marks per question type when not specified
    'mcq': 1,
    'msq': 1,
    'nat': 1,
    'unknown': 1,
}

# Negative marking: fraction of marks deducted for wrong MCQ
# Set to 0 to disable. GATE standard is 1/3 for MCQ only.
DEFAULT_NEGATIVE_FRACTION_MCQ = 1 / 3

# Duration in minutes, used when test.json doesn't specify
DEFAULT_DURATION_MINUTES = 180


# ──────────────────────────────────────────────────────────────
# Test Discovery
# ──────────────────────────────────────────────────────────────

@lru_cache(maxsize=2)
def discover_tests(questions_dir):
    """
    Scan questions/ for all test folders that contain a test.json.

    Returns a list of test metadata dicts (lightweight — no HTML parsing).
    Each dict contains everything needed for the home page listing.
    """
    tests = []

    if not os.path.isdir(questions_dir):
        logger.warning(f"Questions directory not found: {questions_dir}")
        return tests

    for folder_name in sorted(os.listdir(questions_dir)):
        folder_path = os.path.join(questions_dir, folder_name)

        if not os.path.isdir(folder_path):
            continue

        manifest_path = os.path.join(folder_path, 'test.json')
        if not os.path.isfile(manifest_path):
            continue

        try:
            meta = _load_test_metadata(manifest_path, folder_name)
            if meta:
                tests.append(meta)
        except Exception as e:
            logger.error(f"Error loading {folder_name}: {e}")

    def natural_sort_key(t):
        import re
        return (t['category_order'], [int(c) if c.isdigit() else c.lower() for c in re.split(r'(\d+)', t['title'])])
        
    # Sort by category order, then natural title
    tests.sort(key=natural_sort_key)
    return tests


def _load_test_metadata(manifest_path, folder_name):
    """
    Read test.json and produce a lightweight metadata dict
    for the home page listing. Does NOT parse question HTML.
    """
    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)

    test_name = manifest.get('test_name', folder_name)
    test_id = _make_test_id(folder_name)
    folder_path = os.path.dirname(manifest_path)

    # Count total questions and build section summary
    sections = manifest.get('sections', [])
    total_questions = sum(s.get('question_count', 0) for s in sections)

    # Auto-discover question count if metadata says 0
    if total_questions == 0:
        for root, dirs, files in os.walk(folder_path):
            total_questions += sum(1 for f in files if f.startswith('question_') and f.endswith('.html'))

    # Determine category from folder name
    category = manifest.get('category')
    category_order = manifest.get('category_order', 10)
    if not category:
        category, category_order = _categorize_test(folder_name)

    # Use actual title if it exists, and strip 'BIJZLI'
    actual_title = manifest.get('title', test_name)
    import re
    actual_title = re.sub(r'(?i)BIJZLI_?', '', actual_title).strip()
    
    # Check for PDF snapshot (recursive discovery)
    has_pdf = False
    base_dir = os.path.dirname(os.path.abspath(__file__))
    snapshot_dir = os.path.join(base_dir, 'questions_snapshot')
    
    # 1. Check questions_snapshot/ by folder_name or test_id
    if os.path.exists(os.path.join(snapshot_dir, f"{folder_name}.pdf")):
        has_pdf = True
    elif os.path.exists(os.path.join(snapshot_dir, f"{test_id}.pdf")):
        has_pdf = True
    # 2. Check inside the test's own folder for any .pdf (expanded tests)
    elif folder_path and os.path.isdir(folder_path):
        import glob
        if glob.glob(os.path.join(folder_path, '**', '*.pdf'), recursive=True):
            has_pdf = True

    # Detect if this is an original phoenix test
    is_original = ('questions' in folder_path.split(os.sep)[-2:]) if folder_path else False

    if is_original:
        # Phoenix tests branch named 'PHOENIX CSE' in capital letters
        branch = manifest.get('branch', 'PHOENIX CSE')
        if branch.lower() in ('phoenix cse', 'csit', 'cse'):
            branch = 'PHOENIX CSE'
        else:
            branch = branch.upper()
    else:
        raw_branch = manifest.get('branch', 'CSE')
        if raw_branch.upper() in ('DS/AI', 'DA'):
            branch = 'DA'
        elif raw_branch.upper() in ('CSE', 'CS'):
            branch = 'CSE'
        else:
            branch = raw_branch.upper()

    provider = manifest.get('provider', 'PHOENIX' if is_original else 'OTHER')
    year = manifest.get('year', '2027' if is_original else '2025')
    test_type = manifest.get('test_type', category if is_original else 'Full Test')

    return {
        'test_id': test_id,
        'folder': folder_name,
        'title': actual_title,
        'total_questions': total_questions,
        'duration_minutes': manifest.get('duration_minutes', DEFAULT_DURATION_MINUTES),
        'category': category,
        'category_order': category_order,
        'section_count': len(sections),
        'section_names': [s.get('name', '') for s in sections],
        
        # New hierarchy fields for Expanded Library
        'branch': branch,
        'provider': provider,
        'year': year,
        'test_type': test_type,
        'has_pdf': has_pdf
    }


# ──────────────────────────────────────────────────────────────
# Full Test Loading (with HTML parsing)
# ──────────────────────────────────────────────────────────────

@lru_cache(maxsize=128)
def load_test(questions_dir, test_id):
    """
    Load a full test by test_id: reads test.json and parses ALL
    question HTML files to build the complete test data structure.

    Returns a dict with:
        test_id, title, folder, duration_minutes, sections[], questions[]
        (questions is a flat list with section metadata on each question)
    """
    folder_name = _find_folder_for_test_id(questions_dir, test_id)
    if folder_name is None:
        return None

    folder_path = os.path.join(questions_dir, folder_name)
    manifest_path = os.path.join(folder_path, 'test.json')

    if not os.path.isfile(manifest_path):
        return None

    # Load rendering health metadata
    health_path = os.path.join(questions_dir, 'rendering_health.json')
    rendering_health = {}
    if os.path.exists(health_path):
        try:
            with open(health_path, 'r', encoding='utf-8') as f:
                rendering_health = json.load(f)
        except Exception:
            pass

    with open(manifest_path, 'r', encoding='utf-8') as f:
        manifest = json.load(f)

    test_name = manifest.get('test_name', folder_name)
    sections_data = manifest.get('sections', [])

    # Build the flat question list by iterating all sections
    all_questions = []
    sections_meta = []
    global_index = 0

    for sec_idx, section in enumerate(sections_data):
        sec_name = section.get('name', f'Section {sec_idx + 1}')
        sec_questions = section.get('questions', [])

        # Find the section folder on disk
        sec_folder = _find_section_folder(folder_path, sec_idx, sec_name)
        
        # Auto-discover questions for expanded tests if manifest lacks them
        if not sec_questions and sec_folder:
            sec_folder_path = os.path.join(folder_path, sec_folder)
            if os.path.isdir(sec_folder_path):
                import glob
                html_files = sorted([f for f in os.listdir(sec_folder_path) if f.startswith('question_') and f.endswith('.html')])
                for q_idx, f in enumerate(html_files):
                    sec_questions.append({
                        'number': q_idx + 1,
                        'html_file': f
                    })
                    
        sec_question_count = section.get('question_count', len(sec_questions))

        sections_meta.append({
            'index': sec_idx,
            'name': sec_name,
            'question_count': sec_question_count,
            'folder': sec_folder,
        })

        for q_idx, q_manifest in enumerate(sec_questions):
            html_file = q_manifest.get('html_file', f'question_{q_idx + 1:03d}.html')
            html_path = os.path.join(folder_path, sec_folder, html_file) if sec_folder else None

            # Parse the HTML file
            parsed = _parse_question_html(html_path, folder_name, sec_folder)

            # Build question entry
            question = {
                'global_index': global_index,
                'section_index': sec_idx,
                'section_name': sec_name,
                'local_number': q_manifest.get('number', q_idx + 1),
                'html_file': html_file,
                'section_folder': sec_folder,

                # Parsed from HTML
                'type': parsed['type'],
                'question_html': parsed['question_html'],
                'question_text': parsed['question_text'],
                'options': parsed['options'],
                'answer': parsed['answer'],
                'solution_html': parsed['solution_html'],

                # Marks — configurable, not hard-coded
                'marks': DEFAULT_MARKS_CONFIG.get(parsed['type'], 1),
                'negative_marks': _get_negative_marks(
                    parsed['type'],
                    DEFAULT_MARKS_CONFIG.get(parsed['type'], 1)
                ),
                'render_status': rendering_health.get(test_id, {}).get(str(global_index + 1), 'good')
            }

            all_questions.append(question)
            global_index += 1

    # Check for PDF snapshot (recursive discovery)
    has_pdf = False
    base_dir = os.path.dirname(os.path.abspath(__file__))
    snapshot_dir = os.path.join(base_dir, 'questions_snapshot')
    if os.path.exists(os.path.join(snapshot_dir, f"{folder_name}.pdf")):
        has_pdf = True
    elif os.path.exists(os.path.join(snapshot_dir, f"{test_id}.pdf")):
        has_pdf = True
    elif folder_path and os.path.isdir(folder_path):
        import glob
        if glob.glob(os.path.join(folder_path, '**', '*.pdf'), recursive=True):
            has_pdf = True

    return {
        'test_id': test_id,
        'folder': folder_name,
        'title': test_name,
        'duration_minutes': DEFAULT_DURATION_MINUTES,
        'total_questions': len(all_questions),
        'sections': sections_meta,
        'questions': all_questions,
        'has_pdf': has_pdf,
    }


# ──────────────────────────────────────────────────────────────
# Prepare questions for the CLIENT (active test mode)
# ──────────────────────────────────────────────────────────────

def get_questions_for_client(test):
    """
    Build the question list to send to the browser during an active test.

    SECURITY: This function strips ALL answer data, correct-answer
    indicators, solution content, and correct-bg classes.

    The client receives ONLY:
    - question text/HTML (sanitized)
    - options (without correct markers)
    - question type, marks, section info
    """
    client_questions = []

    for q in test['questions']:
        # Sanitize question HTML: remove any residual answer indicators
        clean_html = _sanitize_question_html(q['question_html'])

        # Build clean options (no correct/incorrect markers)
        clean_options = []
        for opt in q['options']:
            clean_options.append({
                'index': opt['index'],
                'label': opt['label'],
                'html': opt['html'],
                'text': opt['text'],
            })

        sec_total = 0
        for s in test['sections']:
            if s['index'] == q['section_index']:
                sec_total = s['question_count']
                break

        has_sections = len(test.get('sections', [])) > 1
        display_number = (q['global_index'] + 1) if has_sections else q['local_number']

        client_q = {
            'index': q['global_index'],
            'type': q['type'],
            'question_html': clean_html,
            'options': clean_options,
            'marks': q['marks'],
            'negative_marks': q['negative_marks'],
            'section': q['section_name'] if has_sections else None,
            'section_name': q['section_name'] if has_sections else None,
            'question_number': display_number,
            'section_total': sec_total if has_sections else test['total_questions'],
            'render_status': q.get('render_status', 'good')
        }
        client_questions.append(client_q)

    return client_questions


# ──────────────────────────────────────────────────────────────
# HTML Parsing (from question_XXX.html files)
# ──────────────────────────────────────────────────────────────

def _parse_question_html(html_path, test_folder, section_folder):
    """
    Parse a single question HTML file to extract:
    - question type (mcq/msq/nat)
    - question content HTML
    - options with labels
    - correct answer data
    - solution HTML

    The original HTML file is NEVER modified.
    """
    default = {
        'type': 'unknown',
        'question_html': '<p>Question could not be loaded.</p>',
        'question_text': '',
        'options': [],
        'answer': {},
        'solution_html': '',
    }

    if not html_path or not os.path.isfile(html_path):
        logger.warning(f"Question file not found: {html_path}")
        return default

    try:
        with open(html_path, 'r', encoding='utf-8', errors='ignore') as f:
            raw_html = f.read()
    except Exception as e:
        logger.error(f"Error reading {html_path}: {e}")
        return default

    soup = BeautifulSoup(raw_html, 'html.parser')

    # ── Question content ──
    qtext_el = soup.select_one('#playerQText')
    question_html = _clean_mathjax_svgs(qtext_el.decode_contents()) if qtext_el else ''
    question_text = qtext_el.get_text(' ', strip=True) if qtext_el else ''

    # Fix asset paths in question HTML:
    # src="assets/xxx.png" → /questions/<test>/<section>/assets/xxx.png
    question_html = _fix_asset_paths(question_html, test_folder, section_folder)

    # ── Options ──
    options_el = soup.select_one('#playerOptions')
    options = []
    correct_option_indexes = []

    if options_el:
        labels = options_el.select('label.player-opt')
        for idx, label in enumerate(labels):
            # Check if correct
            is_correct = 'correct-bg' in (label.get('class') or [])
            if is_correct:
                correct_option_indexes.append(idx)

            # Get option content (the <span> after the input)
            input_el = label.find('input')
            input_type = input_el.get('type', 'radio') if input_el else 'radio'

            # Extract option HTML: everything in the <span> after input
            span_el = label.find('span')
            opt_html = _clean_mathjax_svgs(span_el.decode_contents()) if span_el else ''
            opt_text = span_el.get_text(' ', strip=True) if span_el else ''

            # Fix asset paths in option HTML
            opt_html = _fix_asset_paths(opt_html, test_folder, section_folder)

            options.append({
                'index': idx,
                'label': chr(ord('A') + idx),
                'html': opt_html,
                'text': opt_text,
                'is_correct': is_correct,  # stripped before sending to client
            })
            
    # Fallback: Extract options from an <ol> or <ul> in the question text if #playerOptions is missing/empty
    if not options and qtext_el:
        list_el = qtext_el.find(['ol', 'ul'])
        if list_el:
            list_items = list_el.find_all('li', recursive=False)
            if list_items:
                for idx, li in enumerate(list_items):
                    opt_html = _clean_mathjax_svgs(li.decode_contents()) if li else ''
                    opt_text = li.get_text(' ', strip=True) if li else ''
                    opt_html = _fix_asset_paths(opt_html, test_folder, section_folder)
                    options.append({
                        'index': idx,
                        'label': chr(ord('A') + idx),
                        'html': opt_html,
                        'text': opt_text,
                        'is_correct': False, # We might not know yet, handle below
                    })
                # Remove the list from the question_html so it doesn't render twice
                list_el.decompose()
                question_html = _clean_mathjax_svgs(qtext_el.decode_contents())
                question_html = _fix_asset_paths(question_html, test_folder, section_folder)

    # ── NAT detection ──
    nat_range = None
    # Check the specific wrapper first
    if options_el:
        nat_wrap = options_el.select_one('.player-nat-wrap')
        if nat_wrap:
            nat_range = _extract_nat_range(nat_wrap)
    
    # If not found, check the entire soup for NAT clues in details
    if not nat_range:
        details_el = soup.select_one('.psb-details')
        if details_el:
            nat_range = _extract_nat_range(details_el)
            
    # As a last resort, check the options text if no options exist
    if not nat_range and not options and options_el:
        nat_range = _extract_nat_range(options_el)

    # Very strict fallback if it's completely UNKNOWN, requiring the word "Correct"
    if not nat_range and not options:
        text = soup.get_text(' ', strip=True)
        # Try range
        match = re.search(r'Correct\s*Answer\s*(?:Range)?\s*:\s*([-+]?\d*\.?\d+)\s*(?:to|-)\s*([-+]?\d*\.?\d+)', text, re.IGNORECASE)
        if match:
            nat_range = {'min': float(match.group(1)), 'max': float(match.group(2))}
        else:
            match_exact = re.search(r'Correct\s*Answer\s*:\s*([-+]?\d*\.?\d+)', text, re.IGNORECASE)
            if match_exact:
                val = float(match_exact.group(1))
                nat_range = {'min': val, 'max': val}

    # ── Determine question type ──
    correct_label_text = _extract_correct_label_text(soup)
    
    if nat_range is not None:
        qtype = 'nat'
    elif not options:
        # Check if we have a correct answer label that looks like a letter or letters
        if correct_label_text:
            if ',' in correct_label_text or len(correct_label_text.strip()) > 1:
                qtype = 'msq'
            else:
                qtype = 'mcq'
        else:
            qtype = 'nat' # Default to NAT if there are no options
    else:
        # Check input type: radio=MCQ, checkbox=MSQ
        first_input = options_el.find('input') if options_el else None
        if first_input and first_input.get('type') == 'checkbox':
            qtype = 'msq'
        elif len(correct_option_indexes) > 1:
            qtype = 'msq'
        elif correct_label_text and ',' in correct_label_text:
            qtype = 'msq'
        else:
            qtype = 'mcq'

    # ── Build answer data ──
    answer = {}
    if qtype == 'mcq':
        if correct_option_indexes:
            answer['correct_option'] = correct_option_indexes[0]
            answer['correct_label'] = chr(ord('A') + correct_option_indexes[0])
        else:
            # Try psb-correct-label as fallback
            if correct_label_text:
                answer['correct_label'] = correct_label_text
                # Convert letter to index
                match = re.match(r'^([A-Z])$', correct_label_text.strip(), re.IGNORECASE)
                if match:
                    answer['correct_option'] = ord(match.group(1).upper()) - ord('A')

    elif qtype == 'msq':
        if correct_option_indexes:
            answer['correct_options'] = correct_option_indexes
            answer['correct_labels'] = [chr(ord('A') + i) for i in correct_option_indexes]
        elif correct_label_text:
            labels = [l.strip().upper() for l in correct_label_text.split(',')]
            answer['correct_labels'] = labels
            answer['correct_options'] = [ord(l) - ord('A') for l in labels if len(l) == 1 and 'A' <= l <= 'Z']

    elif qtype == 'nat':
        if nat_range:
            answer['min'] = nat_range['min']
            answer['max'] = nat_range['max']
        # Also store the raw text
        correct_text = _extract_correct_label_text(soup)
        if correct_text:
            answer['raw_answer'] = correct_text

    # ── Solution HTML ──
    solution_html = ''
    psb_details = soup.select_one('.psb-details')
    if psb_details:
        inner_html = psb_details.decode_contents().strip()
        # Skip the useless placeholder text
        if 'Detailed solution not provided' not in inner_html and inner_html:
            # Style any solution images for proper display
            for img_tag in psb_details.select('img'):
                img_tag['style'] = "max-width: 100%; height: auto; object-fit: contain; border-radius: 8px; background: #fff;"
            solution_raw = psb_details.decode_contents().strip()
            solution_html = _fix_asset_paths(solution_raw, test_folder, section_folder)

    return {
        'type': qtype,
        'question_html': question_html,
        'question_text': question_text,
        'options': options,
        'answer': answer,
        'solution_html': solution_html,
    }


def _extract_nat_range(container):
    """
    Extract NAT answer range from text like:
        Correct Answer Range: 360 to 360
    Or exact match:
        Correct Answer: 15.5
    """
    text = container.get_text('\n', strip=True)
    
    # Try range first
    match = re.search(
        r'(?:Correct\s*)?Answer\s*(?:Range)?\s*:\s*'
        r'([-+]?\s*\d*\.?\d+)'
        r'\s*(?:to|-)\s*'
        r'([-+]?\s*\d*\.?\d+)',
        text,
        re.IGNORECASE
    )
    
    if match:
        min_val = float(match.group(1).replace(' ', ''))
        max_val = float(match.group(2).replace(' ', ''))
    else:
        # Try exact answer
        match_exact = re.search(
            r'(?:Correct\s*)?Answer\s*:\s*([-+]?\s*\d*\.?\d+)',
            text,
            re.IGNORECASE
        )
        if match_exact:
            val = float(match_exact.group(1).replace(' ', ''))
            min_val = val
            max_val = val
        else:
            # Maybe the text itself is just a number (e.g. '81.50') or a range ('1.5 to 2.5')
            match_bare_range = re.match(r'^([-+]?\s*\d*\.?\d+)\s*(?:to|-)\s*([-+]?\s*\d*\.?\d+)$', text.strip(), re.IGNORECASE)
            if match_bare_range:
                min_val = float(match_bare_range.group(1).replace(' ', ''))
                max_val = float(match_bare_range.group(2).replace(' ', ''))
            else:
                match_val_with_range = re.match(r'^([-+]?\s*\d*\.?\d+)\s*[\(\[]\s*([-+]?\s*\d*\.?\d+)\s*(?:to|-)\s*([-+]?\s*\d*\.?\d+)\s*[\)\]]$', text.strip(), re.IGNORECASE)
                if match_val_with_range:
                    min_val = float(match_val_with_range.group(2).replace(' ', ''))
                    max_val = float(match_val_with_range.group(3).replace(' ', ''))
                else:
                    match_bare_enclosed = re.match(r'^\s*[\(\[]\s*([-+]?\s*\d*\.?\d+)\s*[\)\]]\s*(?:\n|$)', text.strip())
                    if match_bare_enclosed:
                        val = float(match_bare_enclosed.group(1).replace(' ', ''))
                        min_val = val
                        max_val = val
                    else:
                        match_bare = re.match(r'^([-+]?\s*\d*\.?\d+)(?:\n|$)', text.strip())
                        if match_bare:
                            val = float(match_bare.group(1).replace(' ', ''))
                            min_val = val
                            max_val = val
                        else:
                            # Try "X is correct answer"
                            match_is_correct = re.search(r'([-+]?\s*\d*\.?\d+)\s+is\s+(?:the\s+)?correct\s+answer', text, re.IGNORECASE)
                            if match_is_correct:
                                val = float(match_is_correct.group(1).replace(' ', ''))
                                min_val = val
                                max_val = val
                            else:
                                # Try "Answer is X" or "Ans is X" or "Ans = X"
                                match_ans_is = re.search(r'(?:Ans(?:wer)?)\s*(?:is|=)\s*([-+]?\s*\d*\.?\d+)', text, re.IGNORECASE)
                                if match_ans_is:
                                    val = float(match_ans_is.group(1).replace(' ', ''))
                                    min_val = val
                                    max_val = val
                                else:
                                    return None

    # Clean up: 150.0 → 150
    if min_val == int(min_val):
        min_val = int(min_val)
    if max_val == int(max_val):
        max_val = int(max_val)

    return {'min': min_val, 'max': max_val}


def _clean_mathjax_svgs(html_str):
    """
    The scraped question HTML contains pre-rendered MathJax <mjx-container> SVGs.
    However, the global SVG font definitions (<defs> with id #MJX-TEX-...)
    are missing from the files. Thus, the SVGs render as invisible text.
    
    Fortunately, every <mjx-container> contains the original MathML inside
    an <mjx-assistive-mml> tag. We can strip the broken <svg> container and
    replace it with just the <math> tag. The client-side MathJax script will
    then freshly render these <math> tags, correctly matching the app's CSS theme!
    """
    if not html_str:
        return html_str
    
    # Extract <math> tags and remove the broken <mjx-container> SVGs
    return re.sub(
        r'<mjx-container[^>]*>.*?(<math.*?</math>).*?</mjx-container>',
        r'\1',
        html_str,
        flags=re.DOTALL
    )


def _extract_correct_label_text(soup):
    """
    Extract 'Correct Answer: D' or 'Correct Answer: 4 to 4'
    from the solution box.
    """
    el = soup.select_one('#psbCorrectLabel')
    if not el:
        return None
    text = el.get_text(' ', strip=True)
    match = re.search(r'Correct\s*Answer\s*:\s*(.*)', text, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return None


# ──────────────────────────────────────────────────────────────
# HTML Sanitization (for active test mode)
# ──────────────────────────────────────────────────────────────

def _sanitize_question_html(html):
    """
    Remove any residual answer/solution indicators from question HTML.
    This is a safety net — question_html from #playerQText should not
    contain answers, but we clean it just in case.
    """
    if not html:
        return html

    # Remove any solution-related elements that might have leaked
    soup = BeautifulSoup(html, 'html.parser')

    # Remove solution boxes, correct labels
    for sel in ['.player-solution-box', '.psb-content', '.psb-correct-label',
                '.solution-tag', '.correct-bg']:
        for el in soup.select(sel):
            el.decompose()

    # Clean the MathJax SVGs to expose MathML
    return _clean_mathjax_svgs(str(soup))


# ──────────────────────────────────────────────────────────────
# Asset Path Resolution
# ──────────────────────────────────────────────────────────────

def _fix_asset_paths(html, test_folder, section_folder):
    """
    Convert relative asset paths in HTML to absolute URL paths.

    src="assets/xxx.png"
    →
    src="/questions/<test_folder>/<section_folder>/assets/xxx.png"
    """
    if not html or not section_folder:
        return html

    # Pattern: src="assets/filename"
    # Replace with the full URL path
    base = f'/questions/{test_folder}/{section_folder}'

    # Fix src="assets/..." (images in question/option/solution HTML)
    html = re.sub(
        r'src\s*=\s*"assets/',
        f'src="{base}/assets/',
        html
    )
    html = re.sub(
        r"src\s*=\s*'assets/",
        f"src='{base}/assets/",
        html
    )

    return html


# ──────────────────────────────────────────────────────────────
# Helper Functions
# ──────────────────────────────────────────────────────────────

def _make_test_id(folder_name):
    """Convert folder name to a URL-safe test ID."""
    test_id = re.sub(r'[^a-zA-Z0-9]+', '_', folder_name).strip('_').lower()
    return test_id


def _categorize_test(folder_name):
    """Determine category and sort order from folder name."""
    name_lower = folder_name.lower()

    if 'full test' in name_lower or 'full_test' in name_lower:
        return 'Full Test', 0
    elif 'subjectwise' in name_lower:
        return 'Subjectwise', 1
    elif 'topicwise' in name_lower:
        return 'Topicwise', 2
    elif 'weekly quiz' in name_lower or 'weekly_quiz' in name_lower:
        return 'Weekly Quiz', 3
    elif 'demo' in name_lower:
        return 'Demo', 4
    else:
        return 'Practice Test', 5


_folder_id_cache = {}

def _find_folder_for_test_id(questions_dir, test_id):
    """
    Given a test_id (slugified), find the original folder name.
    Uses a cache so we don't re-scan the directory on every request.
    """
    global _folder_id_cache

    if not _folder_id_cache:
        # Build the cache
        if os.path.isdir(questions_dir):
            for name in os.listdir(questions_dir):
                path = os.path.join(questions_dir, name)
                if os.path.isdir(path):
                    fid = _make_test_id(name)
                    _folder_id_cache[fid] = name

    return _folder_id_cache.get(test_id)


def _find_section_folder(test_folder_path, sec_idx, sec_name):
    """
    Find the section subfolder on disk. The scraper names them like:
        01_Aptitude
        02_Technical
        01_CSE 2027-Subjectwise Test-1 (Discrete mathematics-1)

    Strategy: look for folders starting with the two-digit prefix.
    """
    prefix = f'{sec_idx + 1:02d}_'

    if not os.path.isdir(test_folder_path):
        return None

    for name in os.listdir(test_folder_path):
        if name.startswith(prefix) and os.path.isdir(os.path.join(test_folder_path, name)):
            return name

    # Fallback: try matching by section name
    for name in os.listdir(test_folder_path):
        if os.path.isdir(os.path.join(test_folder_path, name)):
            if sec_name.lower() in name.lower():
                return name

    return None


def _get_negative_marks(qtype, marks):
    """
    Calculate negative marks for a question.
    GATE standard: MCQ gets -1/3 of marks; MSQ/NAT get 0.
    """
    if qtype == 'mcq':
        return round(marks * DEFAULT_NEGATIVE_FRACTION_MCQ, 4)
    return 0


# ──────────────────────────────────────────────────────────────
# Cache Invalidation
# ──────────────────────────────────────────────────────────────

def clear_caches():
    """Clear all internal caches. Call if questions/ folder changes."""
    global _folder_id_cache
    _folder_id_cache = {}
    discover_tests.cache_clear()
    load_test.cache_clear()

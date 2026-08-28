"""
Validation Script for GATE Practice Test Platform Data
======================================================
Verifies all scraped test data for correctness, including:
- Manifest (test.json) integrity
- HTML parsing success
- Expected question counts
- Asset paths (images) resolving correctly
- Correct answers extractable

Run: python validate_tests.py
"""

import os
import glob
import json
import logging
import sys
from bs4 import BeautifulSoup
from data_loader import _parse_question_html

# Force UTF-8 stdout to avoid character mapping issues in Windows console
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf8')

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUESTIONS_DIR = os.path.join(BASE_DIR, 'questions')

def validate_all_tests():
    print(f"Starting validation in {QUESTIONS_DIR}")
    
    if not os.path.isdir(QUESTIONS_DIR):
        logger.error(f"Questions directory not found: {QUESTIONS_DIR}")
        return

    test_folders = [f for f in os.listdir(QUESTIONS_DIR) if os.path.isdir(os.path.join(QUESTIONS_DIR, f))]
    total_tests = len(test_folders)
    
    stats = {
        'total': total_tests,
        'passed': 0,
        'failed': 0,
        'missing_answers': 0,
        'missing_assets': 0,
        'duplicate_ids': 0,
        'unknown_types': 0
    }
    
    for idx, folder in enumerate(test_folders, 1):
        test_path = os.path.join(QUESTIONS_DIR, folder)
        manifest_path = os.path.join(test_path, 'test.json')
        
        if not os.path.isfile(manifest_path):
            logger.warning(f"[{idx}/{total_tests}] Skipping {folder}: No test.json")
            stats['failed'] += 1
            continue
            
        print(f"\n--- [{idx}/{total_tests}] Validating: {folder[:50]}... ---")
        
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                manifest = json.load(f)
        except Exception as e:
            logger.error(f"JSON Parse Error in {folder}: {e}")
            stats['failed'] += 1
            continue
            
        # Validation checks
        passed = validate_test_data(test_path, folder, manifest, stats)
        
        if passed:
            print(f"[PASS] {folder}")
            stats['passed'] += 1
        else:
            print(f"[FAIL] {folder}")
            stats['failed'] += 1
            
    print("\n" + "="*50)
    print("VALIDATION SUMMARY")
    print("="*50)
    print(f"Total Tests: {stats['total']}")
    print(f"Passed:      {stats['passed']}")
    print(f"Failed:      {stats['failed']}")
    print(f"\nIssues Found across all tests:")
    print(f"- Missing Answers: {stats['missing_answers']}")
    print(f"- Missing Assets:  {stats['missing_assets']}")
    print(f"- Duplicate IDs:   {stats['duplicate_ids']}")
    print(f"- Unknown Types:   {stats['unknown_types']}")
    print("="*50)


def validate_test_data(test_path, folder_name, manifest, stats):
    """Validate a single test and return True if passed."""
    success = True
    
    sections = manifest.get('sections', [])
    if not sections:
        logger.error("No sections found in test.json")
        return False
        
    for sec_idx, section in enumerate(sections):
        sec_name = section.get('name', '')
        questions = section.get('questions', [])
        expected_count = section.get('question_count', 0)
        
        if len(questions) != expected_count:
            logger.error(f"Question count mismatch in '{sec_name}': expected {expected_count}, got {len(questions)}")
            success = False
            
        # Find section folder
        prefix = f'{sec_idx + 1:02d}_'
        sec_folder = None
        for name in os.listdir(test_path):
            if name.startswith(prefix) and os.path.isdir(os.path.join(test_path, name)):
                sec_folder = name
                break
                
        if not sec_folder:
            logger.error(f"Section folder for prefix '{prefix}' not found!")
            success = False
            continue
            
        sec_path = os.path.join(test_path, sec_folder)
        
        seen_ids = set() # Check duplicates per section, not per test
        
        for q in questions:
            qnum = q.get('number')
            qid = q.get('id', qnum)
            
            # Check duplicates (per section)
            if qid in seen_ids:
                logger.error(f"Duplicate question ID found in section {sec_name}: {qid}")
                stats['duplicate_ids'] += 1
                success = False
            seen_ids.add(qid)
            
            html_file = q.get('html_file', f'question_{qnum:03d}.html')
            html_path = os.path.join(sec_path, html_file)
            
            if not os.path.isfile(html_path):
                logger.error(f"Missing HTML file: {html_file} in {sec_folder}")
                success = False
                continue
                
            # Parse HTML
            try:
                parsed = _parse_question_html(html_path, folder_name, sec_folder)
            except Exception as e:
                logger.error(f"Error parsing {html_file}: {e}")
                success = False
                continue
                
            # Check type
            if parsed['type'] == 'unknown':
                logger.warning(f"Q{qnum}: Unknown question type")
                stats['unknown_types'] += 1
                success = False
                
            # Check answer extraction
            ans = parsed['answer']
            if not ans:
                logger.warning(f"Q{qnum}: Could not extract answer data")
                stats['missing_answers'] += 1
                success = False
            elif parsed['type'] == 'mcq' and ans.get('correct_option') is None and ans.get('correct_label') is None:
                logger.warning(f"Q{qnum}: MCQ missing correct option")
                stats['missing_answers'] += 1
                success = False
            elif parsed['type'] == 'msq' and not ans.get('correct_options'):
                logger.warning(f"Q{qnum}: MSQ missing correct options")
                stats['missing_answers'] += 1
                success = False
            elif parsed['type'] == 'nat' and (ans.get('min') is None or ans.get('max') is None) and 'raw_answer' not in ans:
                logger.warning(f"Q{qnum}: NAT missing valid range")
                stats['missing_answers'] += 1
                success = False
                
            # Check asset paths in all HTML chunks
            html_blocks = [parsed['question_html'], parsed['solution_html']]
            for opt in parsed['options']:
                html_blocks.append(opt['html'])
                
            for block in html_blocks:
                if block:
                    missing = check_assets(block, test_path)
                    if missing:
                        stats['missing_assets'] += len(missing)
                        success = False
                        for m in missing:
                            logger.error(f"Q{qnum}: Missing asset file: {m}")
                            
    return success


def check_assets(html_content, test_path):
    """Check if all /questions/test/section/assets/image.png exist on disk."""
    missing = []
    soup = BeautifulSoup(html_content, 'html.parser')
    for img in soup.find_all('img'):
        src = img.get('src', '')
        if src.startswith('/questions/'):
            # Convert URL path to local disk path
            # /questions/Test-Folder/01_Section/assets/img.png -> questions/Test-Folder/01_Section/assets/img.png
            parts = src.split('/')
            if len(parts) >= 4:
                # Reconstruct local path
                # Parts: ['', 'questions', 'Test-Folder', '01_Section', 'assets', 'img.png']
                local_rel_path = os.path.join(*parts[2:]) # Skip empty and 'questions'
                local_abs_path = os.path.join(QUESTIONS_DIR, local_rel_path)
                
                if not os.path.isfile(local_abs_path):
                    missing.append(local_rel_path)
                    
    return missing

if __name__ == '__main__':
    validate_all_tests()

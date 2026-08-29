from app import app, QUESTIONS_DIR
from data_loader import load_test
test = load_test(QUESTIONS_DIR, 'test1')
if test:
    print(f"Test found with {len(test.get('questions', []))} questions")
    has_sections = len(test.get('sections', [])) > 1
    q = test['questions'][12]
    display_number = (q['global_index'] + 1) if has_sections else q['local_number']
    print(f"Global index: {q['global_index']}, Local number: {q['local_number']}, Display number: {display_number}")

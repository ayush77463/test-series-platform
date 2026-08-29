import json
from app import QUESTIONS_DIR
from data_loader import load_test
test = load_test(QUESTIONS_DIR, 'test_data')
if test:
    print(f"Has sections: {len(test.get('sections', []))}")
else:
    print("test_data not found")

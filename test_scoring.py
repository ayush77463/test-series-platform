import sys
import os

# Add current directory to path
sys.path.insert(0, os.path.abspath('.'))

from app import calculate_result

def run_tests():
    print("Running Scoring Tests...")
    
    # Mock Full Test data
    full_test = {
        'test_id': 'cse_2027_full_test_1',
        'title': 'Mock Test',
        'total_questions': 65,
        'questions': []
    }
    
    # 1. GA Q1 (1-mark MCQ)
    full_test['questions'].append({
        'type': 'mcq',
        'answer': {'correct_option': 1, 'correct_label': 'B'}
    }) # index 0, Q1
    
    # 2. GA Q6 (2-mark MCQ)
    full_test['questions'].append({
        'type': 'mcq',
        'answer': {'correct_option': 0, 'correct_label': 'A'}
    }) # index 1, Q2 (but we need it at index 5 to be Q6)
    
    # Fill up to index 5
    for _ in range(4):
        full_test['questions'].insert(1, {'type': 'mcq', 'answer': {'correct_option': 0}})
        
    # Now index 0 is Q1, index 5 is Q6
    
    # Fill up to index 10 (CS Q1)
    for _ in range(4):
        full_test['questions'].append({'type': 'mcq', 'answer': {'correct_option': 0}})
        
    # CS Q1 (1-mark MSQ)
    full_test['questions'].append({
        'type': 'msq',
        'answer': {'correct_options': [0, 2], 'correct_labels': ['A', 'C']}
    }) # index 10, CS Q1
    
    # CS Q2 (1-mark NAT, exact)
    full_test['questions'].append({
        'type': 'nat',
        'answer': {'min': 42.0, 'max': 42.0}
    }) # index 11, CS Q2
    
    # CS Q3 (1-mark NAT, range)
    full_test['questions'].append({
        'type': 'nat',
        'answer': {'min': 17.5, 'max': 18.5}
    }) # index 12, CS Q3

    # Fill up to index 35 (CS Q26, 2-mark)
    for _ in range(22):
        full_test['questions'].append({'type': 'mcq', 'answer': {'correct_option': 0}})
        
    # CS Q26 (2-mark NAT)
    full_test['questions'].append({
        'type': 'nat',
        'answer': {'min': 100, 'max': 100}
    }) # index 35, CS Q26
    
    # Run test cases
    
    print("\n--- Test Case 1: 1-mark MCQ correct ---")
    res = calculate_result(full_test, {'0': 1}, None)
    q_res = res['questions'][0]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +1)")
    assert q_res['awarded_marks'] == 1, "Failed TC1"

    print("\n--- Test Case 2: 1-mark MCQ wrong ---")
    res = calculate_result(full_test, {'0': 0}, None)
    q_res = res['questions'][0]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: -0.3333)")
    assert abs(q_res['awarded_marks'] - (-1/3)) < 0.01, "Failed TC2"

    print("\n--- Test Case 3: 2-mark MCQ correct ---")
    res = calculate_result(full_test, {'5': 0}, None)
    q_res = res['questions'][5]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +2)")
    assert q_res['awarded_marks'] == 2, "Failed TC3"

    print("\n--- Test Case 4: 2-mark MCQ wrong ---")
    res = calculate_result(full_test, {'5': 1}, None)
    q_res = res['questions'][5]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: -0.6667)")
    assert abs(q_res['awarded_marks'] - (-2/3)) < 0.01, "Failed TC4"

    print("\n--- Test Case 5: 1-mark MSQ exact combination ---")
    res = calculate_result(full_test, {'10': [0, 2]}, None)
    q_res = res['questions'][10]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +1)")
    assert q_res['awarded_marks'] == 1, "Failed TC5"

    print("\n--- Test Case 6: 1-mark MSQ partial combination ---")
    res = calculate_result(full_test, {'10': [0]}, None)
    q_res = res['questions'][10]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: 0)")
    assert q_res['awarded_marks'] == 0, "Failed TC6"

    print("\n--- Test Case 7: 1-mark NAT correct ---")
    res = calculate_result(full_test, {'11': "42"}, None)
    q_res = res['questions'][11]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +1)")
    assert q_res['awarded_marks'] == 1, "Failed TC7"

    print("\n--- Test Case 8: NAT range boundary (min) ---")
    res = calculate_result(full_test, {'12': "17.5"}, None)
    q_res = res['questions'][12]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +1)")
    assert q_res['awarded_marks'] == 1, "Failed TC8"

    print("\n--- Test Case 9: NAT range boundary (max) ---")
    res = calculate_result(full_test, {'12': "18.5"}, None)
    q_res = res['questions'][12]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +1)")
    assert q_res['awarded_marks'] == 1, "Failed TC9"

    print("\n--- Test Case 10: NAT outside range ---")
    res = calculate_result(full_test, {'12': "18.6"}, None)
    q_res = res['questions'][12]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: 0)")
    assert q_res['awarded_marks'] == 0, "Failed TC10"
    
    print("\n--- Test Case 11: 2-mark NAT correct ---")
    res = calculate_result(full_test, {'35': "100"}, None)
    q_res = res['questions'][35]
    print(f"Status: {q_res['status']} | Awarded: {q_res['awarded_marks']} (Expected: +2)")
    assert q_res['awarded_marks'] == 2, "Failed TC11"

    print("\nAll scoring tests passed successfully!")

if __name__ == '__main__':
    run_tests()

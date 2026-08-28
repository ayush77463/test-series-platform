import json
import data_loader

test_id = 'cse_2027_full_test_10_mock_test_10'
test = data_loader.load_test(r'c:\Codes\Data Science\scrap\questions', test_id)
q9 = next(q for q in test['questions'] if q['local_number'] == 9 and q['section_index'] == 1)

print("--- QUESTION HTML IN PYTHON ---")
print(q9['question_html'][:500])

client_questions = data_loader.get_questions_for_client(test)
cq9 = next(q for q in client_questions if q['index'] == q9['global_index'])

print("\n--- SANITIZED CLIENT HTML ---")
print(cq9['question_html'][:500])

print("\n--- VIEWBOX CHECK ---")
print("'viewBox=' in RAW:", 'viewBox=' in q9['question_html'])
print("'viewbox=' in RAW:", 'viewbox=' in q9['question_html'])
print("'viewBox=' in SANITIZED:", 'viewBox=' in cq9['question_html'])
print("'viewbox=' in SANITIZED:", 'viewbox=' in cq9['question_html'])

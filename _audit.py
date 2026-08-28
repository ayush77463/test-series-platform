import os, re, json
from bs4 import BeautifulSoup

folder = 'questions/CSE 2027-Full Test-1 (Mock test-1)'

# Check question_001.html full content to understand structure
path = os.path.join(folder, 'question_001.html')
with open(path, 'r', encoding='utf-8', errors='ignore') as f:
    html = f.read()

soup = BeautifulSoup(html, 'lxml')

# Look for ALL unique IDs in the HTML
print("=== ALL ELEMENT IDs IN Q1 HTML ===")
for el in soup.find_all(attrs={'id': True}):
    print(f"  #{el['id']}: <{el.name}> text={el.get_text(' ', strip=True)[:80]}")

# Check what's in the question number area - look for section/marks
print("\n=== playerQNum area ===")
qnum_el = soup.select_one('#playerQNum')
if qnum_el:
    print(f"  Full HTML: {qnum_el.decode_contents()[:500]}")
    print(f"  Text: {qnum_el.get_text(' ', strip=True)}")

# Check if marks info is in any sibling/parent
print("\n=== MARKS/TYPE indicators ===")
for cls in ['marks', 'mark', 'qtype', 'question-type', 'q-type', 'marks-info']:
    el = soup.select_one(f'.{cls}, #{cls}')
    if el:
        print(f"  .{cls}: {el.get_text(' ', strip=True)[:100]}")

# Check full text near question number for marks clues
print("\n=== HEADER AREA TEXT ===")
header = soup.select_one('.player-question, .question-header, .header-area')
if header:
    print(f"  {header.get_text(' ', strip=True)[:200]}")

# Look for 'Marks' in any attribute or text
print("\n=== SEARCHING FOR MARKS KEYWORD ===")
for el in soup.find_all(True):
    for attr_val in el.attrs.values():
        if isinstance(attr_val, str) and 'mark' in attr_val.lower():
            print(f"  ATTR: <{el.name}> {el.attrs}")
        elif isinstance(attr_val, list):
            for v in attr_val:
                if isinstance(v, str) and 'mark' in v.lower():
                    print(f"  ATTR: <{el.name}> {el.attrs}")

# Check question_011.html (first CS question) vs question_001.html
print("\n=== Q1 vs Q11 (section boundary) ===")
for fname in ['question_001.html', 'question_010.html', 'question_011.html']:
    path = os.path.join(folder, fname)
    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
        h = f.read()
    s = BeautifulSoup(h, 'lxml')
    qnum = s.select_one('#playerQNum')
    qtext = s.select_one('#playerQText')
    print(f"\n  {fname}:")
    print(f"    Q NUM: {qnum.get_text(' ', strip=True) if qnum else 'N/A'}")
    if qtext:
        print(f"    Q TEXT start: {qtext.get_text(' ', strip=True)[:80]}")

# Count question number distribution to confirm section pattern
print("\n=== QUESTION NUMBER DISTRIBUTION ===")
with open('data/cse_2027_full_test_1_mock_test_1.json', 'r', encoding='utf-8') as f:
    test = json.load(f)

qnums = [q['id'] for q in test['questions']]
print(f"  All IDs: {qnums}")
print(f"  Length: {len(qnums)}")

# For non-full tests, check if there are sections
print("\n=== WEEKLY QUIZ Q NUMBERS ===")
with open('data/cse_2027_weekly_quiz_test_1_digital_logic_1_boolean_algebra.json', 'r', encoding='utf-8') as f:
    wq = json.load(f)
wq_nums = [q['id'] for q in wq['questions']]
print(f"  IDs: {wq_nums}")
print(f"  Length: {len(wq_nums)}")

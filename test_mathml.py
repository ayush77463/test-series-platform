import re
import data_loader

test_id = 'cse_2027_full_test_10_mock_test_10'
test = data_loader.load_test(r'c:\Codes\Data Science\scrap\questions', test_id)
q9 = next(q for q in test['questions'] if q['local_number'] == 9 and q['section_index'] == 1)

html = q9['question_html']

def _clean_mathjax_svgs(html_str):
    if not html_str:
        return html_str
    # Extract <math> tags and remove the broken <mjx-container> SVGs
    return re.sub(r'<mjx-container[^>]*>.*?(<math.*?</math>).*?</mjx-container>', r'\1', html_str, flags=re.DOTALL)

html_clean = _clean_mathjax_svgs(html)
print(html_clean[:800])

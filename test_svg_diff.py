from bs4 import BeautifulSoup
import re

with open(r'c:\Codes\Data Science\scrap\questions\CSE 2027-Full Test-10 (Mock test-10)\02_Technical\question_009.html', 'r', encoding='utf-8') as f:
    raw_html = f.read()

match = re.search(r'(<mjx-container.*?</mjx-container>)', raw_html, re.DOTALL)
original_svg = match.group(1)

soup = BeautifulSoup(original_svg, 'html.parser')
bs4_svg = str(soup)

print("--- ORIGINAL SVG ---")
print(original_svg)

print("\n--- BS4 SVG ---")
print(bs4_svg)

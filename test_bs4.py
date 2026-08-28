from bs4 import BeautifulSoup
import os

with open(r'c:\Codes\Data Science\scrap\questions\CSE 2027-Full Test-10 (Mock test-10)\02_Technical\question_009.html', 'r', encoding='utf-8') as f:
    raw_html = f.read()

soup = BeautifulSoup(raw_html, 'html.parser')
qtext_el = soup.select_one('#playerQText')
html_before_sanitize = qtext_el.decode_contents() if qtext_el else ''

print("--- BEFORE SANITIZE (First 300 chars) ---")
print(html_before_sanitize[:300])

soup_san = BeautifulSoup(html_before_sanitize, 'html.parser')
html_after_sanitize = str(soup_san)

print("\n--- AFTER SANITIZE (First 300 chars) ---")
print(html_after_sanitize[:300])

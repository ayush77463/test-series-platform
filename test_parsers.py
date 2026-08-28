from bs4 import BeautifulSoup
import re

html = '<svg viewBox="0 0 100 100" stroke-width="2" xlink:href="abc"><use xlink:href="#abc"></use></svg>'

print("html.parser:")
print(str(BeautifulSoup(html, 'html.parser')))

print("\nlxml:")
try:
    print(str(BeautifulSoup(html, 'lxml')))
except Exception as e:
    print(e)

print("\nxml:")
try:
    print(str(BeautifulSoup(html, 'xml')))
except Exception as e:
    print(e)

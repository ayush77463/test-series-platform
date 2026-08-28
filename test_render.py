import asyncio
from pyppeteer import launch
import os
import json

async def main():
    print("Launching browser...")
    browser = await launch(headless=True, args=['--no-sandbox', '--disable-setuid-sandbox', '--window-size=1280,800'])
    page = await browser.newPage()
    await page.setViewport({'width': 1280, 'height': 800})
    
    # Go to home
    print("Navigating to home...")
    await page.goto('http://127.0.0.1:5000/')
    
    # Go to instructions for test 1
    test_url = 'http://127.0.0.1:5000/test/cse_2027_full_test_1_mock_test_1/instructions'
    print(f"Navigating to {test_url}...")
    await page.goto(test_url)
    
    # Click start test
    print("Starting test...")
    await page.click('button[type="submit"]')
    await page.waitForSelector('#questionContent')
    
    # Wait for MathJax to render
    await page.waitFor(2000)
    
    # Screenshot question 1
    os.makedirs('brain', exist_ok=True)
    await page.screenshot({'path': 'brain/q1_fixed.png', 'fullPage': True})
    print("Saved q1_fixed.png")
    
    # Navigate to question 9 (which is Q9 in Technical, index 63 overall)
    # Wait, the index of Question 9 in section 1 is unknown without checking. Let's just click some options.
    
    await browser.close()

if __name__ == '__main__':
    asyncio.run(main())

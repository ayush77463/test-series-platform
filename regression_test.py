import urllib.request
import urllib.error
import http.cookiejar

# Assuming the server is running on http://127.0.0.1:5000
test_id = 'cse_2027_full_test_1_mock_test_1'

print(f"Starting test {test_id}...")
start_url = f'http://127.0.0.1:5000/test/{test_id}/start'

# Create a CookieJar to handle the session cookie
cookie_jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
urllib.request.install_opener(opener)

req = urllib.request.Request(start_url, method='POST')

try:
    with urllib.request.urlopen(req) as response:
        html_content = response.read().decode('utf-8')
        
        print("Successfully started test and rendered the test page!")
        if "Object of type Undefined is not JSON serializable" in html_content:
            print("ERROR: Jinja serialization error still present!")
        else:
            print("SUCCESS: No Jinja errors found.")
            
        if "EXAM_DATA" in html_content:
            print("SUCCESS: EXAM_DATA found in page.")
        else:
            print("ERROR: EXAM_DATA not found.")
            
except urllib.error.URLError as e:
    print(f"Failed to start test. Error: {e}")
    if hasattr(e, 'read'):
        print(e.read().decode('utf-8', errors='ignore'))

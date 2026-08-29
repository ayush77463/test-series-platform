from app import app
import json
import auth

app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
client = app.test_client()

def mock_get_user():
    users = auth.load_users()
    user = users.get('ayush95')
    if user:
        user['id'] = 'ayush95'
    return user

auth.get_current_user = mock_get_user

with client.session_transaction() as sess:
    sess['user_id'] = 'ayush95'
    sess['session_id'] = 'dummy_session'

response = client.get('/test/test2/review')
html = response.get_data(as_text=True)
import re
links = re.findall(r'href="/snapshot/[^"]+"', html)
for i in range(min(5, len(links))):
    print(links[i])

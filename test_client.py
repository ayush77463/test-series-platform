from app import app
import json
import auth

app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
client = app.test_client()

# Mock get_current_user correctly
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

response = client.post('/master-controls/user/shri/set_all_access', data={'grant': 'true'})
print("Status code:", response.status_code)
if response.status_code == 500:
    print(response.get_data(as_text=True)[:1000])

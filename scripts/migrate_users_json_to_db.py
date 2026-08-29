import sys
import os
import json

# Ensure the parent directory is in sys.path so we can import db and app
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db

def migrate():
    users_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'users.json')
    if not os.path.exists(users_path):
        print("No users.json found.")
        return
        
    with open(users_path, 'r', encoding='utf-8') as f:
        try:
            data = json.load(f)
            users = data.get('users', {})
        except json.JSONDecodeError:
            print("Invalid JSON in users.json")
            return
            
    # Initialize DB (creates users table if it doesn't exist)
    db.init_db()
            
    conn = db.get_db()
    migrated_count = 0
    
    for username, udata in users.items():
        if not username or not udata.get('password_hash'):
            print(f"Skipping invalid user {username}")
            continue
            
        # check if exists
        exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (username,)).fetchone()
        if exists:
            print(f"User {username} already exists in DB. Skipping.")
            continue
            
        allowed_tests = json.dumps(udata.get('allowed_tests', []))
        
        # We explicitly wrap this in a try block per user just in case
        try:
            conn.execute('''
                INSERT INTO users (username, name, email, password_hash, is_active, is_admin, allowed_tests, allowed_all_tests)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                username,
                udata.get('name', ''),
                udata.get('email', ''),
                udata.get('password_hash', ''),
                1 if udata.get('is_active', True) else 0,
                1 if udata.get('is_admin', False) else 0,
                allowed_tests,
                1 if udata.get('allowed_all_tests', False) else 0
            ))
            migrated_count += 1
            print(f"Migrated user: {username}")
        except Exception as e:
            print(f"Failed to migrate user {username}: {e}")
        
    conn.commit()
    conn.close()
    print(f"Migration complete. {migrated_count} user(s) migrated.")

if __name__ == '__main__':
    migrate()

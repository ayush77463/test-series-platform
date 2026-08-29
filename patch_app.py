import re

with open('app.py', 'r', encoding='utf-8') as f:
    content = f.read()

# 1. Grant
old_grant = '''    users = auth.load_users()
    if user_id in users:
        if 'allowed_tests' not in users[user_id]:
            users[user_id]['allowed_tests'] = []
        if test_id not in users[user_id]['allowed_tests']:
            users[user_id]['allowed_tests'].append(test_id)
        auth.save_users(users)'''
new_grant = '''    conn = db.get_db()
    row = conn.execute('SELECT allowed_tests FROM users WHERE username = ?', (user_id,)).fetchone()
    if row:
        import json
        allowed = json.loads(row['allowed_tests']) if row['allowed_tests'] else []
        if test_id not in allowed:
            allowed.append(test_id)
            conn.execute('UPDATE users SET allowed_tests = ? WHERE username = ?', (json.dumps(allowed), user_id))
            conn.commit()
    conn.close()'''
content = content.replace(old_grant, new_grant)

# 2. Revoke
old_revoke = '''    users = auth.load_users()
    if user_id in users:
        if 'allowed_tests' in users[user_id] and test_id in users[user_id]['allowed_tests']:
            users[user_id]['allowed_tests'].remove(test_id)
        auth.save_users(users)'''
new_revoke = '''    conn = db.get_db()
    row = conn.execute('SELECT allowed_tests FROM users WHERE username = ?', (user_id,)).fetchone()
    if row:
        import json
        allowed = json.loads(row['allowed_tests']) if row['allowed_tests'] else []
        if test_id in allowed:
            allowed.remove(test_id)
            conn.execute('UPDATE users SET allowed_tests = ? WHERE username = ?', (json.dumps(allowed), user_id))
            conn.commit()
    conn.close()'''
content = content.replace(old_revoke, new_revoke)

# 3. Create
old_create = '''        users = auth.load_users()
        if username not in users:
            from werkzeug.security import generate_password_hash
            users[username] = {
                "name": name,
                "email": f"{username}@example.com",
                "password_hash": generate_password_hash(password),
                "is_active": True,
                "is_admin": False,
                "allowed_tests": []
            }
            auth.save_users(users)'''
new_create = '''        conn = db.get_db()
        exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (username,)).fetchone()
        if not exists:
            from werkzeug.security import generate_password_hash
            conn.execute('INSERT INTO users (username, name, email, password_hash, is_active, is_admin, allowed_tests, allowed_all_tests) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                         (username, name, f"{username}@example.com", generate_password_hash(password), 1, 0, '[]', 0))
            conn.commit()
        conn.close()'''
content = content.replace(old_create, new_create)

# 4. Toggle
old_toggle = '''    users = auth.load_users()
    if user_id in users and user_id != 'admin':
        users[user_id]['is_active'] = not users[user_id].get('is_active', True)
        auth.save_users(users)
        
        # Terminate their sessions if deactivated
        if not users[user_id]['is_active']:
            conn = db.get_db()
            conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
            conn.commit()
            conn.close()'''
new_toggle = '''    conn = db.get_db()
    row = conn.execute('SELECT is_active FROM users WHERE username = ?', (user_id,)).fetchone()
    if row and user_id != 'admin':
        new_active = 0 if row['is_active'] else 1
        conn.execute('UPDATE users SET is_active = ? WHERE username = ?', (new_active, user_id))
        conn.commit()
        
        if not new_active:
            conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
            conn.commit()
    conn.close()'''
content = content.replace(old_toggle, new_toggle)

# 5. Delete
old_delete = '''    users = auth.load_users()
    if user_id not in users:
        abort(404, description="User not found")
        
    # Prevent deleting the last admin
    admin_count = sum(1 for u in users.values() if u.get('is_admin', False))
    if users[user_id].get('is_admin', False) and admin_count <= 1:
        return jsonify({"status": "error", "message": "Cannot delete the last admin"}), 400
        
    del users[user_id]
    auth.save_users(users)
    
    conn = db.get_db()'''
new_delete = '''    conn = db.get_db()
    row = conn.execute('SELECT is_admin FROM users WHERE username = ?', (user_id,)).fetchone()
    if not row:
        abort(404, description="User not found")
        
    admin_count = conn.execute('SELECT COUNT(*) as c FROM users WHERE is_admin = 1').fetchone()['c']
    if row['is_admin'] and admin_count <= 1:
        return jsonify({"status": "error", "message": "Cannot delete the last admin"}), 400
        
    conn.execute('DELETE FROM users WHERE username = ?', (user_id,))'''
content = content.replace(old_delete, new_delete)

# 6. Edit
old_edit = '''    users = auth.load_users()
    if user_id not in users:
        abort(404)
        
    user = users[user_id]
    
    admin_id = auth.get_current_user()['id']
    conn = db.get_db()
    
    if 'name' in data:
        user['name'] = data['name']
    
    if 'password' in data and data['password']:
        user['password_hash'] = auth.hash_password(data['password'])
        # Kill active sessions for this user since password changed
        conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
        conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                     (admin_id, 'PASSWORD_CHANGED', user_id, f'Password changed by admin', int(time.time())))
                     
    auth.save_users(users)'''
new_edit = '''    admin_id = auth.get_current_user()['id']
    conn = db.get_db()
    
    exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (user_id,)).fetchone()
    if not exists:
        abort(404)
        
    if 'name' in data:
        conn.execute('UPDATE users SET name = ? WHERE username = ?', (data['name'], user_id))
        
    if 'password' in data and data['password']:
        new_hash = auth.hash_password(data['password'])
        conn.execute('UPDATE users SET password_hash = ? WHERE username = ?', (new_hash, user_id))
        # Kill active sessions for this user since password changed
        conn.execute('DELETE FROM active_sessions WHERE user_id = ?', (user_id,))
        conn.execute('INSERT INTO audit_log (admin_id, action, target_user, details, timestamp) VALUES (?, ?, ?, ?, ?)',
                     (admin_id, 'PASSWORD_CHANGED', user_id, f'Password changed by admin', int(time.time())))'''
content = content.replace(old_edit, new_edit)

# 7. Set All Access
old_all_access = '''    users = auth.load_users()
    if user_id not in users:
        abort(404, description="User not found")
        
    users[user_id]['allowed_all_tests'] = grant
    auth.save_users(users)'''
new_all_access = '''    conn = db.get_db()
    exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (user_id,)).fetchone()
    if not exists:
        conn.close()
        abort(404, description="User not found")
        
    conn.execute('UPDATE users SET allowed_all_tests = ? WHERE username = ?', (1 if grant else 0, user_id))
    conn.commit()'''
# Notice conn is closed in the next lines of set_all_access so we don't close it here if we don't need to. Actually, it opens a NEW conn below. Let's just close it.
new_all_access = '''    conn = db.get_db()
    exists = conn.execute('SELECT 1 FROM users WHERE username = ?', (user_id,)).fetchone()
    if not exists:
        conn.close()
        abort(404, description="User not found")
        
    conn.execute('UPDATE users SET allowed_all_tests = ? WHERE username = ?', (1 if grant else 0, user_id))
    conn.commit()
    conn.close()'''
content = content.replace(old_all_access, new_all_access)

with open('app.py', 'w', encoding='utf-8') as f:
    f.write(content)
print("Done patching.")

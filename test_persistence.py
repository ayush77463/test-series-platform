import db
import app

# 1. Create a test user via the application function
with app.app.test_request_context():
    conn = db.get_db()
    conn.execute("INSERT INTO users (username, name, email, password_hash, is_active, is_admin) VALUES ('test_persist_123', 'Test User', 'test@example.com', 'dummy_hash', 1, 0)")
    conn.commit()
    
    # 2. Verify exists
    row = conn.execute("SELECT * FROM users WHERE username = 'test_persist_123'").fetchone()
    print("User exists:", row is not None)
    
    # 5. Delete test user
    conn.execute("DELETE FROM users WHERE username = 'test_persist_123'")
    conn.commit()
    
    # 7. Verify remains deleted
    row = conn.execute("SELECT * FROM users WHERE username = 'test_persist_123'").fetchone()
    print("User deleted:", row is None)
    
    conn.close()

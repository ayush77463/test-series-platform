import sys
import os

# Ensure the parent directory is in sys.path so we can import db and app
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db
import json
import datetime
import zipfile

BACKUP_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'backups')

def dump_table(conn, table_name):
    rows = conn.execute(f"SELECT * FROM {table_name}").fetchall()
    # Convert Row objects to dicts
    return [dict(row) for row in rows]

def create_backup():
    if not os.path.exists(BACKUP_DIR):
        os.makedirs(BACKUP_DIR)
        
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_file = os.path.join(BACKUP_DIR, f'backup_{timestamp}.zip')
    
    conn = db.get_db()
    
    # 1. Export tables
    tables = ['active_sessions', 'attempts', 'audit_log', 'users']
    db_data = {}
    for t in tables:
        db_data[t] = dump_table(conn, t)
        
    conn.close()
    
    # 2. Export users.json
    users_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'users.json')
    users_data = {}
    if os.path.exists(users_path):
        with open(users_path, 'r', encoding='utf-8') as f:
            users_data = json.load(f)
            
    # 3. Create metadata
    metadata = {
        'timestamp': timestamp,
        'version': '1.0',
        'tables_count': {t: len(db_data[t]) for t in tables},
        'users_count': len(users_data.get('users', {}))
    }
    
    # 4. Write to zip
    with zipfile.ZipFile(backup_file, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('metadata.json', json.dumps(metadata, indent=4))
        zf.writestr('db_data.json', json.dumps(db_data, indent=4))
        zf.writestr('users.json', json.dumps(users_data, indent=4))
        
    print(f"Backup created successfully: {backup_file}")
    for k, v in metadata['tables_count'].items():
        print(f"  {k}: {v} records")
    print(f"  users: {metadata['users_count']} records")

if __name__ == '__main__':
    create_backup()

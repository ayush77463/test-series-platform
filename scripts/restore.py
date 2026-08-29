import sys
import os
import argparse
import zipfile
import json
import db

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def restore_backup(backup_file, force=False):
    if not os.path.exists(backup_file):
        print(f"Error: Backup file {backup_file} not found.")
        sys.exit(1)
        
    print(f"Opening {backup_file}...")
    with zipfile.ZipFile(backup_file, 'r') as zf:
        metadata = json.loads(zf.read('metadata.json'))
        print(f"Backup Timestamp: {metadata['timestamp']}")
        print(f"Data to restore:")
        for t, count in metadata.get('tables_count', {}).items():
            print(f"  - {t}: {count} records")
        print(f"  - users: {metadata.get('users_count', 0)} records")
        
        if not force:
            print("\nWARNING: Restoring will overwrite existing data.")
            print("To proceed, run this script with --force-destructive-restore")
            sys.exit(0)
            
        print("\nProceeding with destructive restore...")
        
        db_data = json.loads(zf.read('db_data.json'))
        users_data = json.loads(zf.read('users.json'))
        
        conn = db.get_db()
        
        for table, records in db_data.items():
            conn.execute(f"DELETE FROM {table}")
            if not records:
                continue
                
            columns = list(records[0].keys())
            placeholders = ', '.join(['?'] * len(columns))
            cols_str = ', '.join(columns)
            
            # Use conn.conn if wrapped, else conn
            cur = conn.cursor() if hasattr(conn, 'cursor') else conn
            for row in records:
                values = [row[c] for c in columns]
                cur.execute(f"INSERT INTO {table} ({cols_str}) VALUES ({placeholders})", values)
                
        conn.commit()
        conn.close()
        
        users_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'users.json')
        with open(users_path, 'w', encoding='utf-8') as f:
            json.dump(users_data, f, indent=4)
            
        print("Restore completed successfully!")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Restore application backup")
    parser.add_argument('backup_file', help="Path to the backup zip file")
    parser.add_argument('--force-destructive-restore', action='store_true', help="Acknowledge destructive overwrite")
    
    args = parser.parse_args()
    restore_backup(args.backup_file, args.force_destructive_restore)

import json

with open('data/users.json', 'r', encoding='utf-8') as f:
    data = json.load(f)
    
data['__README__'] = "PostgreSQL is now the authoritative user store. This file is retained as a legacy/migration source only and is no longer used by the application."

with open('data/users.json', 'w', encoding='utf-8') as f:
    json.dump(data, f, indent=4)

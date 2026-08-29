import json
with open(r'C:\Users\ayush\.gemini\antigravity-ide\brain\1aaa4143-3cb1-4130-a807-88c331462207\.system_generated\logs\transcript_full.jsonl', 'r', encoding='utf-8') as f:
    for line in f:
        if 'Earlier we fixed Full Mock' in line:
            obj = json.loads(line)
            if obj.get('type') == 'USER_INPUT':
                print(obj.get('content'))
                break

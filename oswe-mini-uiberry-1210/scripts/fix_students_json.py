p = r'C:\BugBash\workSpace2\issue_project\data\students.json'
with open(p, 'r', encoding='utf-8-sig') as f:
    s = f.read()
with open(p, 'w', encoding='utf-8') as f:
    f.write(s)
print('rewrote', p)

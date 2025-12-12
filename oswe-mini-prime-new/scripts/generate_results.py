import json, re, os

# Parse legacy results
legacy_file = os.path.join('results','legacy_test_results.txt')
post_file = os.path.join('results','test_results.txt')
server_log_file = os.path.join('logs','server.log')

with open(legacy_file,'r', encoding='utf-8') as f:
    txt = f.read()
res = {'raw': txt}
m = re.search(r"(\d+ failed, \d+ passed in [\d\.]+s)|(\d+ passed in [\d\.]+s)", txt)
res['summary'] = m.group(0) if m else ''
with open(os.path.join('results','results_pre.json'),'w', encoding='utf-8') as out:
    json.dump(res, out, indent=2)

with open(post_file,'r', encoding='utf-8') as f:
    txt2 = f.read()
res2 = {'raw': txt2}
mm = re.search(r"(\d+ passed in [\d\.]+s)|(\d+ failed, \d+ passed in [\d\.]+s)", txt2)
res2['summary'] = mm.group(0) if mm else ''
with open(os.path.join('results','results_post.json'),'w', encoding='utf-8') as out:
    json.dump(res2, out, indent=2)

# Aggregated metrics
with open(server_log_file,'r', encoding='utf-8') as f:
    server_log = f.read()

agg = {'legacy_summary': res['summary'], 'new_summary': res2['summary'], 'server_log_tail': server_log[-1024:]}
with open(os.path.join('results','aggregated_metrics.json'),'w', encoding='utf-8') as out:
    json.dump(agg, out, indent=2)

print('Wrote JSON summary files to results/')

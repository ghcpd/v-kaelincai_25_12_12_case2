import requests

url = 'http://127.0.0.1:8000/rank'
payload = [{"name": "X", "score": 95},{"name":"Y","score":95}]
try:
    r = requests.post(url, json=payload, timeout=5)
    print('Status', r.status_code)
    print('Body', r.json())
except Exception as e:
    print('Error', e)

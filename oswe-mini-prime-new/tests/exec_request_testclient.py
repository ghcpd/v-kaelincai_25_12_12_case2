from fastapi.testclient import TestClient
from src.app import app

client = TestClient(app)
res = client.post('/rank', json=[{'name': 'Test', 'score': 95},{'name':'T2','score':95}])
print('status', res.status_code)
print('json', res.json())

import json
import urllib.request

url = "http://127.0.0.1:8000/api/enhance"
payload = {
    "draft": {"sections": [{"key": "s1", "title": "Test", "body": "Test body", "prompt_items": []}]},
    "requirements": {},
    "profile": {},
}
req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
        print("STATUS:", resp.getcode())
        print(body)
except Exception as e:
    print("ERROR:", e)

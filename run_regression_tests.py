import urllib.request
import json
import http.cookiejar
import time

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
BASE = 'http://127.0.0.1:8000/api'
tests = []

def run_test(id, name, method, func):
    start = time.time()
    try:
        func()
        dur = (time.time() - start) * 1000
        tests.append((id, name, dur, "PASS", ""))
    except Exception as e:
        dur = (time.time() - start) * 1000
        tests.append((id, name, dur, "FAIL", str(e)))

def req(path, method='GET', data=None):
    r = urllib.request.Request(BASE + path, method=method)
    if data:
        r.data = json.dumps(data).encode()
        r.add_header('Content-Type', 'application/json')
    return opener.open(r)

# Login
def t1():
    req('/auth/login', 'POST', {'email': 'naman@civic.org', 'password': 'password123'})
run_test("REG-01", "Auth Login", "POST", t1)

# Combined Dashboard
def t2():
    req('/stats')
run_test("REG-02", "Combined Stats", "GET", t2)

# Posts
def t3():
    req('/posts')
run_test("REG-03", "Fetch Posts", "GET", t3)

for t in tests:
    print(f"{t[0]} - {t[1]} - {t[2]:.2f}ms - {t[3]} - {t[4]}")


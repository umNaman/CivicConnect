import urllib.request
import json
import http.cookiejar

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

# 1. Sign in as Resident (naman@civic.org)
req = urllib.request.Request('http://127.0.0.1:8000/api/auth/login', 
                             data=json.dumps({'email': 'naman@civic.org', 'password': 'password123'}).encode(),
                             headers={'Content-Type': 'application/json'})
res = opener.open(req)
print("Login:", res.getcode())

# 2. Join a second community (e.g. community_id 2)
req = urllib.request.Request('http://127.0.0.1:8000/api/communities/join', 
                             data=json.dumps({'community_id': 2}).encode(),
                             headers={'Content-Type': 'application/json'})
res = opener.open(req)
print("Join:", res.getcode())

# 3. Fetch dashboard stats
req = urllib.request.Request('http://127.0.0.1:8000/api/stats')
res = opener.open(req)
stats = json.loads(res.read())
print("Stats (Combined):", stats)

# 4. Fetch posts
req = urllib.request.Request('http://127.0.0.1:8000/api/posts')
res = opener.open(req)
posts = json.loads(res.read())
print("Posts (Combined):", len(posts), [p.get('community_name') for p in posts])


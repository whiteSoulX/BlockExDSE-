"""B-17: request limits and web origins. The limit checks need no running system; the origin check does."""
import urllib.request

from _client import BASE, Checker
from fastapi import FastAPI
from fastapi.testclient import TestClient

import limits

check = Checker()
app = FastAPI()
app.get("/api/x")(lambda: {})
app.post("/api/x")(lambda: {})
app.get("/page")(lambda: {})
now = [6000.0]
app.add_middleware(limits.RateLimit, identify={"t1": "alice", "t2": "bob"}.get, behind_proxy=True, clock=lambda: now[0],
                   limits={"user_write": 2, "guest_write": 2, "guest_read": 3, "all_writes": 7})
c = TestClient(app)
post = lambda token=None, ip="1.1.1.1": c.post("/api/x", headers={"cf-connecting-ip": ip, **({"authorization": "Bearer " + token} if token else {})})

codes = [post().status_code for _ in range(3)]
check("a third change in a minute is refused", codes == [200, 200, 429], str(codes))
check("the answer says when to try again", post().headers.get("retry-after") == "60")
check("another address is not affected", post(ip="2.2.2.2").status_code == 200)
check("signed-in users on one address are counted one by one",
      [post("t1").status_code, post("t1").status_code, post("t2").status_code] == [200, 200, 200])
check("a made-up token does not give a fresh allowance", post("nonsense").status_code == 429)
codes = [post(ip=f"3.3.3.{i}").status_code for i in range(3)]
check("many addresses together hit the total limit", codes[-1] == 429, str(codes))
reads = [c.get("/api/x", headers={"cf-connecting-ip": "4.4.4.4"}).status_code for _ in range(4)]
check("reads have their own limit", reads == [200, 200, 200, 429], str(reads))
check("pages outside /api are never limited", all(c.get("/page").status_code == 200 for _ in range(9)))
now[0] += 60
check("the count starts again after a minute", post().status_code == 200)

req = urllib.request.Request(BASE + "/api/info", headers={"Origin": "https://example.org"})
with urllib.request.urlopen(req, timeout=30) as r:
    check("another web site is not given access", r.headers.get("access-control-allow-origin") is None)
check.finish()

"""B-17: request limits for the public API.

Signed-in users are counted one by one, so visitors who share one Wi-Fi address do not block each other. Everyone else
is counted by address. A total limit on changes protects the server when requests come from many addresses.
Counts are kept in memory and start again every minute."""
import json
import time

LIMITS = {                      # requests per minute
    "user_write": 60, "user_read": 900,
    "guest_write": 60, "guest_read": 1200,
    "all_writes": 1200,
}


class RateLimit:
    def __init__(self, app, identify, behind_proxy=False, limits=None, clock=time.time):
        self.app, self.identify, self.behind_proxy, self.clock = app, identify, behind_proxy, clock
        self.limits = {**LIMITS, **(limits or {})}
        self.minute, self.counts = None, {}

    def _address(self, scope, headers):
        if self.behind_proxy and headers.get("cf-connecting-ip"):     # set by the proxy in front of Render
            return headers["cf-connecting-ip"]
        return (scope.get("client") or ("unknown",))[0]

    def _over(self, key, limit):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key] > limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/") or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        now = self.clock()
        if int(now // 60) != self.minute:
            self.minute, self.counts = int(now // 60), {}
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        token = headers.get("authorization", "").removeprefix("Bearer ").strip()
        user = self.identify(token) if token else None
        who = f"user:{user}" if user else f"guest:{self._address(scope, headers)}"
        kind = "read" if scope["method"] in ("GET", "HEAD") else "write"
        over = self._over((who, kind), self.limits[("user_" if user else "guest_") + kind])
        if not over and kind == "write":
            over = self._over("all", self.limits["all_writes"])
        if not over:
            return await self.app(scope, receive, send)
        body = json.dumps({"detail": "Too many requests. Please wait a minute and try again."}).encode()
        await send({"type": "http.response.start", "status": 429,
                    "headers": [(b"content-type", b"application/json"), (b"retry-after", str(60 - int(now % 60)).encode())]})
        await send({"type": "http.response.body", "body": body})

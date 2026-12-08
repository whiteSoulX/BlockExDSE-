"""Chain relay: sits between BlockExDSE and the local Hardhat node when persistence is on (v2.2).

    edge nodes, deploy.py  ->  relay 127.0.0.1:8545  ->  Hardhat 127.0.0.1:8546

Reads pass straight through. Every transaction is sent one at a time: the relay first gives the next block the current
wall-clock time (evm_setNextBlockTimestamp), sends the transaction, and, if a block was mined, records the request and that
timestamp as a chain event (see persist.py). On a restart the relay replays the first N events with their original
timestamps, so Hardhat rebuilds exactly the same chain: same blocks, same transaction hashes, same balances. N is the number
of events that the last gateway snapshot matches.

Environment: RELAY_REPLAY=N (replay the first N saved events before serving), RELAY_PORT (8545), HARDHAT_PORT (8546).
"""
import http.client
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persist  # noqa: E402

LISTEN = int(os.getenv("RELAY_PORT", "8545"))
UPSTREAM = int(os.getenv("HARDHAT_PORT", "8546"))
WRITES = {"eth_sendTransaction", "eth_sendRawTransaction"}
UNSAFE = {"evm_snapshot", "evm_revert", "hardhat_reset", "evm_increaseTime", "evm_setNextBlockTimestamp", "evm_mine",
          "hardhat_mine", "hardhat_setBalance", "hardhat_setCode", "hardhat_setStorageAt", "hardhat_setNonce"}

STORE = persist.open_store()
W = {"lock": threading.Lock(), "count": 0, "saved": 0, "last_ts": 0, "broken": "", "ready": False, "replay": [0, 0]}
_local = threading.local()


def upstream(method, params=None):
    """One JSON-RPC call to Hardhat on a per-thread keep-alive connection."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []})
    for attempt in (1, 2):
        conn = getattr(_local, "conn", None)
        if conn is None:
            conn = _local.conn = http.client.HTTPConnection("127.0.0.1", UPSTREAM, timeout=120)
            conn.connect()
            conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            conn.request("POST", "/", body, {"Content-Type": "application/json"})
            return json.loads(conn.getresponse().read())
        except (http.client.HTTPException, OSError):
            _local.conn = None
            if attempt == 2:
                raise


def block_number():
    return int(upstream("eth_blockNumber")["result"], 16)


def record(ev):
    for wait in (0, 0.5, 2, 5):
        try:
            time.sleep(wait)
            STORE.add_event(ev)
            return True
        except Exception as e:      # the database is unreachable: keep trading, but stop snapshots past this point
            err = str(e)[:160]
    W["broken"] = f"event {ev['_id']} not saved: {err}"
    print(f"[relay] {W['broken']}", flush=True)
    return False


def send_write(method, params, rid):
    """Send one transaction with a recorded block timestamp. Returns the upstream response with the caller's id."""
    with W["lock"]:
        ts = max(int(time.time()), W["last_ts"])
        upstream("evm_setNextBlockTimestamp", [ts])
        b0 = block_number()
        resp = upstream(method, params)
        b1 = block_number()
        if b1 > b0:                                   # a block was mined (also when the transaction reverted)
            i = W["count"]
            if not W["broken"] and record({"_id": i, "m": method, "p": params, "ts": ts, "b": b1,
                                           "h": resp.get("result") if isinstance(resp.get("result"), str) else None}):
                W["saved"] = i + 1                    # events 0..saved-1 are all in the database, without gaps
            W["count"] = i + 1
            W["last_ts"] = ts
    resp["id"] = rid
    return resp


def replay(n):
    """Rebuild the chain from the first n saved events. Stops at the first difference (the caller then starts fresh)."""
    W["replay"] = [0, n]
    t0, done = time.time(), 0
    for ev in STORE.iter_events(n):
        if ev["_id"] != done:
            raise RuntimeError(f"saved events have a gap at {done}")
        r = upstream("evm_setNextBlockTimestamp", [ev["ts"]])
        if r.get("error"):
            raise RuntimeError(f"event {done}: timestamp refused: {r['error'].get('message')}")
        b0 = block_number()
        r = upstream(ev["m"], ev["p"])
        b1 = block_number()
        if b1 != b0 + 1 or b1 != ev["b"]:
            raise RuntimeError(f"event {done}: block {b1}, expected {ev['b']}")
        if ev.get("h") and r.get("result") != ev["h"]:
            raise RuntimeError(f"event {done}: transaction hash differs")
        done += 1
        W["replay"][0] = done
        W["last_ts"] = ev["ts"]
        if done % 500 == 0:
            print(f"[relay] replayed {done}/{n} transactions ({time.time() - t0:.0f} s)", flush=True)
    if done != n:
        raise RuntimeError(f"only {done} of {n} saved events found")
    STORE.drop_events_from(n)                        # transactions after the last snapshot are not known to the gateway
    W["count"] = W["saved"] = n
    print(f"[relay] chain rebuilt: {n} transactions in {time.time() - t0:.1f} s", flush=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)   # no 40 ms Nagle/delayed-ACK stalls

    def log_message(self, *a):
        pass

    def _reply(self, obj, code=200):
        data = json.dumps(obj).encode()
        head = (f"HTTP/1.1 {code} OK\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
                f"Connection: keep-alive\r\n\r\n").encode()
        self.wfile.write(head + data)                                          # one packet: headers and body together

    def do_POST(self):
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except Exception:
            return self._reply({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}, 400)
        out = [self.one(r) for r in req] if isinstance(req, list) else self.one(req)
        self._reply(out)

    def one(self, r):
        rid, method, params = r.get("id"), r.get("method"), r.get("params") or []
        if method == "relay_status":
            return {"jsonrpc": "2.0", "id": rid, "result": {
                "ready": W["ready"], "events": W["count"], "saved_events": W["saved"],
                "broken": W["broken"], "replay": W["replay"], "backend": STORE.kind if STORE else None}}
        if not W["ready"]:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": "the chain is being restored"}}
        if method in UNSAFE:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"{method} is not available while the chain is saved"}}
        if method in WRITES:
            return send_write(method, params, rid)
        resp = upstream(method, params)
        resp["id"] = rid
        return resp


def main():
    if STORE is None:
        sys.exit("chain_relay: set MONGO_URL or PERSIST_DIR")
    srv = ThreadingHTTPServer(("127.0.0.1", LISTEN), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    n = int(os.getenv("RELAY_REPLAY", "0") or 0)
    try:
        if n:
            replay(n)
        else:
            STORE.drop_events_from(0)                # a fresh exchange: forget events from an earlier, unsnapshotted run
    except Exception as e:
        print(f"[relay] RESTORE FAILED: {e}", flush=True)
        sys.exit(3)
    W["ready"] = True
    print(f"[relay] ready on {LISTEN} -> Hardhat {UPSTREAM} ({STORE.kind}, {W['count']} transactions so far)", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

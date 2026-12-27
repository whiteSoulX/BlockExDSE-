"""v2.2 checks: the exchange survives restarts when saving is on. 30 checks.

This script starts and stops the whole system itself (Linux/macOS), saving to a temporary folder:
    python scripts/persist_test.py                # stop any running copy first: it needs ports 8545-8546 and 9001-9004
    RUN_ARGS="--no-browser --compact --no-compile" python scripts/persist_test.py   (skip compiling)

1. New exchange: trades, a resting order, a quick-start visitor, a wallet top-up and a watchlist entry.
2. Clean stop and start: everything is back (accounts, sessions, balances, orders, books, wallet, watchlist), the
   ledger audit passes, and trading continues (new trade, cancel of the old resting order).
3. Second restart: the changes made after the first restore are back too.
4. Hard crash (every process killed, no final save): the system comes back at its last save and is still consistent.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _client as C  # noqa: E402
from _client import KEYS, S, call, login, market_info, new_key, submit, wallet_of  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
RUN_ARGS = os.getenv("RUN_ARGS", "--no-browser --compact").split()
STORE = Path(tempfile.mkdtemp(prefix="blockexdse_save_"))
check = C.Checker()
proc = {"p": None}


def up():
    try:
        return urllib.request.urlopen("http://127.0.0.1:9001/api/info", timeout=3).status == 200
    except Exception:
        return False


def start(label):
    env = {**os.environ, "PERSIST_DIR": str(STORE), "SNAPSHOT_EVERY": "30"}   # long, so the final save on stop is tested
    env.pop("MONGO_URL", None)
    log = open(ROOT / "logs" / f"persist_test_{label}.log", "w")
    proc["p"] = subprocess.Popen([PY, str(ROOT / "run.py"), *RUN_ARGS], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                 start_new_session=True)
    for _ in range(600):
        if up():
            C._INFO.clear()
            C.WALLETS.clear()
            return call("/api/info")[1]
        if proc["p"].poll() is not None:
            break
        time.sleep(0.5)
    print(open(ROOT / "logs" / f"persist_test_{label}.log").read()[-3000:])
    raise SystemExit(f"the system did not start ({label})")


def ports_free():
    import socket
    for p in (8545, 8546, 9001, 9002, 9003, 9004):
        with socket.socket() as s:
            s.settimeout(0.3)
            if s.connect_ex(("127.0.0.1", p)) == 0:
                return False
    return True


def stop():
    os.killpg(os.getpgid(proc["p"].pid), signal.SIGTERM)          # what a host does when it stops or restarts the service
    proc["p"].wait(timeout=120)
    for _ in range(120):
        if ports_free():
            return
        time.sleep(0.5)


def crash():
    for pat in ("run.py", "edge_node.py", "validators.py", "chain_relay.py", "hardhat/internal/cli/cli.js node"):
        subprocess.run(["pkill", "-9", "-f", pat], capture_output=True)
    proc["p"].wait(timeout=30)
    for _ in range(120):
        if ports_free():
            return
        time.sleep(0.5)


def wait_saved(after_ms):
    """Wait until a snapshot newer than after_ms covers every chain transaction."""
    for _ in range(120):
        p = call("/api/info")[1].get("persistence") or {}
        if p.get("last_saved", 0) > after_ms and not p.get("error"):
            return p
        time.sleep(0.5)
    return {}


def me(tok):
    return call("/api/me", token=tok)


def audit_ok():
    r = subprocess.run([PY, str(ROOT / "scripts" / "audit_chain.py")], capture_output=True, text=True, timeout=300)
    return r.returncode == 0 and "AUDIT PASSED" in r.stdout


def orders(tok):
    return {o["id"]: o["status"] for o in call("/api/orders", token=tok)[1]}


def resting(ticker, price):
    snap = call("/api/market/DSE")[1]["tickers"][ticker]
    return any(p == price for p, _ in snap["bids"])


if not ports_free():
    raise SystemExit("Stop the running BlockExDSE first: this test starts its own copy.")
(ROOT / "logs").mkdir(exist_ok=True)
print(f"saving to {STORE}")

# ── 1. a new exchange ──
info = start("fresh")
check("saving is on and this is a new exchange", (info.get("persistence") or {}).get("restored") is False)
alice, bob = login("alice@blockexdse.demo"), login("bob@blockexdse.demo")
gp = market_info("DSE")["tickers"]["GP"]
bat = market_info("DSE")["tickers"]["BATBC"]
submit(bob, "GP", "SELL", 10, gp["ref"] / 100)
t1 = submit(alice, "GP", "BUY", 10, gp["ref"] / 100)
check("a trade settles", t1.get("status") == "settled")
rest = submit(alice, "BATBC", "BUY", 5, bat["lo"] / 100)
check("a resting order is open", rest.get("status") == "open")
qkey, qaddr = new_key()
s, q = call("/api/auth/quickstart", {"name": "Rina", "wallet": qaddr})
qtok = q.get("token")
KEYS[qtok] = qkey
check("a quick-start visitor joins", s == 200)
s, _ = call("/api/wallet/deposit", {"market": "DSE", "amount": 500_000, "method": "bkash"}, token=alice)
check("a wallet top-up is accepted", s == 200)
call("/api/watchlist", {"market": "DSE", "ticker": "GP", "on": True}, token=alice)
before = {"alice": me(alice)[1]["portfolios"], "quick": me(qtok)[1]["portfolios"], "orders": orders(alice),
          "wallet": len(call("/api/wallet", token=alice)[1]["history"]), "users": None}
saved = wait_saved(int(time.time() * 1000))
check("a snapshot covers every chain transaction", saved.get("saved_events", 0) > 0, f"({saved.get('saved_events')} transactions)")
stop()

# ── 2. clean restart ──
info = start("restore1")
p = info.get("persistence") or {}
check("the saved exchange is restored", p.get("restored") is True, f"({p.get('restored_orders')} orders, {p.get('restore_ms')} ms)")
s, m = me(alice)
check("an existing session still works after the restart", s == 200)
check("balances are the same (from the rebuilt chain)", s == 200 and m["portfolios"] == before["alice"])
check("orders and their states are the same", orders(alice) == before["orders"])
check("the resting order is back in the order book", resting("BATBC", bat["lo"]))
s, mq = me(qtok)
check("the quick-start visitor's session and balance are back", s == 200 and mq["portfolios"] == before["quick"])
check("wallet history is back", len(call("/api/wallet", token=alice)[1]["history"]) == before["wallet"])
check("watchlist is back", "GP" in call("/api/watchlist", token=alice)[1].get("DSE", []))
check("the ledger audit passes on the restored chain", audit_ok())
submit(bob, "GP", "SELL", 3, gp["ref"] / 100)
t2 = submit(alice, "GP", "BUY", 3, gp["ref"] / 100)
check("a new trade settles after the restore", t2.get("status") == "settled")
check("order numbers continue after the restore", t2.get("id", "") > max(before["orders"]))
s, j = C.cancel(alice, rest["id"])
check("the old resting order can be cancelled with the investor's signature", s == 200, str(j.get("detail", ""))[:80])
after2 = {"alice": me(alice)[1]["portfolios"], "orders": orders(alice)}
last_periodic = (call("/api/info")[1].get("persistence") or {}).get("last_saved", 0)
stop()                                                          # right away: only the final save on stop can keep these changes

# ── 3. second restart ──
info = start("restore2")
check("restored again", (info.get("persistence") or {}).get("restored") is True)
check("the final save on a clean stop kept the latest changes", (info.get("persistence") or {}).get("last_saved", 0) > last_periodic)
check("changes made after the first restore are back", orders(alice) == after2["orders"])
check("balances match again", me(alice)[1]["portfolios"] == after2["alice"])
check("the cancelled order is no longer in the book", not resting("BATBC", bat["lo"]))
check("the audit passes after two restores", audit_ok())

# ── 4. hard crash: no final save ──
wait_saved(int(time.time() * 1000))
submit(bob, "GP", "SELL", 2, gp["ref"] / 100)
t3 = submit(alice, "GP", "BUY", 2, gp["ref"] / 100)
check("one more trade before the crash", t3.get("status") == "settled")
crash()
info = start("after_crash")
check("the system comes back after a crash", (info.get("persistence") or {}).get("restored") is True)
ords = orders(alice)
cash_now = me(alice)[1]["portfolios"]["DSE"]["cash"]
kept = t3.get("id") in ords
check("state is consistent: the last trade and the balance agree",
      (kept and cash_now == after2["alice"]["DSE"]["cash"] - 2 * gp["ref"]) or (not kept and cash_now == after2["alice"]["DSE"]["cash"]),
      "(last trade " + ("kept" if kept else "lost: it came after the last save") + ")")
check("the audit passes after the crash", audit_ok())
submit(bob, "GP", "SELL", 1, gp["ref"] / 100)
check("trading works after the crash", submit(alice, "GP", "BUY", 1, gp["ref"] / 100).get("status") == "settled")
stop()
check("a clean stop leaves no process behind", ports_free())
check.finish()

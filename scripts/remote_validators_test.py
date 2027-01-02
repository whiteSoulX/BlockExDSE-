"""B-06b: validators 2 to 4 run from their own folders, with their own copy of deployment.json, and are reached by URL.

    python scripts/remote_validators_test.py        (stop any running copy first; it starts everything itself)

Everything runs on this one computer, so it checks the wiring, not a real network between computers.
RUN_ARGS adds run.py options (for example "--no-compile")."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from _client import ROOT, Checker, call, login, submit

PY = sys.executable
env = {k: v for k, v in os.environ.items() if k not in ("MONGO_URL", "PERSIST_DIR", "VALIDATOR_URLS", "RPC_FALLBACKS")}
env.update(RPC_URL="http://127.0.0.1:8545", NODE_TOKEN="test-token-" + "x" * 32, KEY_SECRET="test-secret-" + "y" * 32,
           # Hardhat's first published test account: a local test chain only
           CHAIN_PRIVATE_KEY="0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80",
           VALIDATOR_URLS=",".join(f"{i}=http://127.0.0.1:{9000 + i}" for i in (2, 3, 4)))
ARGS = os.getenv("RUN_ARGS", "").split()
procs = []
tmp = Path(tempfile.mkdtemp(prefix="blockexdse-validators-"))


def start(name, cmd, cwd=ROOT, extra=None):
    log = open(tmp / f"{name}.log", "w", encoding="utf-8")
    p = subprocess.Popen(cmd, cwd=cwd, env={**env, **(extra or {})}, stdout=log, stderr=subprocess.STDOUT)
    procs.append(p)
    return p


def status(url, data=None):
    try:
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def wait(test, what, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return
        time.sleep(0.5)
    for log in tmp.glob("*.log"):
        print(f"--- {log.name}\n" + log.read_text(encoding="utf-8", errors="ignore")[-2000:])
    raise SystemExit(f"FAIL {what} did not become ready")


def validator(i):
    folder = tmp / f"computer{i}"
    # a validator holds no admin key: it only reads the chain
    p = subprocess.Popen([PY, str(folder / "edge" / "remote_validator.py"), str(i)], cwd=folder,
                         env={k: v for k, v in env.items() if k not in ("CHAIN_PRIVATE_KEY", "VALIDATOR_URLS")},
                         stdout=open(tmp / f"validator{i}.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    procs.append(p)
    wait(lambda: status(f"http://127.0.0.1:{9000 + i}/health") == 200, f"validator {i}")
    return p


def main():
    if status("http://127.0.0.1:9001/api/info"):
        raise SystemExit("Stop the running copy of BlockExDSE first.")
    # node directly, not npx: stopping npx can leave the chain running
    start("chain", [shutil.which("node") or "node", str(ROOT / "node_modules" / "hardhat" / "internal" / "cli" / "cli.js"), "node", "--port", "8545"])
    wait(lambda: status("http://127.0.0.1:8545", b'{"jsonrpc":"2.0","method":"eth_chainId","id":1}') == 200, "the chain")
    subprocess.run([PY, str(ROOT / "run.py"), "--deploy-only", *ARGS], cwd=ROOT, env=env, check=True)
    for i in (2, 3, 4):
        shutil.copytree(ROOT / "edge", tmp / f"computer{i}" / "edge", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "deployment.json", tmp / f"computer{i}" / "deployment.json")
    nodes = {i: validator(i) for i in (2, 3, 4)}
    start("app", [PY, str(ROOT / "run.py"), "--no-browser", "--no-compile", "--demo-delay", "0", *ARGS])
    wait(lambda: status("http://127.0.0.1:9001/api/info") == 200, "the gateway", 240)

    check = Checker()
    alice, bob, carol, admin = (login("alice@blockexdse.demo"), login("bob@blockexdse.demo"),
                                login("carol@blockexdse.demo"), login("admin@blockexdse.demo", "Admin@123"))
    up = call("/api/nodes", token=admin)[1]
    check("the gateway reaches all four validators", len(up) == 4 and all(n["up"] for n in up))
    check("a validator refuses a caller without the shared token",
          status("http://127.0.0.1:9002/attest", b'{"market":"DSE","orders":[]}') == 403)
    submit(bob, "GP", "SELL", 10, 300)
    o = submit(alice, "GP", "BUY", 10, 300)
    check("routine order settles with validators reached by URL", o["status"] == "settled" and o["votes"]["agree"] == 3, o["status"])
    o = submit(alice, "GP", "BUY", 1700, 300)
    check("risky order gets 4 of 4", o["status"] == "open" and o["votes"]["agree"] == 4, o["status"])

    nodes[4].terminate()
    nodes[4].wait(timeout=20)
    price = call("/api/info")[1]["markets"]["DSE"]["tickers"]["BATBC"]["ref"] / 100
    o = submit(carol, "BATBC", "SELL", 1, price)
    check("one validator stopped: a routine order still passes with 3 of 4",
          o["status"] == "open" and o["votes"]["agree"] == 3, o["status"])
    o = submit(carol, "GP", "BUY", 1700, 300)
    check("one validator stopped: a risky order is held for review",
          o["status"] == "held" and o["held"]["have"] == 3 and o["held"]["need"] == 4, o["status"])

    nodes[4] = validator(4)
    o = submit(bob, "GP", "BUY", 1700, 300)
    check("validator back: a risky order passes with 4 of 4", o["status"] == "open" and o["votes"]["agree"] == 4, o["status"])
    audit = subprocess.run([PY, str(ROOT / "scripts" / "audit_chain.py")], cwd=ROOT, env=env, capture_output=True, text=True)
    check("independent ledger audit passes", audit.returncode == 0, "" if audit.returncode == 0 else audit.stdout[-800:])
    return check


if __name__ == "__main__":
    try:
        result = main()
    finally:
        for p in reversed(procs):
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                p.kill()
    result.finish()

"""B-06b: run one edge validator on its own computer.

    python edge/remote_validator.py 2

Needs, on this computer: deployment.json copied from the gateway's computer, RPC_URL (a blockchain node, default
http://127.0.0.1:8545), and NODE_TOKEN and KEY_SECRET with the same values as on the gateway's computer.
It signs nothing on-chain, so it needs no CHAIN_PRIVATE_KEY."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def die(msg):
    raise SystemExit("ERROR: " + msg)


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("2", "3", "4"):
        die("Say which validator this is: python edge/remote_validator.py 2   (or 3, or 4)")
    for name in ("NODE_TOKEN", "KEY_SECRET"):
        if len(os.getenv(name, "")) < 32:
            die(f"Set {name} to the same secret (32 characters or more) as on the gateway's computer.")
    node = int(sys.argv[1])
    os.environ.update(NODE_ID=str(node), PORT=str(9000 + node), HOST="0.0.0.0", NODE_AUTH="1")
    url = os.getenv("RPC_URL", "http://127.0.0.1:8545")

    dep = ROOT / "deployment.json"
    if not dep.exists():
        die("deployment.json is missing. Copy it from the gateway's computer.")
    from web3 import Web3
    try:
        w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 10}))
        ok = all(len(w3.eth.get_code(a)) > 0 for a in json.loads(dep.read_text(encoding="utf-8"))["contracts"].values())
    except Exception as e:
        die(f"Cannot read the blockchain at {url}: {e}")
    if not ok:
        die("This deployment.json does not match the chain. Copy the newest one from the gateway's computer.")
    print(f"[validator {node}] listening on port {9000 + node} (only calls with the shared token are accepted)", flush=True)
    os.execv(sys.executable, [sys.executable, str(ROOT / "edge" / "edge_node.py")])


if __name__ == "__main__":
    main()

"""B-06a: the exchange on a 4-node Hyperledger Besu network (QBFT) in Docker, on one machine.

    python besu/network.py up            create keys and the genesis block (first time), start the four nodes
    python besu/network.py run           start BlockExDSE on that network (takes the same options as run.py)
    python besu/network.py status        block height and peers of each node
    python besu/network.py stop 1        stop one node; trading goes on with the other three
    python besu/network.py start 1       start it again; it catches up
    python besu/network.py exec scripts/audit_chain.py      run a script against this network
    python besu/network.py down          remove the nodes, their data and their keys

All four nodes run on one computer, so this shows the consensus software working, not independent operators.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NET = HERE / "network"
COMPOSE = HERE / "docker-compose.yml"
IMAGE = os.getenv("BESU_IMAGE", "hyperledger/besu:26.12.0")
CHAIN_ID = 20270
NODES = (1, 2, 3, 4)
RPC = {i: f"http://127.0.0.1:{8544 + i}" for i in NODES}

# The first of Hardhat's published test accounts. Everyone knows this key: it is only for this local test network,
# whose ports listen on 127.0.0.1 only. Never use it on a real network.
ADMIN_ADDRESS = "f39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
ADMIN_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"

QBFT_CONFIG = {
    "genesis": {
        "config": {"chainId": CHAIN_ID, "londonBlock": 0, "zeroBaseFee": True,   # free gas; web3 needs the London base fee field
                   "qbft": {"blockperiodseconds": 1, "epochlength": 30000, "requesttimeoutseconds": 4}},
        "nonce": "0x0", "timestamp": "0x58ee40ba", "gasLimit": "0x3938700", "difficulty": "0x1",
        "mixHash": "0x63746963616c2062797a616e74696e65206661756c7420746f6c6572616e6365",
        "coinbase": "0x0000000000000000000000000000000000000000",
        "alloc": {ADMIN_ADDRESS: {"balance": "0x200000000000000000000000000000000000000000000000000000000000000"}},
    },
    "blockchain": {"nodes": {"generate": True, "count": len(NODES)}},
}


def die(msg):
    raise SystemExit("ERROR: " + msg)


def docker(*args, **kw):
    if not shutil.which("docker"):
        die("Docker was not found. Use GitHub Codespaces, or install Docker Desktop.")
    return subprocess.run(["docker", *args], **kw)


def compose(*args):
    if docker("compose", "-f", str(COMPOSE), *args).returncode != 0:
        die("docker compose " + " ".join(args) + " failed (see the messages above)")


def setup():
    """Node keys and genesis block, made by Besu itself. Kept in besu/network/ (not committed)."""
    if (NET / "genesis.json").exists() and (NET / "static-nodes.json").exists():
        return
    shutil.rmtree(NET, ignore_errors=True)
    NET.mkdir()
    (NET / "config.json").write_text(json.dumps(QBFT_CONFIG, indent=2), encoding="utf-8")
    user = ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
    print("==> Creating four node keys and the genesis block (the first time also downloads Besu)")
    r = docker("run", "--rm", *user, "-v", f"{NET}:/work", IMAGE, "operator", "generate-blockchain-config",
               "--config-file=/work/config.json", "--to=/work/out", "--private-key-file-name=key")
    keys = sorted((NET / "out" / "keys").glob("0x*"))
    if r.returncode != 0 or len(keys) != len(NODES):
        die("Besu could not create the network files (see the messages above)")
    enodes = []
    for i, src in zip(NODES, keys):
        node = NET / f"node{i}"
        node.mkdir()
        shutil.copy(src / "key", node / "key")
        pub = (src / "key.pub").read_text(encoding="utf-8").strip()
        enodes.append(f"enode://{pub[2:] if pub.startswith('0x') else pub}@172.28.0.1{i}:30303")
    shutil.copy(NET / "out" / "genesis.json", NET / "genesis.json")
    (NET / "static-nodes.json").write_text(json.dumps(enodes, indent=2), encoding="utf-8")
    shutil.rmtree(NET / "out")
    for p in [NET, *NET.rglob("*")]:                 # the nodes run as another user inside Docker and must read these
        p.chmod(0o755 if p.is_dir() else 0o644)


def rpc(url, method, params=()):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=3).read())["result"]


def node_state(i):
    """(block height, peers), or None when the node does not answer."""
    try:
        return int(rpc(RPC[i], "eth_blockNumber"), 16), int(rpc(RPC[i], "net_peerCount"), 16)
    except Exception:
        return None


def status():
    for i in NODES:
        s = node_state(i)
        print(f"  node {i}  {RPC[i]}  " + (f"block {s[0]}, {s[1]} peers" if s else "not answering"))


def up():
    if not (NET / "static-nodes.json").exists():
        compose("down", "-v")                    # data left from an earlier network would not match new keys
    setup()
    compose("up", "-d")
    print("==> Waiting for the four nodes to connect and make blocks")
    end = time.time() + 180
    while time.time() < end:
        states = [node_state(i) for i in NODES]
        if all(s and s[0] >= 2 and s[1] == len(NODES) - 1 for s in states):
            status()
            print("The network is ready. Next: python besu/network.py run")
            return
        time.sleep(2)
    status()
    die("the network did not become ready. See: docker compose -f besu/docker-compose.yml logs")


def chain_env():
    """What run.py and the scripts need to use this network. Other nodes are tried when node 1 does not answer."""
    return {**os.environ, "RPC_URL": RPC[1], "RPC_FALLBACKS": ",".join(RPC[i] for i in NODES[1:]),
            "CHAIN_PRIVATE_KEY": ADMIN_KEY}


def with_network(args, python=sys.executable):
    if not node_state(1):
        print("Note: node 1 is not answering; the other nodes are used.")
    try:
        p = subprocess.Popen([python, *args], env=chain_env(), cwd=ROOT)
        while True:
            try:
                return p.wait()
            except KeyboardInterrupt:                # run.py gets Ctrl+C too and stops everything itself
                continue
    except OSError as e:
        die(str(e))


def main():
    cmd, rest = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if cmd == "up":
        up()
    elif cmd == "status":
        status()
    elif cmd == "height" and len(rest) == 1:
        s = node_state(int(rest[0]))
        if not s:
            die(f"node {rest[0]} is not answering")
        print(s[0])
    elif cmd in ("stop", "start") and len(rest) == 1 and rest[0] in [str(i) for i in NODES]:
        compose(cmd, "node" + rest[0])
        time.sleep(3)
        status()
    elif cmd == "run":
        if not node_state(1):
            die("start the network first (python besu/network.py up); node 1 must be running when the app starts")
        raise SystemExit(with_network([str(ROOT / "run.py"), *rest]))
    elif cmd == "exec" and rest:
        venv = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        raise SystemExit(with_network(rest, str(venv) if venv.exists() else sys.executable))
    elif cmd == "logs":
        compose("logs", "--tail", "200", *["node" + n for n in rest])
    elif cmd == "down":
        compose("down", "-v")
        shutil.rmtree(NET, ignore_errors=True)
        print("Removed the network, its data and its keys.")
    else:
        print(__doc__)
        raise SystemExit(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
BlockExDSE one-command launcher for Windows, Linux and macOS.

    Linux / macOS :  python3 run.py        (or ./run_all.sh)
    Windows       :  py run.py             (or double-click run_all.bat)

What it does: installs dependencies on first run, compiles the contract, starts the Hardhat
chain, deploys, starts three edge nodes, opens the dashboard. Ctrl+C stops everything.
Other chains: set RPC_URL and CHAIN_PRIVATE_KEY (a funded TEST-network key) before running; see README.
Options: --no-browser   --demo-delay SECONDS   --no-compile   --lan (phone access)   --block-time MS
         --demo   (poster day: live market simulator on, faster order flow, one-tap "Try it now" accounts)
         --public (share an https link through a free Cloudflare quick tunnel; needs cloudflared installed)
         --compact (v2.2: run validators 2-4 in one process; saves about 150 MB of memory)
         --online  (v2.2: for a public host such as Render: --compact, no browser, gateway on $PORT for everyone,
                    secret staff passwords from ADMIN_PASSWORD / BROKER_PASSWORD)
Saving (v2.2): set MONGO_URL (MongoDB, e.g. the Atlas free cluster) or PERSIST_DIR (a folder). Every transaction and a
snapshot of the gateway are saved, and the next start continues the same exchange. See DEPLOY.md.
"""
import argparse
import hashlib
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IS_WIN = os.name == "nt"
LOGS = ROOT / "logs"
VENV = ROOT / ".venv"
VPY = VENV / ("Scripts/python.exe" if IS_WIN else "bin/python")
PORTS = {8545: "Hardhat node", 9001: "edge node 1 (gateway)", 9002: "edge node 2", 9003: "edge node 3", 9004: "edge node 4"}
PERSIST = bool(os.getenv("MONGO_URL", "").strip() or os.getenv("PERSIST_DIR", "").strip())   # v2.2: save and restore
CHAIN_PORT = 8546 if PERSIST else 8545                     # with saving on, Hardhat sits behind the relay (edge/chain_relay.py)
if PERSIST:
    PORTS = {8545: "chain relay", 8546: "Hardhat node", **{k: v for k, v in PORTS.items() if k != 8545}}
NODES = (1, 2, 3, 4)
sys.path.insert(0, str(Path(__file__).resolve().parent / "edge"))
import peers  # noqa: E402  (standard library only)
try:
    REMOTE = peers.parse(os.getenv("VALIDATOR_URLS", ""))   # B-06b: validators that run on other computers
except ValueError as e:
    sys.exit(f"ERROR: {e}")
PORTS = {p: n for p, n in PORTS.items() if p - 9000 not in REMOTE}
NODE = None                                                # path of the node executable (set by check_tools)
procs = []


def say(msg=""):
    print(msg, flush=True)


def die(msg, code=1):
    say(f"\nERROR: {msg}")
    stop_all()
    sys.exit(code)


def port_busy(port):
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run_step(title, cmd, hint=None, **kw):
    say(f"==> {title}")
    r = subprocess.run([str(c) for c in cmd], cwd=kw.pop("cwd", ROOT), **kw)
    if r.returncode != 0:
        die(f"step failed: {title}\n       command: {' '.join(str(c) for c in cmd)}" + (f"\n       {hint}" if hint else ""))


def check_tools():
    global NODE
    node, npm, npx = shutil.which("node"), shutil.which("npm"), shutil.which("npx")
    NODE = node
    if not (node and npm and npx):
        die("Node.js was not found. Install Node 20 LTS from https://nodejs.org, then open a NEW terminal and try again.")
    ver = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major = int(ver.lstrip("v").split(".")[0]) if ver else 0
    if major < 18:
        die(f"Node {ver} is too old. Install Node 20 LTS.")
    if major > 22:
        say(f"WARNING: Node {ver} is newer than Hardhat 2 officially supports. If compile fails, install Node 20 LTS.")
    return npm, npx


OK_MIN, OK_MAX = (3, 10), (3, 13)   # versions with ready-made packages for every dependency


def probe(cmd):
    """Return (executable, (major, minor)) for an interpreter command, or None."""
    try:
        r = subprocess.run([str(c) for c in cmd] + ["-c", "import sys;print(sys.executable);print(sys.version_info[0], sys.version_info[1])"],
                           capture_output=True, text=True, timeout=30)
        lines = r.stdout.strip().splitlines()
        if r.returncode != 0 or len(lines) < 2:
            return None
        major, minor = lines[1].split()
        return lines[0], (int(major), int(minor))
    except Exception:
        return None


def compatible(ver):
    return ver is not None and OK_MIN <= ver <= OK_MAX


def find_python():
    cands = []
    if os.getenv("BLOCKEXDSE_PYTHON"):
        cands.append([os.getenv("BLOCKEXDSE_PYTHON")])
    cands.append([sys.executable])
    for v in ("3.12", "3.13", "3.11", "3.10"):
        if IS_WIN:
            cands.append(["py", f"-{v}"])
        elif shutil.which(f"python{v}"):
            cands.append([shutil.which(f"python{v}")])
    for c in cands:
        found = probe(c)
        if found and compatible(found[1]):
            return found
    return None


def setup_python():
    if VPY.exists():
        found = probe([VPY])
        if not (found and compatible(found[1])):
            say("==> Existing .venv was built with an unsupported Python; rebuilding it")
            shutil.rmtree(VENV, ignore_errors=True)
            if VPY.exists():
                die("Could not remove the old .venv folder. Close other windows using it, delete the .venv folder by hand, and run again.")
    if not VPY.exists():
        found = find_python()
        if not found:
            cur = sys.version.split()[0]
            die(f"No compatible Python found. BlockExDSE needs Python 3.10 to 3.13 (3.12 is recommended).\n"
                f"       The Python running this launcher is {cur}, which is outside that range: some required packages\n"
                f"       (web3, pydantic and others) have no ready-made installers for it.\n"
                f"       Fix: install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH').\n"
                f"       You can keep your newer Python installed. Then run this launcher again.")
        say(f"==> Using Python {found[1][0]}.{found[1][1]} ({found[0]})")
        run_step("Creating Python virtual environment", [found[0], "-m", "venv", VENV])
        if not VPY.exists():
            die("Could not create the virtual environment. On Ubuntu/Debian run: sudo apt install python3-venv")
    req = ROOT / "edge" / "requirements.txt"
    stamp = VENV / ".deps-hash"
    digest = hashlib.sha256(req.read_bytes()).hexdigest()
    if not stamp.exists() or stamp.read_text() != digest:
        run_step("Installing Python packages (first run only, 1-3 minutes)",
                 [VPY, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary", "-q", "-r", req],
                 hint="Package install failed. If you see 'Microsoft Visual C++ 14.0 or greater is required', your Python is too new\n"
                      "       or too old for ready-made packages. Install Python 3.12, delete the .venv folder, and run again.")
        # Optional speed-up: coincurve (libsecp256k1) makes signing and signature checks about seven times faster than the
        # pure-Python fallback. Installed only if a ready-made package exists for this computer; a failure here is harmless.
        try:
            subprocess.run([str(VPY), "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:", "-q", "coincurve"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        except Exception:
            pass
        stamp.write_text(digest)


def spawn(name, cmd, cwd, env_extra=None):
    LOGS.mkdir(exist_ok=True)
    log = open(LOGS / f"{name}.log", "w", encoding="utf-8")
    base = {k: v for k, v in os.environ.items() if k not in ("PORT", "NODE_ID", "RESTORE", "HOST")}   # each child gets its own
    env = {**base, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "MALLOC_ARENA_MAX": "2", **(env_extra or {})}
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WIN else {"start_new_session": True}
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, **kw)
    p.name = name
    procs.append(p)
    return p


def kill_tree(p, grace=4):
    if p.poll() is not None:
        return
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
        else:
            os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            try:
                p.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except Exception:
        pass


def stop_all():
    # v2.2: the gateway stops first, so its last save happens while the validators and the chain are still running
    for p in [x for x in procs if x.name == "edge1"]:
        kill_tree(p, grace=30 if PERSIST else 4)
    for p in reversed(procs):
        kill_tree(p)
    procs.clear()


RPC_URL = os.getenv("RPC_URL", "http://127.0.0.1:8545")
SIGNED = bool(os.getenv("CHAIN_PRIVATE_KEY", "").strip())    # use an existing EVM chain instead of the built-in local node


def rpc_ready():
    try:
        req = urllib.request.Request(RPC_URL, data=b'{"jsonrpc":"2.0","method":"eth_chainId","id":1}',
                                     headers={"Content-Type": "application/json"})
        return b"result" in urllib.request.urlopen(req, timeout=2).read()
    except Exception:
        return False


def http_ok(url):
    try:
        return urllib.request.urlopen(url, timeout=2).status == 200
    except Exception:
        return False


def wait_for(label, test, seconds, proc=None):
    say(f"==> Waiting for {label}", )
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return
        if proc is not None and proc.poll() is not None:
            die(f"{label} stopped unexpectedly. See logs/{proc.name}.log")
        time.sleep(0.5)
    die(f"{label} did not become ready in {seconds}s. See the logs folder.")


def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("10.255.255.255", 1))
            return sk.getsockname()[0]
    except Exception:
        return "YOUR-PC-IP"


def start_tunnel():
    """Free Cloudflare quick tunnel: an https address for the gateway, no account needed. Returns the URL or None."""
    exe = shutil.which("cloudflared") or shutil.which("cloudflared.exe")
    if not exe:
        say("==> --public: cloudflared is not installed, so no public link. Install it, then run again:")
        say("      Windows: winget install --id Cloudflare.cloudflared    macOS: brew install cloudflared")
        say("      Linux  : see https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/")
        return None
    p = spawn("tunnel", [exe, "tunnel", "--no-autoupdate", "--url", "http://localhost:9001"], ROOT)
    say("==> Opening a public https link (Cloudflare quick tunnel)")
    end = time.time() + 40
    while time.time() < end:
        time.sleep(1)
        try:
            txt = (LOGS / "tunnel.log").read_text(encoding="utf-8", errors="ignore")
        except Exception:
            txt = ""
        for word in txt.replace("|", " ").split():
            if word.startswith("https://") and word.rstrip("/").endswith(".trycloudflare.com"):
                url = word.rstrip("/")
                (LOGS / "public_url.txt").write_text(url, encoding="utf-8")
                return url
        if p.poll() is not None:
            break
    say("==> The tunnel did not start (see logs/tunnel.log). Continuing without a public link.")
    return None


def rpc_call(url, method, params=None, timeout=3):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read())


def saved_state():
    """v2.2: what the database holds (None when nothing is saved yet)."""
    r = subprocess.run([str(VPY), str(ROOT / "edge" / "persist.py"), "info"], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        die("Cannot reach the database set in MONGO_URL / PERSIST_DIR:\n       " + (r.stderr.strip().splitlines() or ["?"])[-1])
    info = json.loads(r.stdout.strip().splitlines()[-1])
    snap = info.get("snapshot")
    if not snap or not snap.get("deployment") or not snap.get("genesis_ts"):
        if info.get("events") or snap:                     # leftovers of a run that never finished its first save
            run_step("Keeping unfinished earlier data aside", [VPY, ROOT / "edge" / "persist.py", "archive"])
        return None
    return snap


def wait_ok(label, test, seconds, proc=None, progress=None):
    """Like wait_for, but returns False instead of stopping the launcher."""
    say(f"==> Waiting for {label}")
    end, last = time.time() + seconds, 0
    while time.time() < end:
        if test():
            return True
        if proc is not None and proc.poll() is not None:
            say(f"    {label}: {proc.name} stopped (see logs/{proc.name}.log)")
            return False
        if progress and time.time() - last > 15:
            last = time.time()
            msg = progress()
            if msg:
                say("    " + msg)
        time.sleep(0.5)
    say(f"    {label}: not ready after {seconds} s")
    return False


def start_core(a, hh_node, snap, extra, gw_port, gw_host):
    """Chain (+ relay and replay when saving), contracts, edge nodes. Returns False if anything fails to come up."""
    chain_env = {"HH_INITIAL_DATE": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(snap["genesis_ts"]))} if snap else {}
    if SIGNED:
        say(f"==> Using the existing chain at {RPC_URL} (signed transactions; use a TEST network only)")
        chain = None
    else:
        chain = spawn("hardhat", hh_node, ROOT, chain_env)
    chain_url = RPC_URL if SIGNED else f"http://127.0.0.1:{CHAIN_PORT}"
    if not wait_ok("the blockchain node", lambda: _rpc_ok(chain_url), 90, chain):
        return False
    if PERSIST:
        relay = spawn("relay", [VPY, "chain_relay.py"], ROOT / "edge", {"RELAY_REPLAY": str(snap["events"]) if snap else "0"})

        def relay_ready():
            try:
                return rpc_call(RPC_URL, "relay_status")["result"]["ready"]
            except Exception:
                return False

        def relay_progress():
            try:
                done, total = rpc_call(RPC_URL, "relay_status")["result"]["replay"]
                return f"rebuilding the chain: {done} of {total} transactions" if total else None
            except Exception:
                return None
        if not wait_ok("the chain relay" + (" (replaying saved transactions)" if snap else ""), relay_ready,
                       int(os.getenv("RESTORE_TIMEOUT", "1800")), relay, relay_progress):
            return False
    if snap:
        (ROOT / "deployment.json").write_text(json.dumps(snap["deployment"], indent=2), encoding="utf-8")
        say("==> Contracts restored (no new deployment)")
    elif REMOTE and not a.deploy_only:
        # the other computers already hold a copy of deployment.json, so it must not change now
        if not contracts_on_chain():
            die("deployment.json does not match the chain. Run: python run.py --deploy-only\n"
                "       then copy deployment.json to the validator computers and start them.")
        say("==> Using the deployed contracts (validators are on other computers)")
    else:
        run_step("Deploying the contract and registering demo traders", [VPY, ROOT / "edge" / "deploy.py"])

    if a.deploy_only:
        return True
    (LOGS / "public_url.txt").unlink(missing_ok=True) if LOGS.exists() else None
    gw_env = {"NODE_ID": "1", "PORT": str(gw_port), "HOST": gw_host, **extra, **({"RESTORE": "1"} if snap else {})}
    gw = spawn("edge1", [VPY, "edge_node.py"], ROOT / "edge", gw_env)
    vals = []
    local = [i for i in NODES[1:] if i not in REMOTE]
    urls = {i: REMOTE.get(i, f"http://127.0.0.1:{9000 + i}") for i in NODES[1:]}
    if a.compact and local:
        vals.append(spawn("validators", [VPY, "validators.py"] + [str(i) for i in local], ROOT / "edge", extra))
    else:
        for i in local:
            vals.append(spawn(f"edge{i}", [VPY, "edge_node.py"], ROOT / "edge", {"NODE_ID": str(i), "PORT": str(9000 + i), **extra}))
    if REMOTE:
        say("==> Validators on other computers: " + ", ".join(f"{i} at {u}" for i, u in sorted(REMOTE.items())))
    if not wait_ok("edge nodes", lambda: all(http_ok(f"{u}/health") for u in urls.values()), 120,
                   vals[0] if len(vals) == 1 else None):
        return False
    return wait_ok("the gateway API", lambda: http_ok(f"http://127.0.0.1:{gw_port}/api/info"), 180, gw)


def contracts_on_chain():
    try:
        dep = json.loads((ROOT / "deployment.json").read_text(encoding="utf-8"))
        return all(rpc_call(RPC_URL, "eth_getCode", [a, "latest"])["result"] != "0x" for a in dep["contracts"].values())
    except Exception:
        return False


def _rpc_ok(url):
    try:
        return "result" in rpc_call(url, "eth_chainId", timeout=2)
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--deploy-only", action="store_true",
                    help="B-06b: deploy the contracts, write deployment.json and stop (needs CHAIN_PRIVATE_KEY)")
    ap.add_argument("--no-compile", action="store_true")
    ap.add_argument("--block-time", type=int, default=0, help="mine one block every N ms (benchmark realism); 0 = instant")
    ap.add_argument("--lan", action="store_true", help="let phones on the same Wi-Fi open the dashboard (demo use only)")
    ap.add_argument("--demo-delay", type=float, default=None, help="seconds of visual pause between stages (default 0.35)")
    ap.add_argument("--auction", type=int, default=0, metavar="SECONDS",
                    help="batch auction every N seconds instead of continuous matching (new exchanges only)")
    ap.add_argument("--demo", action="store_true", help="poster day: market simulator on, faster flow, quick-start accounts")
    ap.add_argument("--public", action="store_true", help="open a free https link with cloudflared (anyone with the link can use the demo)")
    ap.add_argument("--compact", action="store_true", help="run validators 2-4 in one process (saves memory)")
    ap.add_argument("--online", action="store_true", help="public host mode (Render and similar): see the top of this file")
    a = ap.parse_args()
    
    if a.online:
        a.no_browser = a.compact = True

    if a.online and len(os.getenv("KEY_SECRET", "")) < 32:
        die("Online mode needs KEY_SECRET: a random secret of at least 32 characters, set on the host.")

    if a.block_time:
        os.environ["BLOCK_TIME_MS"] = str(a.block_time)
    if a.auction:
        os.environ["AUCTION_SECONDS"] = str(a.auction)

    say("BlockExDSE launcher\n")
    npm, npx = check_tools()

    busy = [f"{p} ({n})" for p, n in PORTS.items() if port_busy(p) and not (SIGNED and p == 8545)]
    if busy:
        die("These ports are already in use: " + ", ".join(busy) +
            "\n       A previous run is probably still open. Close that window, or stop it:"
            "\n         Windows: run  stop_all.bat" + "\n         Linux  : fuser -k 8545/tcp 9001/tcp 9002/tcp 9003/tcp 9004/tcp")

    hh_cfg = os.getenv("HARDHAT_CONFIG")  # testing hook
    hh = [npx, "hardhat"] + (["--config", hh_cfg] if hh_cfg else [])
    # v2.2: start the chain with node directly (the npm wrapper alone costs about 65 MB of memory)
    cli = ROOT / "node_modules" / "hardhat" / "internal" / "cli" / "cli.js"

    if not (ROOT / "node_modules" / "hardhat").exists():
        run_step("Installing Hardhat (first run only)", [npm, "install", "--no-audit", "--no-fund"])
    setup_python()
    if not (a.no_compile or os.getenv("SKIP_COMPILE")):
        run_step("Compiling the Solidity contract", hh + ["compile"])
    hh_node = ([NODE, cli] + (["--config", hh_cfg] if hh_cfg else []) if cli.exists() else hh) + ["node", "--port", str(CHAIN_PORT)]

    extra = {} if a.demo_delay is None else {"DEMO_DELAY": str(a.demo_delay)}
    if a.demo:
        extra.update(DEMO_SIM="DSE", SIM_EVERY="0.8", QUICKSTART="1")
    if a.online:
               extra.update(ONLINE="1", QUICKSTART=os.getenv("QUICKSTART", "1"),
                     NODE_TOKEN=os.getenv("NODE_TOKEN") or secrets.token_hex(32))
    gw_port = int(os.getenv("PORT", "9001")) if a.online else 9001
    gw_host = "0.0.0.0" if (a.lan or a.online) else "127.0.0.1"     # only the gateway is exposed; validators stay local

    if PERSIST and SIGNED:
        die("Saving (MONGO_URL / PERSIST_DIR) works with the built-in local chain only. Unset CHAIN_PRIVATE_KEY or the saving variables.")
    if (REMOTE or a.deploy_only) and not SIGNED:
        die("Validators on other computers need a shared chain: set RPC_URL and CHAIN_PRIVATE_KEY (see README).")
    if REMOTE or a.deploy_only:                # demo keys are public, and these validators listen on the network
        for name in ("NODE_TOKEN", "KEY_SECRET"):
            if len(os.getenv(name, "")) < 32:
                die(f"Set {name} (32 characters or more), the same on every computer.")
    snap = None
    if PERSIST:
        snap = saved_state()
        if snap is None:
            say("==> Saving is on, but nothing is saved yet: starting a new exchange")
        else:
            say(f"==> Restoring the saved exchange: {snap.get('users', '?')} accounts, {snap.get('orders', '?')} orders, "
                f"{snap['events']} chain transactions (saved {time.strftime('%Y-%m-%d %H:%M', time.localtime(snap['saved_at'] / 1000))})")
    ok = start_core(a, hh_node, snap, extra, gw_port, gw_host)
    if not ok and snap is not None:
        say("==> The saved exchange could not be restored (see logs/relay.log and logs/edge1.log).")
        say("    It is kept aside in the database (collections named old_...) and a new exchange starts now.")
        stop_all()
        run_step("Keeping the old data aside", [VPY, ROOT / "edge" / "persist.py", "archive"])
        ok = start_core(a, hh_node, None, extra, gw_port, gw_host)
    if not ok:
        die("BlockExDSE did not start. See the logs folder.")
    if a.deploy_only:
        say("==> Contracts deployed. Copy deployment.json to each validator computer, then start the validators.")
        stop_all()
        return

    public = start_tunnel() if a.public else None
    if a.lan and not public:
        LOGS.mkdir(exist_ok=True)
        (LOGS / "public_url.txt").write_text(f"http://{lan_ip()}:9001", encoding="utf-8")

    say("\n" + "=" * 58)
    say("  BlockExDSE is running")
    say(f"  Dashboard : http://localhost:{gw_port}")
    say(f"  Edge nodes: 9001 (gateway)  9002  9003  9004   |  Chain RPC: {RPC_URL}")
    if a.lan:
        say(f"  On a phone (same Wi-Fi): http://{lan_ip()}:9001   (allow the firewall prompt; demo use only)")
    if public:
        say(f"  PUBLIC LINK: {public}   (share it or open {public}/#board for the big screen with its QR code)")
    if a.demo:
        say("  Demo mode : market simulator on, \"Try it now\" quick-start accounts on")
    say("  Logs      : " + str(LOGS))
    say("  Press Ctrl+C in this window to stop everything")
    say("=" * 58)
    if PERSIST:
        say(f"  Saving    : on ({'MongoDB' if os.getenv('MONGO_URL', '').strip() else os.getenv('PERSIST_DIR')}); the next start continues this exchange")
    if not a.no_browser:
        webbrowser.open(f"http://localhost:{gw_port}")

    try:
        while True:
            time.sleep(1)
            for p in procs:
                if p.poll() is not None:
                    say(f"\n{p.name} stopped unexpectedly (see logs/{p.name}.log). Shutting down.")
                    return
    except KeyboardInterrupt:
        pass


def _graceful(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    # make Ctrl+C, terminal close and "kill" all shut the whole stack down cleanly
    for _name in ("SIGINT", "SIGTERM", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, _name):
            signal.signal(getattr(signal, _name), _graceful)
    try:
        main()
    finally:
        say("\nStopping...")
        stop_all()

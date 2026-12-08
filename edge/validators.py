"""Run several edge validators in ONE process (v2.2, for small hosts such as a 512 MB free web service).

    python validators.py 2 3 4

Each validator gets its own copy of edge_node.py (its own key, port, counters and fault switch), exactly as if it ran
alone, but the Python runtime and the libraries (FastAPI, web3) are loaded once, which saves about 150 MB. The default
launcher still starts one process per validator; run.py --compact (and --online) uses this file instead.
"""
import asyncio
import contextlib
import importlib.util
import os
import signal
import sys
from pathlib import Path

import uvicorn

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def load_node(node_id: int):
    os.environ["NODE_ID"] = str(node_id)
    os.environ["PORT"] = str(9000 + node_id)
    spec = importlib.util.spec_from_file_location(f"edge_node_{node_id}", HERE / "edge_node.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if mod.IS_LEADER:
        raise SystemExit("validators.py runs validators only; start the gateway (node 1) with edge_node.py")
    return mod


class Quiet(uvicorn.Server):
    @contextlib.contextmanager
    def capture_signals(self):                  # one signal handler for all the servers, installed below
        yield


async def main(ids):
    servers = []
    for i in ids:
        mod = load_node(i)
        servers.append(Quiet(uvicorn.Config(mod.app, host="127.0.0.1", port=mod.PORT, log_level="warning")))
        print(f"[validators] node {i} ready on port {mod.PORT}", flush=True)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, lambda: [setattr(s, "should_exit", True) for s in servers])
        except (NotImplementedError, RuntimeError):     # Windows
            pass
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    asyncio.run(main([int(a) for a in sys.argv[1:]] or [2, 3, 4]))

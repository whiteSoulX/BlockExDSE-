"""Optional persistence, so BlockExDSE can run online and survive restarts (v2.2).

Choose a backend with an environment variable:
  MONGO_URL=mongodb+srv://...   MongoDB (the MongoDB Atlas free cluster is enough)
  PERSIST_DIR=/some/folder      a local folder (tests, laptops)
  neither                       nothing is saved: the same behaviour as v2.1

What is saved:
  chain_events    every transaction sent to the local chain, with the block timestamp it was given; replaying them in order
                  rebuilds the identical chain (same blocks, same transaction hashes, same balances)
  snapshot        the gateway's state (accounts, sessions, orders, order books, trade records, wallet history...) together
                  with the number of chain events it matches, so the two always fit together
  orders, trade_records   a readable copy of every order and every off-chain trade record (each trade record is also
                  anchored on-chain by its SHA-256 hash), for people who want to look at the data in the database

Command line (used by run.py):
  python persist.py info      prints what is saved, as JSON
  python persist.py archive   moves everything saved aside (the next start is a fresh exchange)
"""
import gzip
import json
import os
import sys
import time
from pathlib import Path

CHUNK = 4 * 1024 * 1024          # snapshot pieces stay well under MongoDB's 16 MB document limit


def backend_name():
    if os.getenv("MONGO_URL", "").strip():
        return "mongodb"
    if os.getenv("PERSIST_DIR", "").strip():
        return "folder"
    return None


def open_store():
    """The configured store, or None when persistence is off."""
    kind = backend_name()
    if kind == "mongodb":
        return MongoStore(os.environ["MONGO_URL"].strip())
    if kind == "folder":
        return DirStore(Path(os.environ["PERSIST_DIR"].strip()))
    return None


class MongoStore:
    kind = "mongodb"

    def __init__(self, url):
        from pymongo import MongoClient
        self.client = MongoClient(url, serverSelectionTimeoutMS=15000, connectTimeoutMS=15000, retryWrites=True,
                                  appname="blockexdse")
        self.client.admin.command("ping")
        db = self.client.get_default_database(default="blockexdse")
        self.db = db
        self.events, self.meta, self.blobs = db["chain_events"], db["meta"], db["snapshot_chunks"]

    # chain events: {"_id": sequence number, "m": method, "p": params, "ts": block timestamp, "b": block, "h": tx hash}
    def add_event(self, ev):
        self.events.insert_one(ev)

    def iter_events(self, upto):
        return self.events.find({"_id": {"$lt": upto}}).sort("_id", 1).batch_size(500)

    def count_events(self):
        return self.events.estimated_document_count()

    def drop_events_from(self, i):
        self.events.delete_many({"_id": {"$gte": i}})

    def get(self, key):
        d = self.meta.find_one({"_id": key})
        return None if d is None else d.get("v")

    def put(self, key, value):
        self.meta.replace_one({"_id": key}, {"_id": key, "v": value}, upsert=True)

    def put_blob(self, name, data):
        from bson import Binary
        parts = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
        for k, p in enumerate(parts):
            self.blobs.replace_one({"_id": f"{name}:{k}"}, {"_id": f"{name}:{k}", "d": Binary(p)}, upsert=True)
        return len(parts)

    def get_blob(self, name, n):
        out = []
        for k in range(n):
            d = self.blobs.find_one({"_id": f"{name}:{k}"})
            if d is None:
                raise RuntimeError(f"snapshot piece {name}:{k} is missing")
            out.append(bytes(d["d"]))
        return b"".join(out)

    def drop_blob(self, name):
        self.blobs.delete_many({"_id": {"$regex": f"^{name}:"}})

    def upsert_many(self, collection, docs):
        from pymongo import ReplaceOne
        if docs:
            self.db[collection].bulk_write([ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs], ordered=False)

    def archive(self, tag):
        """Rename the saved collections aside (nothing is deleted)."""
        for name in ("chain_events", "meta", "snapshot_chunks", "orders", "trade_records"):
            if name in self.db.list_collection_names():
                self.db[name].rename(f"old_{tag}_{name}")


class DirStore:
    kind = "folder"

    def __init__(self, path: Path):
        self.path = path
        path.mkdir(parents=True, exist_ok=True)
        self.ev_file = path / "chain_events.jsonl"

    def add_event(self, ev):
        with open(self.ev_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, separators=(",", ":")) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _all_events(self):
        if not self.ev_file.exists():
            return []
        return [json.loads(line) for line in self.ev_file.read_text(encoding="utf-8").splitlines() if line.strip()]

    def iter_events(self, upto):
        return [e for e in self._all_events() if e["_id"] < upto]

    def count_events(self):
        return len(self._all_events())

    def drop_events_from(self, i):
        keep = [e for e in self._all_events() if e["_id"] < i]
        self.ev_file.write_text("".join(json.dumps(e, separators=(",", ":")) + "\n" for e in keep), encoding="utf-8")

    def _meta_file(self):
        return self.path / "meta.json"

    def get(self, key):
        f = self._meta_file()
        return json.loads(f.read_text(encoding="utf-8")).get(key) if f.exists() else None

    def put(self, key, value):
        f = self._meta_file()
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        d[key] = value
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(f)

    def put_blob(self, name, data):
        tmp = self.path / f"{name}.bin.tmp"
        tmp.write_bytes(data)
        tmp.replace(self.path / f"{name}.bin")
        return 1

    def get_blob(self, name, n):
        return (self.path / f"{name}.bin").read_bytes()

    def drop_blob(self, name):
        (self.path / f"{name}.bin").unlink(missing_ok=True)

    def upsert_many(self, collection, docs):
        if not docs:
            return
        f = self.path / f"{collection}.json"
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        for doc in docs:
            d[str(doc["_id"])] = doc
        f.write_text(json.dumps(d), encoding="utf-8")

    def archive(self, tag):
        old = self.path / f"old_{tag}"
        old.mkdir(exist_ok=True)
        for f in list(self.path.iterdir()):
            if f.is_file():
                f.replace(old / f.name)


# ───────────────────────── snapshots ─────────────────────────
def save_snapshot(store, state_json: bytes, events: int, info: dict):
    """Write the gateway state (JSON bytes), then switch the pointer to it, then drop the previous one, so a crash never
    leaves half a snapshot. Returns the compressed size."""
    data = gzip.compress(state_json, 6)
    prev = store.get("snapshot")
    name = f"s{int(time.time() * 1000)}"
    n = store.put_blob(name, data)
    store.put("snapshot", {"name": name, "chunks": n, "events": int(events), "bytes": len(data),
                           "saved_at": int(time.time() * 1000), **info})
    if prev and prev.get("name") != name:
        try:
            store.drop_blob(prev["name"])
        except Exception:
            pass
    return len(data)


def load_snapshot(store):
    meta = store.get("snapshot")
    if not meta:
        return None, None
    data = store.get_blob(meta["name"], meta["chunks"])
    return meta, json.loads(gzip.decompress(data).decode("utf-8"))


def _json_default(o):
    if isinstance(o, (bytes, bytearray)):
        return "0x" + bytes(o).hex()
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    if hasattr(o, "__iter__"):            # deque and similar
        return list(o)
    raise TypeError(f"cannot save {type(o).__name__}")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "info"
    store = open_store()
    if cmd == "info":
        if store is None:
            print(json.dumps({"enabled": False}))
            return
        snap = store.get("snapshot")
        print(json.dumps({"enabled": True, "backend": store.kind, "snapshot": snap, "events": store.count_events()}))
    elif cmd == "archive":
        if store is not None:
            tag = time.strftime("%Y%m%d_%H%M%S")
            store.archive(tag)
            print(json.dumps({"archived": tag}))
    else:
        sys.exit(f"unknown command {cmd}")


if __name__ == "__main__":
    main(sys.argv)

"""B-16: a resting order can be changed; if the change is refused, the old order stays. Start the system first."""
from _client import KEYS, S, Checker, call, cancel, login, market_info, quiet_ticker, sign_order, submit, wait_order, wallet_of

check = Checker()
alice, bob = login("alice@blockexdse.demo"), login("bob@blockexdse.demo")
name = quiet_ticker()
tk = market_info("DSE")["tickers"][name]
lo = tk["lo"] / 100                      # taka


def get(oid):
    return call(f"/api/orders/{oid}", token=alice)[1]


def change(old, qty, price, token=alice, side="SELL"):
    o = sign_order(KEYS[token], "DSE", wallet_of(token), name, side, qty, round(price * 100))
    dom = bytes.fromhex(market_info("DSE")["domain"][2:])
    body = {k: o[k] for k in ("market", "ticker", "qty", "price", "side", "otype", "expiry", "sig")}
    body |= {"nonce": str(o["nonce"]), "cancel_sig": S.hx(S.sign(KEYS[token], S.cancel_digest(dom, old["chain_id"])))}
    s, j = call(f"/api/orders/{old['id']}/replace", body, token=token)
    return (s, wait_order(token, j["id"])) if s == 200 else (s, j)


first = submit(alice, name, "SELL", 2, lo + 1)
check("alice's sell order rests on the book", first["status"] == "open", first.get("status"))
s, _ = change(first, 2, lo, token=bob)
check("another investor cannot change it", s == 404, s)
s, _ = change(first, 2, lo, side="BUY")
check("the side cannot be changed", s == 400, s)
s, bad = change(first, 10 ** 6, lo + 1)
check("a change that breaks a rule is refused", bad["status"] == "rejected", bad.get("error"))
check("and the old order is still open", get(first["id"])["status"] == "open")
s, second = change(first, 3, lo)
check("the order is changed", s == 200 and second["status"] == "open" and second["price"] == round(lo * 100) and second["qty"] == 3, second.get("error"))
old = get(first["id"])
check("the old order is cancelled", old["status"] == "cancelled" and old.get("replaced_by") == second["id"], old.get("status"))
buy = submit(bob, name, "BUY", 3, lo)
check("the new order trades at the new price", buy["status"] == "settled" and buy["trades"][0]["price"] == round(lo * 100), buy.get("status"))
if buy["status"] == "open":
    cancel(bob, buy["id"])
s, rep = call("/api/audit/DSE", token=alice)
check("the audit passes", s == 200 and rep["ok"], rep.get("problems"))
check.finish()

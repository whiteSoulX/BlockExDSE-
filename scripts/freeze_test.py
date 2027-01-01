"""B-15: staff can freeze an account; it cannot trade until it is unfrozen. Start the system first."""
from _client import Checker, call, cancel, login, quiet_ticker, submit, wallet_of

check = Checker()
alice, bob = login("alice@blockexdse.demo"), login("bob@blockexdse.demo")
broker = login("broker@blockexdse.demo", "Broker@123")
tk = quiet_ticker()
price = call("/api/info")[1]["markets"]["DSE"]["tickers"][tk]["lo"] / 100       # taka
freeze = lambda token, on: call("/api/admin/freeze", {"address": wallet_of(alice), "frozen": on}, token=token)


def alice_row():
    return next(r for r in call("/api/balances?market=DSE", token=broker)[1] if r["address"] == wallet_of(alice))


s, _ = freeze(bob, True)
check("an investor cannot freeze an account", s == 403, s)
sell = submit(alice, tk, "SELL", 1, price)
check("alice's sell order rests on the book", sell["status"] == "open", sell.get("status"))
try:
    s, j = freeze(broker, True)
    check("the broker freezes alice", s == 200 and j["frozen"], j)
    check("the accounts list shows her as frozen", alice_row()["frozen"])
    new = submit(alice, tk, "SELL", 1, price)
    check("her new order is refused", new["status"] == "rejected" and "frozen" in (new.get("error") or ""), new.get("error"))
    buy = submit(bob, tk, "BUY", 1, price)
    check("her resting order is not matched", buy["status"] == "open" and not buy["trades"], buy.get("status"))
    if buy["status"] == "open":
        cancel(bob, buy["id"])
finally:
    s, j = freeze(broker, False)
check("the broker unfreezes alice", s == 200 and not alice_row()["frozen"], j)
buy = submit(bob, tk, "BUY", 1, price)
check("her order matches again", buy["status"] == "settled", buy.get("status"))
s, rep = call("/api/audit/DSE", token=broker)
check("the audit passes", s == 200 and rep["ok"], rep.get("problems"))
check.finish()

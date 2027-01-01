"""B-03: an expired order is never matched; it is removed and its shares are returned. Start the system first."""
import time

from _client import Checker, call, cancel, login, quiet_ticker, submit

check = Checker()
alice, bob = login("alice@blockexdse.demo"), login("bob@blockexdse.demo")
tk = quiet_ticker()
price = call("/api/info")[1]["markets"]["DSE"]["tickers"][tk]["lo"] / 100     # taka

sell = submit(alice, tk, "SELL", 2, price, ttl=5)
check("a short-lived sell order rests on the book", sell["status"] == "open", sell.get("status"))
time.sleep(8)
buy = submit(bob, tk, "BUY", 2, price)
check("a buy order does not match the expired order", buy["status"] == "open" and not buy["trades"], buy.get("status"))
_, old = call(f"/api/orders/{sell['id']}", token=alice)
check("the expired order is cancelled and its shares are released",
      old["status"] == "cancelled" and old.get("cancelled_qty") == 2, old.get("status"))

sell2 = submit(alice, tk, "SELL", 2, price)
check("a live order still matches", sell2["status"] == "settled", sell2.get("status"))
s, rep = call("/api/audit/DSE", token=alice)
check("the audit passes", s == 200 and rep["ok"], rep.get("problems"))
if buy["status"] == "open" and sell2["status"] != "settled":
    cancel(bob, buy["id"])
check.finish()
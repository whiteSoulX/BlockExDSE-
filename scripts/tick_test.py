"""B-14c: DSE prices move in steps of Tk 0.10. Start the system first."""
from _client import Checker, call, cancel, login, market_info, submit

check = Checker()
alice, bob = login("alice@blockexdse.demo"), login("bob@blockexdse.demo")
info = market_info("DSE")
quiet = call("/api/market/DSE")[1]["tickers"]
ticker = next(t for t in reversed(list(info["tickers"])) if not quiet[t]["bids"] and not quiet[t]["asks"])
cfg = info["tickers"][ticker]
tick = info["tick"]
check("the step is 10 poisha and the band edges are on it", tick == 10 and all(v["lo"] % 10 == v["hi"] % 10 == 0 for v in info["tickers"].values()))
price = (cfg["ref"] + tick) / 100                       # reference + Tk 0.10
bad = submit(alice, ticker, "SELL", 1, price + 0.05)
check("a price between two steps is refused", bad["status"] == "rejected" and "multiple" in bad.get("error", ""), bad.get("error"))
sell = submit(alice, ticker, "SELL", 1, price)
check("a price with 10 poisha is accepted", sell["status"] == "open", sell.get("status"))
buy = submit(bob, ticker, "BUY", 1, price)
t = buy["trades"][0] if buy.get("trades") else {}
check("it trades at exactly that price", t.get("price") == cfg["ref"] + tick, t.get("price"))
s, rep = call("/api/audit/DSE", token=alice)
check("the audit passes", s == 200 and rep["ok"], rep.get("problems"))
check.finish()

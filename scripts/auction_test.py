"""B-08: batch auction. Start the system with it first:  python run.py --auction 5 --demo-delay 0"""
import time

from _client import Checker, call, cancel, login, market_info, submit, wait_order

check = Checker()
alice, bob, carol = (login(f"{n}@blockexdse.demo") for n in ("alice", "bob", "carol"))
info = market_info("DSE")
secs = info.get("auction_seconds", 0)
if not secs:
    raise SystemExit("This system matches continuously. Start it with: python run.py --auction 5")
quiet = call("/api/market/DSE")[1]["tickers"]
ticker = next(t for t in reversed(list(info["tickers"])) if not quiet[t]["bids"] and not quiet[t]["asks"])
ref, tick = info["tickers"][ticker]["ref"], info["tick"]


def price(steps):
    return (ref + steps * tick) / 100


def done(token, order):
    return wait_order(token, order["id"], done=("settled", "cancelled", "part_filled", "rejected"))


# The first order of a quiet stock is auctioned at once; what follows waits together for the next auction.
primer = submit(carol, ticker, "SELL", 1, price(3))
time.sleep(1)
s1 = submit(bob, ticker, "SELL", 2, price(1))
s2 = submit(carol, ticker, "SELL", 2, price(-1))
buy = submit(alice, ticker, "BUY", 4, price(2))
check("orders wait for the auction", buy["status"] == "open" and not buy["trades"], buy.get("status"))
s1, s2, buy = done(bob, s1), done(carol, s2), done(alice, buy)
check("all three orders are filled", [x["status"] for x in (s1, s2, buy)] == ["settled"] * 3)
trades = buy.get("trades", [])
check("both trades have one price", len(trades) == 2 and len({t["price"] for t in trades}) == 1, [t["price"] for t in trades])
check("both settled in one transaction", len({t["tx"] for t in trades}) == 1)
s, _ = cancel(carol, primer["id"])
check("a waiting order can be cancelled", s == 200, s)
market = submit(alice, ticker, "BUY", 3, None, otype="MARKET")
market = done(alice, market)
check("a market order with nothing to meet is cancelled after its auction", market["status"] == "cancelled", market.get("status"))
s, rep = call("/api/audit/DSE", token=alice)
names = [c["name"] for c in rep.get("checks", [])]
check("the audit recomputes the auctions and passes", s == 200 and rep["ok"] and any("auction" in n for n in names),
      rep.get("problems"))
check.finish()

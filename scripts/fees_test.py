"""B-14: buyer and seller each pay the commission, and it is accounted for. Start the system first."""
from _client import Checker, call, cancel, login, market_info, submit, wallet_of

check = Checker()
alice, bob = login("alice@blockexdse.demo"), login("bob@blockexdse.demo")
broker = login("broker@blockexdse.demo", "Broker@123")
info = market_info("DSE")
bps = info["fee_bps"]
quiet = call("/api/market/DSE")[1]["tickers"]
ticker = next(t for t in reversed(list(info["tickers"])) if not quiet[t]["bids"] and not quiet[t]["asks"])
price = info["tickers"][ticker]["lo"]
qty = 1_000_000 // price + 1            # at least Tk 10,000
value = qty * price                      # in poisha, like the balances
price /= 100                             # taka, as orders are typed
fee = value * bps // 10000


def cash(token):
    row = next(r for r in call("/api/balances?market=DSE", token=broker)[1] if r["address"] == wallet_of(token))
    return row["cash"], row["locked_cash"]


before = cash(bob)
resting = submit(bob, ticker, "BUY", qty, price)
check("a buy order locks the value and the commission",
      cash(bob) == (before[0] - value - fee, before[1] + value + fee), (bps, value, fee))
cancel(bob, resting["id"])
check("cancelling returns all of it", cash(bob) == before)
a0, b0 = cash(alice), cash(bob)
submit(alice, ticker, "SELL", qty, price)
buy = submit(bob, ticker, "BUY", qty, price)
check("the orders trade", buy["status"] == "settled", buy.get("status"))
check("the buyer pays the value plus commission", cash(bob) == (b0[0] - value - fee, b0[1]))
check("the seller receives the value less commission", cash(alice) == (a0[0] + value - fee, a0[1]))
s, rep = call("/api/audit/DSE", token=broker)
check("the audit passes", s == 200 and rep["ok"], rep.get("problems"))
check.finish()

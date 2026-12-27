"""B-05: small orders that add up to a risky value need 4 approvals. Start the system first."""
from _client import Checker, call, cancel, login, submit

check = Checker()
carol = login("carol@blockexdse.demo")
ref = call("/api/info")[1]["markets"]["DSE"]["tickers"]["BATBC"]["ref"] / 100   # taka

orders = [submit(carol, "BATBC", "BUY", 700, ref) for _ in range(2)]
need = [(o.get("risk") or {}).get("required") for o in orders]
check("the first order is routine", need[0] == 3, f"needs {need[0]}")
check("the second needs 4 approvals because of the total", need[1] == 4, f"needs {need[1]}")
check("both orders were accepted by the contract", all(o["status"] in ("open", "partial", "settled") for o in orders),
      str([o["status"] for o in orders]))
s, rep = call("/api/audit/DSE", token=carol)
check("the audit passes", s == 200 and rep["ok"], rep.get("problems"))
for o in orders:
    if o["status"] in ("open", "partial"):
        cancel(carol, o["id"])
check.finish()

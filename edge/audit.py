"""
Independent audit of one market, from the ledger alone.

Anyone with read access to the chain (a regulator, a broker, an investor) can run this. It does not ask the exchange
to be trusted: it re-reads every transaction and re-checks

  1. the investor's signature on every order;
  2. the validator signatures on every order, and that there were enough of them for the order's risk tier;
  3. that every trade respected price-time priority (the best-priced, earliest resting order was matched first);
     in an auction market it recomputes every auction instead: one price, the right orders, the right quantities;
  4. that no cash and no shares were created or destroyed;
  5. that every trade record kept by the exchange off-chain still matches the hash anchored on-chain.

Standalone use:  python scripts/audit_chain.py   (needs only the RPC endpoint and deployment.json)
"""
import hashlib
import json

from eth_abi import encode
from eth_utils import keccak

import signing as S

EVENTS = ("TraderRegistered", "SharesCredited", "OrderPlaced", "OrderAttested", "TradeSettled", "HashAnchored", "OrderCancelled",
          "CashDeposited", "CashWithdrawn", "AccountFrozen",            # wallet: v2.1; freeze: B-15
          "AuctionCleared")                                             # B-08
ORDER_TYPES = ["bytes32", "address", "bytes32", "uint256", "uint256", "uint8", "uint8", "uint256", "uint256"]


def _get_logs(ev):
    try:
        return ev.get_logs(from_block=0)
    except TypeError:                                    # older web3.py
        return ev.get_logs(fromBlock=0)


def _events(cl):
    rows = []
    for name in EVENTS:
        if not hasattr(cl.c.events, name):              # a contract deployed before v2.1 has no wallet events
            continue
        for lg in _get_logs(getattr(cl.c.events, name)()):
            rows.append((lg["blockNumber"], lg["logIndex"], name, dict(lg["args"]), lg["transactionHash"]))
    rows.sort(key=lambda r: (r[0], r[1]))
    return rows


def record_hash(record: dict) -> str:
    return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def expected_auction(orders, ref, salt):
    """The result the rules require, written independently of the contract.
    orders: {id: {trader, side, price, rem, hash}} of one stock that may trade. Returns (price, [(buy, sell, qty)])."""
    buys = {i: x for i, x in orders.items() if x["side"] == 0}
    sells = {i: x for i, x in orders.items() if x["side"] == 1}
    ranked = []
    for p in {x["price"] for x in orders.values()}:
        demand = sum(x["rem"] for x in buys.values() if x["price"] >= p)
        supply = sum(x["rem"] for x in sells.values() if x["price"] <= p)
        if min(demand, supply) > 0:
            ranked.append((-min(demand, supply), abs(demand - supply), abs(p - ref), p))
    if not ranked:
        return 0, []
    price = min(ranked)[3]
    key = {i: keccak(x["hash"] + salt) for i, x in orders.items()}
    bq = sorted((i for i, x in buys.items() if x["price"] >= price), key=lambda i: (-buys[i]["price"], key[i]))
    sq = sorted((i for i, x in sells.items() if x["price"] <= price), key=lambda i: (sells[i]["price"], key[i]))
    left = {i: x["rem"] for i, x in orders.items()}
    fills = []
    for b in bq:
        for s in sq:
            if left[b] and left[s] and buys[b]["trader"] != sells[s]["trader"]:
                q = min(left[b], left[s])
                left[b] -= q
                left[s] -= q
                fills.append((b, s, q))
    return price, fills


def audit_market(cl, trade_log=None) -> dict:
    w3, c, f = cl.w3, cl.c, cl.c.functions
    cfg = cl.config()
    validators = [a.lower() for a in cfg["validators"]]
    compliance = cfg["compliance"].lower()
    reviewers = [compliance] + ([cfg["compliance2"].lower()] if cfg.get("compliance2") else [])
    std, esc, risk_notional = cfg["quorum_std"], cfg["quorum_esc"], cfg["risk_notional"]
    events = _events(cl)
    checks, problems = [], []

    def add(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    def bad(msg):
        if len(problems) < 25:
            problems.append(msg)

    # ── 1 and 2: signatures and quorums, taken from the transaction input (not from anything the exchange reports) ──
    attested = {a["id"]: a for _, _, n, a, _ in events if n == "OrderAttested"}
    tx_cache, ticker_cfg = {}, {}
    n_orders = sig_ok = att_ok = quorum_ok = escalated = with_reviewer = 0
    sigs_checked = 0
    window, flows, block_ts = cfg.get("risk_window", 0), {}, {}
    for blk, _, name, a, txh in events:
        if name != "OrderPlaced":
            continue
        n_orders += 1
        if txh not in tx_cache:
            _, args = c.decode_function_input(w3.eth.get_transaction(txh)["input"])
            ins = [tuple(x[k] for k in ("trader", "ticker", "qty", "price", "side", "otype", "nonce", "expiry")) if hasattr(x, "keys") else tuple(x) for x in args["ins"]]
            hashes = [keccak(encode(ORDER_TYPES, [S.ORDER_TYPEHASH, *o])) for o in ins]
            dig = S.attest_digest(cl.domain, S.batch_root(hashes))
            att, signers = bytes(args["attSigs"]), []
            for k in range(len(att) // 65):
                try:
                    signers.append(S.recover(dig, att[k * 65:(k + 1) * 65]).lower())
                except ValueError:
                    signers.append("?")
            comp = False
            cs = bytes(args["compSig"])
            if len(cs) == 65 * len(reviewers):              # every reviewer must have signed
                try:
                    comp = all(S.recover(dig, cs[k * 65:(k + 1) * 65]).lower() == who for k, who in enumerate(reviewers))
                except ValueError:
                    comp = False
            tx_cache[txh] = (ins, hashes, [bytes(x) for x in args["traderSigs"]], signers, comp)
        ins, hashes, tsigs, signers, comp = tx_cache[txh]
        oid, oh = a["id"], bytes(a["orderHash"])
        if oh not in hashes:
            bad(f"order {oid}: its hash is not in the transaction that placed it")
            continue
        i = hashes.index(oh)
        o = ins[i]
        sigs_checked += 1 + len(signers)
        try:
            if S.recover(S.digest(cl.domain, oh), tsigs[i]).lower() == o[0].lower():
                sig_ok += 1
            else:
                bad(f"order {oid}: not signed by its investor")
        except ValueError:
            bad(f"order {oid}: malformed investor signature")
        distinct = set(signers)
        good = len(distinct) == len(signers) and all(s in validators for s in signers)
        if good:
            att_ok += 1
        else:
            bad(f"order {oid}: a validator signature is unknown or repeated")
        if o[1] not in ticker_cfg:
            ticker_cfg[o[1]] = f.tickers(o[1]).call()
        ref, bps = ticker_cfg[o[1]]
        prior = 0
        if window:                                   # rebuild the trader's recent order value, as the contract kept it
            if blk not in block_ts:
                block_ts[blk] = w3.eth.get_block(blk)["timestamp"]
            p = block_ts[blk] // window
            last, cur, prev = flows.get(o[0].lower(), (p, 0, 0))
            if last != p:
                cur, prev = 0, (cur if last + 1 == p else 0)
            prior = cur + prev
            flows[o[0].lower()] = (p, cur + o[2] * (ref if o[5] == 1 else o[3]), prev)
        tier = S.risk(ref, bps, risk_notional, o[2], o[3], "MARKET" if o[5] == 1 else "LIMIT", prior)["tier"]
        escalated += tier
        with_reviewer += 1 if (comp and tier) else 0
        enough = len(distinct) >= std and (len(distinct) + (1 if comp else 0) >= esc if tier else True)
        ev = attested.get(oid)
        if good and enough and ev and ev["tier"] == tier and ev["votes"] == len(distinct):
            quorum_ok += 1
        else:
            bad(f"order {oid}: {len(distinct)} validator signatures, tier {tier}, needs {esc if tier else std}")
    add("Every order is signed by its investor", sig_ok == n_orders, f"{sig_ok} of {n_orders} investor signatures verified")
    add("Every validator signature is genuine and counted once", att_ok == n_orders, f"{att_ok} of {n_orders} orders")
    add("Every order had enough validator signatures for its risk tier", quorum_ok == n_orders,
        f"{quorum_ok} of {n_orders} orders ({escalated} risky, {with_reviewer} of them approved by the reviewer)")

    # ── 3: replay the order book and check price-time priority of every trade ──
    book, n_trades, prio_ok, price_ok = {}, 0, 0, 0
    anchors, trade_ids = {}, []
    frozen, freezes, frozen_bad = set(), 0, 0
    interval = cfg.get("auction_interval", 0)
    pending, last_run, market_orders = {}, {}, set()
    n_auctions = auctions_ok = in_auction = 0
    for blk, _, name, a, txh in events:
        if name == "AccountFrozen":
            freezes += 1
            (frozen.add if a["isFrozen"] else frozen.discard)(a["trader"].lower())
        elif name == "OrderPlaced":
            if a["trader"].lower() in frozen:
                frozen_bad += 1
                bad(f"order {a['id']}: placed while the account was frozen")
            book[a["id"]] = {"trader": a["trader"].lower(), "ticker": a["ticker"], "side": a["side"], "price": a["price"], "rem": a["qty"]}
            if interval:                             # expiry and order type come from the signed order itself
                ins, hashes = tx_cache[txh][0], tx_cache[txh][1]
                oh = bytes(a["orderHash"])
                signed = ins[hashes.index(oh)] if oh in hashes else None
                book[a["id"]].update(hash=oh, expiry=signed[7] if signed else 0, market=bool(signed and signed[5] == 1))
        elif name == "AuctionCleared":
            n_auctions += 1
            tk = a["ticker"]
            if blk not in block_ts:
                block_ts[blk] = w3.eth.get_block(blk)["timestamp"]
            now, salt = block_ts[blk], bytes(a["salt"])
            live = {i: x for i, x in book.items() if x["ticker"] == tk and x["rem"] > 0
                    and x["trader"] not in frozen and x["expiry"] >= now}
            if tk not in ticker_cfg:
                ticker_cfg[tk] = f.tickers(tk).call()
            price, fills = expected_auction(live, ticker_cfg[tk][0], salt)
            done = pending.pop(txh, [])
            in_auction += len(done)
            actual = [(t["buyId"], t["sellId"], t["qty"], t["price"]) for t in done]
            problem = None
            if salt != bytes(w3.eth.get_block(blk - 1)["hash"]):
                problem = "the tie-break salt is not the previous block's hash"
            elif tk in last_run and now - last_run[tk] < interval:
                problem = "it ran before the interval had passed"
            elif actual != [(b, s, q, price) for b, s, q in fills] or a["price"] != price or a["volume"] != sum(x[2] for x in fills):
                problem = f"the rules give price {price} and {len(fills)} trades, the ledger has price {a['price']} and {len(actual)}"
            last_run[tk] = now
            if problem:
                bad(f"auction in block {blk}: {problem}")
            else:
                auctions_ok += 1
            for t in done:
                book[t["buyId"]]["rem"] -= t["qty"]
                book[t["sellId"]]["rem"] -= t["qty"]
            market_orders.update(i for i, x in live.items() if x["market"])
        elif name == "OrderCancelled":
            if a["id"] in book:
                book[a["id"]]["rem"] = 0
        elif name == "HashAnchored":
            anchors[a["tradeId"]] = bytes(a["recordHash"]).hex()
        elif name == "TradeSettled":
            n_trades += 1
            trade_ids.append(a["id"])
            b, s = book.get(a["buyId"]), book.get(a["sellId"])
            if not b or not s:
                bad(f"trade {a['id']}: refers to an unknown order")
                continue
            if b["trader"] in frozen or s["trader"] in frozen:
                frozen_bad += 1
                bad(f"trade {a['id']}: made while an account in it was frozen")
            if interval:                                 # checked together with the auction event that follows it
                pending.setdefault(txh, []).append(a)
                continue
            rest_id, agg_id = min(a["buyId"], a["sellId"]), max(a["buyId"], a["sellId"])
            rest, agg = book[rest_id], book[agg_id]
            if a["price"] == rest["price"] and a["qty"] == min(b["rem"], s["rem"]):
                price_ok += 1
            else:
                bad(f"trade {a['id']}: price or quantity does not follow the rules")
            better = False
            for oid, x in book.items():
                if oid >= agg_id or oid == rest_id or x["rem"] <= 0 or x["side"] != rest["side"] or x["ticker"] != rest["ticker"]:
                    continue
                if x["trader"] == agg["trader"]:
                    continue                             # an investor is never matched against their own order
                if x["trader"] in frozen:
                    continue                             # a frozen account's order had to wait
                crosses = x["price"] <= agg["price"] if rest["side"] == 1 else x["price"] >= agg["price"]
                ahead = (x["price"] < rest["price"] if rest["side"] == 1 else x["price"] > rest["price"]) or (x["price"] == rest["price"] and oid < rest_id)
                if crosses and ahead:
                    better = True
                    bad(f"trade {a['id']}: order {oid} had priority over order {rest_id}")
                    break
            prio_ok += 0 if better else 1
            b["rem"] -= a["qty"]
            s["rem"] -= a["qty"]
    if freezes:
        add("Frozen accounts placed no orders and made no trades", not frozen_bad, f"{freezes} freeze or unfreeze events checked")
    if interval:
        left_over = [i for i in market_orders if book[i]["rem"] > 0]
        for i in left_over[:5]:
            bad(f"market order {i}: still open after its auction")
        add("Every auction followed the rules: one price, priority by price then salted hash", auctions_ok == n_auctions and not left_over,
            f"{auctions_ok} of {n_auctions} auctions recomputed from the ledger")
        add("Every trade was made by an auction", in_auction == n_trades, f"{in_auction} of {n_trades} trades")
    else:
        add("Every trade respected price-time priority", prio_ok == n_trades, f"{prio_ok} of {n_trades} trades")
        add("Every trade used the resting order's price and the right quantity", price_ok == n_trades, f"{price_ok} of {n_trades} trades")

    # ── 4: conservation of cash and shares ──
    traders = sorted({a["trader"] for _, _, n, a, _ in events if n == "TraderRegistered"})
    registered = sum(a["cash"] for _, _, n, a, _ in events if n == "TraderRegistered")
    deposited = sum(a["amount"] for _, _, n, a, _ in events if n == "CashDeposited")
    withdrawn = sum(a["amount"] for _, _, n, a, _ in events if n == "CashWithdrawn")
    cash_in = registered + deposited - withdrawn
    cash_now = sum(f.cash(t).call() + f.lockedCash(t).call() for t in traders)
    shares_in = {}
    for _, _, n, a, _ in events:
        if n == "SharesCredited":
            shares_in[a["ticker"]] = shares_in.get(a["ticker"], 0) + a["qty"]
    shares_ok = all(sum(f.holdings(t, tk).call() + f.lockedShares(t, tk).call() for t in traders) == q for tk, q in shares_in.items())
    fee_bps = cfg.get("fee_bps", 0)
    fees = cl.fees_collected()
    due = sum(2 * (a["qty"] * a["price"] * fee_bps // 10000) for _, _, n, a, _ in events if n == "TradeSettled")
    if fee_bps:
        add("Commission matches the trades", fees == due, f"{fees} collected at {fee_bps / 100:.2f}% on each side")
    add("No cash was created or destroyed", cash_in == cash_now + fees,
        f"issued {registered}" + (f", added {deposited}, withdrawn {withdrawn}" if deposited or withdrawn else "") + f", held now {cash_now} across {len(traders)} accounts" + (f", commission {fees}" if fees else ""))
    add("No shares were created or destroyed", shares_ok, f"{len(shares_in)} tickers checked across {len(traders)} accounts")

    # ── 4b (v2.1): every withdrawal was signed by the investor who owned the cash ──
    w_rows = [(a, txh) for _, _, n, a, txh in events if n == "CashWithdrawn"]
    if w_rows:
        w_ok = 0
        for a, txh in w_rows:
            try:
                _, args = c.decode_function_input(w3.eth.get_transaction(txh)["input"])
                dig = S.withdraw_digest(cl.domain, args["t"], args["amount"], args["nonce"], args["expiry"])
                sigs_checked += 1
                if S.recover(dig, bytes(args["sig"])).lower() == a["trader"].lower() and int(args["amount"]) == int(a["amount"]):
                    w_ok += 1
                else:
                    bad(f"withdrawal in tx {S.hx(txh)[:12]}: not signed by the account owner")
            except Exception:
                bad(f"withdrawal in tx {S.hx(txh)[:12]}: could not be re-checked")
        add("Every withdrawal was signed by the account owner", w_ok == len(w_rows), f"{w_ok} of {len(w_rows)} withdrawals")

    # ── 5: anchors, and the exchange's off-chain records against them ──
    add("Every trade has a record hash anchored on-chain", all(t in anchors for t in trade_ids), f"{sum(1 for t in trade_ids if t in anchors)} of {n_trades} trades")
    if trade_log is not None:
        by_id = {e["trade_id"]: e for e in trade_log}
        match = [t for t in trade_ids if t in by_id and record_hash(by_id[t]["record"]) == anchors.get(t)]
        mism = [t for t in trade_ids if t in by_id and record_hash(by_id[t]["record"]) != anchors.get(t)]
        missing = [t for t in trade_ids if t not in by_id]
        for t in mism:
            bad(f"trade {t}: the exchange's off-chain record does not match the hash anchored on-chain")
        detail = f"{len(match)} of {len(trade_ids) - len(missing)} off-chain records match"
        if missing:
            detail += f"; {len(missing)} trades have no off-chain record here (they were made before the gateway last started)"
        add("The exchange's off-chain trade records match their on-chain anchors", not mism, detail)

    return {"market": cl.market, "contract": cl.address, "block": w3.eth.block_number, "ok": all(x["ok"] for x in checks),
            "orders": n_orders, "trades": n_trades, "signatures_checked": sigs_checked, "validators": len(validators),
            "quorum": {"routine": std, "risky": esc}, "checks": checks, "problems": problems}

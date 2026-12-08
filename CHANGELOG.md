# Changelog

All notable changes to BlockExDSE. Dates are in Dhaka time.

## 2.1.0 — repository update (9 December 2026)

- New README: screenshots from the running prototype, a recording of an order settling, architecture and sequence
  diagrams, the RACD rule as coded, benchmark charts with a results table, test table, team and citation.
- GitHub Actions workflow (`.github/workflows/ci.yml`) that starts the system and runs all six test suites
  (104 checks) and the ledger audit. It replaces `node.js.yml`, which called `npm test` with no test script defined.
- `CITATION.cff`, this changelog, and `docs/images/`.
- `package.json` version set to 2.1.0 to match the release.

## 2.1 — mobile investor app (27–28 November 2026)

Branch `v2.1-mobile-app`.

**Investor app**
- Phone-first app with Home, Markets, Trade, Orders and Wallet tabs; brokers and admins keep a wide staff console.
- Bangla / English switch; Bangla digits and Bangladeshi number grouping.
- Guided first trade: seven coached steps on the real Trade screen.
- Market explorer and watchlist: search, sector filters, a page per stock (price, chart, band, order book, trades).
- Practice wallet: simulated bKash, Nagad, Rocket and bank top-ups credited on-chain with `depositCash`; withdrawals
  signed on the phone (EIP-712 `Withdraw`) and checked by `withdrawCash` (signature, nonce, expiry, free cash only).
- The audit counts deposits and withdrawals and re-checks every withdrawal signature.

**Demo day (poster presentation)**
- Responsive layout: phone (bottom tabs), tablet from 760 px (side rail), desktop from 1200 px (trading terminal).
- DSE-style market tools: ticker tape, BlockExDSE demo index (base 1000, labelled as not the DSEX), turnover, volume,
  breadth, sector heatmap, top movers; 15 illustrative DSE stocks in 7 sectors.
- Live notice board built from real system events only; practice-challenge leaderboard; ten achievements.
- "Try it now" quick-start accounts (key still created in the visitor's browser; `QUICKSTART=0` turns it off).
- Live board at `/#board` with a "Scan to trade" QR code; installable PWA; `--demo`, `--lan` and `--public` launcher options.
- Calmer market simulator that drifts back towards the reference price.
- New test `scripts/demo_test.py` (27 checks).
- Fixed: settled orders showed as "partial" after an escalated-order notice was inserted between `if` and `elif` in
  `finish()`; an endless history reload on the tablet Trade screen.

**Brand**
- The project keeps the name BlockExDSE (the interim name RACE is dropped; RACD stays the method name).
- New logo (isometric block with a rising market line) and a full-width responsive landing page.

## 2.0 — contract-verified consensus (15 November 2026)

Merged into `main` on 23 November 2026 (pull request #1, branch `v4-pr`).

| Gap in 1.x | What 2.0 does |
|---|---|
| The contract trusted the gateway's vote count | The contract recovers every validator signature and counts them itself |
| The gateway decided the risk tier | The contract recomputes the integer risk score and picks the quorum |
| Three validators cannot tolerate a faulty one | Four validators: 3 of 4 routine, 4 of 4 risky |
| The gateway could place an order in a client's name | Orders are signed on the investor's device; the contract checks the signature, a nonce and an expiry |
| An order could be placed without funds behind it | Cash or shares are locked when the order is placed and released on cancel |
| A risky order was lost when one validator failed | It is held for a human reviewer, who may replace one missing validator |
| No way to check the operator | Independent audit from the ledger alone, nine attack tests, a tamper demonstration |

Also: sign-up with one-time code and broker approval, a second simulated exchange (LSE), market orders, signed cancels,
a benchmark harness, Docker Compose, and a one-command launcher for Windows, Linux and macOS.

## 1.x — first prototype (September–October 2026)

Branches `v1-full-stack`, `BxDSE-1.3`.

- Solidity settlement contract on a local Hardhat chain.
- Three FastAPI edge nodes with PBFT-lite voting: 2 of 3 for routine orders, 3 of 3 for risky ones (the first RACD rule).
- Off-chain trade records with SHA-256 hashes anchored on-chain; web3.py contract client; trading dashboard.

<p align="center">
  <img src="dashboard/icon.svg" width="96" alt="BlockExDSE logo">
</p>

<h1 align="center">BlockExDSE</h1>

<p align="center">
  <b>A Risk-Adaptive Edge Consensus Framework for Blockchain-Based Stock Exchange Settlement</b><br>
  Every order is signed on the investor's phone, checked by four edge validators, and verified again by the settlement contract before shares and cash move.
</p>

<p align="center">
  <a href="https://github.com/whiteSoulX/BlockExDSE-/actions/workflows/ci.yml"><img src="https://github.com/whiteSoulX/BlockExDSE-/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/version-2.2-1F3864" alt="Version 2.2">
  <img src="https://img.shields.io/badge/tests-134%20checks%20%2B%20audit-0aac23" alt="134 checks plus audit">
  <img src="https://img.shields.io/badge/Solidity-0.8.20-363636?logo=solidity" alt="Solidity 0.8.20">
  <img src="https://img.shields.io/badge/Python-3.10--3.13-3776AB?logo=python&logoColor=white" alt="Python 3.10 to 3.13">
  <img src="https://img.shields.io/badge/FastAPI-edge%20validators-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Node.js-18--22-339933?logo=nodedotjs&logoColor=white" alt="Node.js 18 to 22">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-an-order-settles">How it works</a> ·
  <a href="#racd-risk-adaptive-consensus-depth">RACD</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#results">Results</a> ·
  <a href="#tests">Tests</a> ·
  <a href="#team">Team</a>
</p>

<p align="center">
  <b>Live demo:</b> <a href="https://blockexdse.onrender.com">blockexdse.onrender.com</a> · practice money only ·
  the first visit after a quiet spell takes up to a minute to wake the free server
</p>

<p align="center">
  <img src="docs/images/landing-page.png" alt="BlockExDSE landing page with live market ticker, Try it now card and sign-in" width="100%">
</p>

> [!NOTE]
> **Practice system.** BlockExDSE is a university research prototype. Money, prices, payments and identity checks are
> simulated, and nothing connects to the real Dhaka Stock Exchange. The signatures, the on-chain checks and the audit are real.
> See [What is real and what is simulated](#what-is-real-and-what-is-simulated).

## Overview

A stock exchange usually asks investors to trust one operator: the broker or the exchange's own servers decide which
orders are valid. BlockExDSE is a settlement prototype for a simulated **Dhaka Stock Exchange (DSE)** in which nobody acts alone:

1. the **investor signs** each order in the browser (EIP-712 typed data); the key never leaves the device,
2. **four edge validators** check the exchange rules (KYC, price band, size limits, frozen accounts) and sign,
3. the **settlement contract verifies every signature itself**, recomputes the order's risk score, enforces the price band,
   locks the cash or shares, and settles matching orders in one transaction,
4. an **independent audit** rebuilds the whole market from the ledger alone.

The core idea is **RACD, Risk-Adaptive Consensus Depth**: routine orders need 3 of 4 validator signatures, risky orders
(large, or far from the reference price) need all 4. The contract, not the gateway, decides which is which. If exactly one
signature is missing on a risky order, the order is **held for a human reviewer** instead of being lost.

Two simulated exchanges run side by side: **DSE** (Dhaka, taka, price-slab circuit breakers, 15 stocks in 7 sectors) and
**LSE** (London, pence).

### What's new in v2.2: online, with a free database

Running at **https://blockexdse.onrender.com** (Render free web service + MongoDB Atlas free cluster, both in Singapore).

| | |
|---|---|
| **Runs online for free** | One Render web service (512 MB) runs the whole stack; see [DEPLOY.md](DEPLOY.md) |
| **Saved in MongoDB Atlas** | Accounts, sessions, orders, order books, trade records, wallet history and the chain itself survive restarts |
| **Identical chain after a restart** | Every transaction is recorded with its block time and replayed in order: same blocks, same hashes, same balances |
| **Consistent saves** | The gateway saves only when no order is halfway through, together with the matching chain position |
| **Safer online defaults** | Secret staff passwords, benchmark off, market bots stop by themselves |
| **Smaller** | Validators can share one process (`--compact`): about 380 MB instead of 630 MB |
| **Tested** | `scripts/persist_test.py`: clean restarts and a hard crash, 30 checks, in CI |

### What's new in v2.1

| | |
|---|---|
| **Phone-first investor app** | Home, Markets, Trade, Orders and Wallet tabs. Works on phone (bottom tabs), tablet (side rail) and desktop (trading terminal) |
| **Bangla / English** | One tap. In Bangla, amounts use Bangla digits and Bangladeshi grouping (৳২,৪৫,৩০০) |
| **Guided first trade** | Seven coached steps on the real Trade screen, including the RACD risk check and watching the order settle |
| **Practice wallet** | bKash, Nagad, Rocket or bank top-ups (simulated). Withdrawals are **signed on the phone** and checked by the contract (`withdrawCash`) |
| **DSE-style market tools** | Ticker tape, a demo index (base 1000, clearly *not* the DSEX), breadth, sector heatmap, top movers, watchlist |
| **Live board** | `/#board` for a stall screen: index, heatmap, a live blockchain feed with V1 to V4 votes, leaderboard, notices, "Scan to trade" QR code |
| **"Try it now"** | A visitor types a nickname and trades at once; the signing key is still created in the visitor's browser |
| **Installable app (PWA)** | Manifest, icons and service worker; *Install app* on Android and desktop Chrome |
| **New logo and landing page** | Full-width, responsive, all text in Bangla too |

Full history: [CHANGELOG.md](CHANGELOG.md).

## How an order settles

<table>
<tr>
<td width="300" valign="top">
<img src="docs/images/order-settles.gif" width="280" alt="Recording of a real order on the phone app moving from Signed to Settled">
</td>
<td valign="top">

A real order on the running prototype (recorded, not mocked): Alice buys 10 EBL at Tk 25.

1. **Signed** on the phone with Alice's own key.
2. **Edge checks**: each validator applies the exchange rules.
3. **3 of 4**: the RACD score is 2 / 10,000, so this routine order needs three signatures.
4. **On-chain**: the contract recovers every signature, recomputes the score and the quorum, checks the price band, nonce and expiry, and locks the cash.
5. **Matched** against Bob's resting sell order.
6. **Settled**: shares and cash change hands in one transaction, and the off-chain trade record's hash is **anchored** on-chain.

</td>
</tr>
</table>

```mermaid
sequenceDiagram
    autonumber
    participant I as Investor phone
    participant G as Gateway (validator V1)
    participant V as Validators V2 to V4
    participant C as BlockExDSE.sol
    participant R as Reviewer (broker or admin)
    I->>G: order + EIP-712 signature (key stays on the phone)
    G->>V: check the exchange rules and sign
    V-->>G: validator signatures
    G->>C: placeOrders(orders, investor sigs, validator sigs)
    Note over C: recover every signature, recompute the risk score,<br/>require 3 of 4 (routine) or 4 of 4 (escalated),<br/>price band, nonce, expiry, then lock funds
    alt escalated order is one signature short
        G->>R: hold the order for review
        R-->>C: one reviewer signature in place of one validator
    end
    G->>C: matchOrders(buy, sell), then anchorHash(trade, record hash)
    C-->>I: settled, record hash anchored
```

## RACD: risk-adaptive consensus depth

The contract scores every order itself, on a 0 to 10,000 scale, from two parts
(`riskScore` in [`contracts/BlockExDSE.sol`](contracts/BlockExDSE.sol)):

```
size part  = order value ÷ risk notional        (max 10,000)
price part = distance from reference ÷ half band (max 10,000; 0 for market orders)
score      = (size part + price part) ÷ 2
```

The risk notional is 500,000 BDT on the DSE, so any order worth 500,000 BDT or more, placed at the reference price,
scores 5,000 and is escalated.

| Score | Tier | Validator signatures needed | If one validator is down |
|---|---|---|---|
| below 5,000 | **Routine** | 3 of 4 | still passes with 3 |
| 5,000 or more | **Escalated** | 4 of 4 | held; one broker or admin signature may replace **one** missing validator |

Because the gateway no longer reports the tier, a compromised gateway cannot downgrade a risky order to routine.
On the Trade screen the investor sees the same score before signing:

<p align="center">
  <img src="docs/images/desktop-trade.png" alt="Desktop trading terminal: stock list, price chart, order book, and an order ticket showing RACD risk score 5,000 of 10,000, escalated, needs 4 approvals" width="100%">
</p>

## Architecture

```mermaid
flowchart TB
    A["Investor app (phone or desktop)<br/>EIP-712 signing in the browser"]
    R["Broker or admin<br/>reviewer signature"]
    subgraph Edge["Edge tier: 4 FastAPI validators"]
        direction LR
        G["V1 gateway :9001<br/>API, order book, matching"]
        V2["V2 :9002"]
        V3["V3 :9003"]
        V4["V4 :9004"]
        G <--> V2
        G <--> V3
        G <--> V4
    end
    subgraph Chain["Ledger: Hardhat EVM :8545"]
        C["BlockExDSE.sol<br/>signature recovery, RACD quorum, price band,<br/>fund locking, settlement, hash anchors"]
    end
    S[("Off-chain trade records")]
    AU["Independent audit<br/>scripts/audit_chain.py"]

    A -->|signed order| G
    R -.->|held orders only| G
    G -->|placeOrders, matchOrders, anchorHash| C
    G -->|writes| S
    AU -->|replays the ledger| C
    AU -->|compares record hashes| S
```

| Layer | Technology | Where |
|---|---|---|
| Settlement contract | Solidity 0.8.20, Hardhat local chain (chain id 31337) | `contracts/BlockExDSE.sol` |
| Edge validators and gateway | Python, FastAPI, Uvicorn, web3.py, eth-account, coincurve | `edge/` |
| Investor app and staff console | One HTML page, no build step; signing bundle from @noble/curves | `dashboard/`, sources in `tools/dash_parts/` |
| Saving (optional, v2.2) | MongoDB (Atlas free tier) or a folder; chain relay that records and replays transactions | `edge/persist.py`, `edge/chain_relay.py` |
| Tests, audit, benchmark | Python scripts against the running system | `scripts/` |
| Packaging | One-command launcher, Docker Compose | `run.py`, `run_all.*`, `Dockerfile` |

## Screenshots

All screenshots are from the running v2.1 prototype (`python run.py --demo`), 9 December 2026.

**Investor app on a phone**: Home, Markets, Trade (an escalated order), Wallet, and Home in Bangla.

<p align="center">
  <img src="docs/images/phone-app.png" alt="Five phone screens: home with a settled live order, markets with the demo index, trade with an escalated RACD score, wallet with bKash history, and home in Bangla" width="100%">
</p>

**Live board** for the poster-day stall screen: every order with its V1 to V4 votes.

<p align="center">
  <img src="docs/images/live-board.png" alt="Live board: demo index chart, sector heatmap, live blockchain feed with validator votes, scan-to-trade QR code, practice challenge and notice board" width="100%">
</p>

<details>
<summary><b>Staff console and proof tools</b> (admin and broker)</summary>
<br>

The admin can make any validator faulty, run the market simulator, and see each validator's signing record:

<img src="docs/images/staff-console.png" alt="Staff console market tab: DSE prices and four edge validators with make-faulty buttons" width="100%">

The Proof tab runs the independent audit and nine attacks against the real contract. Every attack is refused, even when
all the validator keys are used against it:

<img src="docs/images/proof-audit-attacks.png" alt="Proof tab: audit passed with 293 signatures re-checked, and 9 of 9 attacks refused" width="100%">

</details>

## Results

Reference runs: 100 orders per run, 3 runs, the same seeded order mix for every configuration (62% routine, 14% risky
but valid, 24% invalid). Raw CSV and JSON are in [`benchmark_results/v2.0-reference/`](benchmark_results/v2.0-reference/)
(one machine with 2 virtual CPUs); your numbers will differ.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/results-cost-dark.png">
  <img alt="Bar charts: rule-breaking orders reaching the ledger, 10.3 for ledger only and 0 with edge checks; validator signatures per accepted order 3.00 fixed 3, 4.00 fixed 4, 3.18 RACD; validator CPU per order 4.13, 5.89, 4.25 ms" src="docs/images/results-cost-light.png" width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/results-fault-dark.png">
  <img alt="Validator 4 faulty: fixed 3 of 4 accepts 100%, fixed 4 of 4 rejects 100%, RACD accepts 82% and holds 18% for a reviewer" src="docs/images/results-fault-light.png" width="100%">
</picture>

| Per run of 100 orders (mean of 3) | Ledger only | One edge check | Fixed 3 of 4 | Fixed 4 of 4 | **RACD** |
|---|---:|---:|---:|---:|---:|
| Rule-breaking orders that reached the ledger | 10.3 | 0 | 0 | 0 | **0** |
| ... when the gateway signs without checking | n/a | 10.3 | 0 | 0 | **0** |
| ... when 3 of 4 validators sign without checking | n/a | 10.3 | 10.3 | 0 | **7.0** |
| Risky orders settled on fewer than 4 signatures | 13.7 | 13.7 | 13.7 | 0 | **0** |
| Validator signatures per accepted order | 0 | 0 | 3.00 | 4.00 | **3.18** |
| Validator CPU time per order (ms) | 0.25 | 0.22 | 4.13 | 5.89 | **4.25** |
| Gas per accepted order | 295,239 | 288,630 | 312,161 | 320,047 | **313,577** |
| Valid orders still flowing with one validator faulty | n/a | n/a | 100% | 0% | **82% (+18% held)** |

In short: edge checks stopped every rule-breaking order that the ledger-only baseline accepted; on-chain verification
costs **6.2% more gas** than the baseline; RACD uses **28% less validator CPU** than a fixed 4-of-4 quorum while still
requiring four signatures on every risky order; and with one validator faulty it keeps **82% of valid orders flowing**
where 4-of-4 accepts none. RACD tolerates one faulty or dishonest validator out of four; with three colluding, only
fixed 4-of-4 still holds.

## Quick start

**Requirements**: Node.js 18 to 22 (LTS; Node 24 may fail to compile), Python 3.10 to 3.13, and internet on the first run
(packages and the Solidity compiler). On Windows install Python 3.12 from python.org and tick "Add python.exe to PATH".

```bash
git clone https://github.com/whiteSoulX/BlockExDSE-.git
cd BlockExDSE-
python run.py          # or: ./run_all.sh (Linux/macOS), run_all.bat (Windows), docker compose up --build
```

The launcher installs what is missing, compiles the contract, starts a local test blockchain and four edge validators
(ports 9001 to 9004), and opens **http://localhost:9001**. Press Ctrl+C to stop. On Windows, `stop_all.bat` frees the ports.
Docker details are in [DOCKER.md](DOCKER.md).

| Option | Effect |
|---|---|
| `--demo` | Poster day: market simulator on, "Try it now" accounts on |
| `--public` | A free https link through Cloudflare (needs `cloudflared`), so phones on any network can open and install the app |
| `--lan` | Open the app from a phone on the same Wi-Fi (demo use only) |
| `--no-browser` | Do not open a browser window |
| `--demo-delay 0.5` | Slower stage animation |
| `--block-time 250` | One block every 250 ms instead of instant mining |
| `--compact` | Validators 2 to 4 in one process (about 150 MB less memory) |
| `--online` | Public host mode (Render): `--compact`, gateway on `$PORT`, secret staff passwords |

**Saving (v2.2).** Set `MONGO_URL` (a MongoDB connection string, for example the free Atlas cluster) or `PERSIST_DIR`
(a folder) before `python run.py`, and the next start continues the same exchange. Without them nothing is saved.
Putting it online for free: [DEPLOY.md](DEPLOY.md).

### Demo accounts

Tap a name on the sign-in card, or type `alice@blockexdse.demo` / `Demo@123` (also `bob`, `carol`),
`broker@blockexdse.demo` / `Broker@123`, `admin@blockexdse.demo` / `Admin@123`. Dave, Erin and Frank are market-simulation bots.
New users can sign up too: the one-time code is shown on screen, the ID number is any 10 digits, and the browser creates
the signing key at that step.

### A five-minute tour

1. **Bob** sells 10 GP at 300. Three validators sign; the contract locks his shares.
2. **Alice** buys 10 GP at 300. The orders match and settle in one transaction.
3. **Alice** buys 1,700 GP at 300 (510,000 BDT). The preview turns **ESCALATED**: all four validators must sign.
4. **Admin** > Market > "make faulty" on validator 4. A routine order still passes. A risky order is **held**.
5. **Broker** > Review > "Approve and sign". The contract accepts the reviewer in place of the missing validator.
6. **Admin** > Market > "heal" validator 4, then Proof > "Run all nine tests", "Run the audit", and the tamper button.

The **Tour** button walks through the same steps, and the **Guided first trade** card on Home is the quickest demo for a
first-time investor.

<details>
<summary><b>Poster day: let visitors trade on their own phones</b></summary>
<br>

1. Install **cloudflared** once (Windows: `winget install --id Cloudflare.cloudflared`; macOS: `brew install cloudflared`).
2. Start the system: `python run.py --demo --public`. The window prints a **PUBLIC LINK** (`https://….trycloudflare.com`).
3. Open `<that link>/#board` on the big screen (F11 for full screen). The QR code on the board points to the public link.
4. Visitors scan the QR code, type a nickname, tap **Start trading**, and can follow the guided first trade. On Android
   they can tap **Install app**; on iPhone, Share then *Add to Home Screen*.
5. Without internet at the venue: start a phone hotspot, connect the laptop and the visitors to it, and run
   `python run.py --demo --lan`. Trading works over plain http on the same Wi-Fi; installing the app needs https.

The quick-start link stays valid for 12 hours per visitor. `QUICKSTART=0` turns quick-start accounts off.
Everything is practice money: say so when people ask.
</details>

<details>
<summary><b>Four-node Besu network (QBFT)</b></summary>
<br>

The same system on four [Hyperledger Besu](https://besu-eth.org) validators instead of the one-node Hardhat chain.
It needs Docker (GitHub Codespaces has it). All four nodes run on **one computer**, so this shows the consensus
software working, not four independent operators.

```
python besu/network.py up        # node keys, genesis block, four nodes
python besu/network.py run       # BlockExDSE on that network; the first start takes several minutes
```

In a second terminal:

```
python besu/network.py stop 1    # trading goes on with three of the four nodes
python besu/network.py status
python besu/network.py exec scripts/audit_chain.py
python besu/network.py start 1   # the node catches up
python besu/network.py down      # remove nodes, data and keys
```

With two nodes stopped no new blocks are made, so orders wait: QBFT needs three of four. A block is made every second,
so each on-chain step takes about a second, and longer when it is the stopped node's turn to propose.
Saving (`MONGO_URL` / `PERSIST_DIR`) does not work with this network.
</details>

<details>
<summary><b>Validators on other computers</b></summary>
<br>

Validators 2, 3 and 4 can each run on their own computer. Validator 1 is the gateway and stays with the app. This needs
one blockchain that all computers can reach (the Besu network, not the built-in Hardhat chain), and two secrets that
are the same on every computer:

```
NODE_TOKEN   32+ characters: validators refuse calls without it
KEY_SECRET   32+ characters: the validator keys are made from it
```

1. On the app's computer, with `RPC_URL`, `CHAIN_PRIVATE_KEY` and both secrets set: `python run.py --deploy-only`
2. Copy `deployment.json` to each validator computer (a clone of this repository with
   `pip install -r edge/requirements.txt`).
3. On each of them, with `RPC_URL` (its own node) and both secrets set: `python edge/remote_validator.py 2` (or 3, 4).
4. On the app's computer also set `VALIDATOR_URLS="2=http://IP2:9002,3=http://IP3:9003,4=http://IP4:9004"`, then
   `python run.py`.

Calls between computers are plain HTTP, so use a private network. Each computer that has `KEY_SECRET` can make every
validator key, so this shows separate machines, not independent operators.
</details>

<details>
<summary><b>Other EVM test chains</b></summary>
<br>

Set `RPC_URL` and `CHAIN_PRIVATE_KEY` (a funded **test-chain** key) before `python run.py` to deploy to another EVM test
chain. Real-money chains are refused unless `ALLOW_MAINNET=yes-i-understand` is set. Do not do that.
</details>

<details>
<summary><b>Troubleshooting</b></summary>
<br>

- **Package install fails on Windows**: your Python is too new or too old. Install Python 3.12, delete `.venv`, run again.
- **Compile fails**: use Node 22 or 20, delete `node_modules`, run again. Without internet for the compiler download,
  `npm install --no-save solc@0.8.20` then `node tools/compile_solcjs.js` and start with `python run.py --no-compile`.
- **Port in use**: run `stop_all.bat` (Windows) or `fuser -k 8545/tcp 9001/tcp 9002/tcp 9003/tcp 9004/tcp` (Linux).
- **Signing is slow**: the launcher tries to install `coincurve` for fast signatures; without it everything still works.
</details>

## Tests

Start the system (`python run.py`), then in a second terminal (use `.venv\Scripts\python` on Windows, `.venv/bin/python` elsewhere):

| Command | Checks | What it covers |
|---|---:|---|
| `python scripts/smoke_test.py` | 15 | Order flow, both quorums, hold and review |
| `python scripts/security_test.py` | 18 | Record hashes, nine attacks, audit and tamper detection |
| `python scripts/onboarding_test.py` | 14 | Sign-up, one-time code, ID check, broker approval, login lockout |
| `python scripts/market_test.py` | 15 | Two markets, market orders, cancel, live data |
| `python scripts/wallet_test.py` | 15 | Add money, signed withdrawal, replay and forgery refused, watchlist, history, audit |
| `python scripts/demo_test.py` | 27 | Market overview and demo index, quick start, leaderboard, live board, app files |
| `python scripts/audit_chain.py` | audit | Rebuilds DSE and LSE from the ledger alone and re-checks every signature |
| `python scripts/persist_test.py` | 30 | v2.2 saving: starts and stops the system itself; clean restarts, a hard crash, audit after each |

**104 checks** in the six suites, plus **30** in the restart test; all pass, and the audit passes (checked on
9 December 2026, also with saving on and validators sharing one process). The same steps run on every push and pull
request in [GitHub Actions](.github/workflows/ci.yml). Run the suites against a normal start: with `--demo`, the market
bots trade into the test orders. Stop any running copy before `persist_test.py`: it starts its own.

### Benchmark

```bash
python scripts/benchmark.py --n 100 --reps 3 --scenarios healthy,faulty,compromised1,compromised2,compromised3 --label instant-A
python scripts/benchmark.py --n 100 --reps 3 --scenarios batch5,batch20,link10 --label instant-B
python scripts/benchmark.py --n-mc 300 --reps 3 --scenarios lazy30,lazy50,drop10,drop20 --label instant-CD
```

Start a fresh system before each line. Results go to `benchmark_results/` as CSV and JSON. The top of
[`scripts/benchmark.py`](scripts/benchmark.py) explains each configuration and scenario. On Linux, joules are recorded when
`/sys/class/powercap/intel-rapl:0/energy_uj` is readable (usually needs `sudo`).

### Load test

```bash
python run.py --demo-delay 0       # first terminal: the visual pause must be off
python scripts/load_test.py        # second terminal: 1, 2, 4, 8, 16 orders/s for 30 s each, then 200 at once
```

Reports throughput and latency (p50, p95, p99) at each rate and audits the market afterwards. The orders are
**synthetic, not DSE data**. Run it on a fresh practice system, never on the live site. Results go to
`benchmark_results/load/`.

### Netting study

```bash
python scripts/netting_study.py    # with the system still running, after some trading (e.g. the load test)
```

Reads the settled DSE trades from the ledger and shows how much less cash and how many fewer shares would move if
trades were netted over 10 s, 60 s and 300 s windows. It changes nothing: the contract still settles each trade on its
own. Results go to `benchmark_results/netting/`.

## Project structure

```
BlockExDSE-/
├── contracts/BlockExDSE.sol      settlement contract: signatures, RACD quorum, price band, locking, settlement, anchors
├── edge/                         FastAPI edge validators and gateway
│   ├── edge_node.py              validator + gateway API, order book, matching, live data
│   ├── contract_client.py        web3.py client for the contract
│   ├── signing.py                EIP-712 digests and signatures
│   ├── markets.py                DSE and LSE tickers, price bands, risk notional
│   ├── audit.py                  independent ledger audit
│   ├── auth.py, deploy.py        accounts and deployment
│   ├── persist.py                v2.2 saving: MongoDB or a folder (chain events, snapshots, readable records)
│   ├── chain_relay.py            v2.2 records every transaction with its block time and replays them on restart
│   ├── validators.py             v2.2 several validators in one process (--compact)
├── dashboard/                    the app (one HTML file), PWA manifest, icons, signing bundle
├── tools/dash_parts/             sources of dashboard/index.html (head, core, investor, live, staff, tail)
├── scripts/                      test suites, audit and benchmark
├── benchmark_results/            v2.0-reference runs quoted in the report
├── docs/images/                  README screenshots and charts
├── test/BlockExDSE.test.js       Hardhat tests for the v1 contract API (see Known limits)
├── run.py, run_all.sh/.bat       one-command launcher
├── render.yaml, DEPLOY.md        v2.2 free online deployment (Render + MongoDB Atlas)
└── Dockerfile, docker-compose.yml, DOCKER.md
```

To rebuild the app page after editing its sources:
`cat tools/dash_parts/{head.html,core.js,inv.js,live.js,staff.js,tail.js} > dashboard/index.html`.
The product name is set in one place: `BRAND` at the top of `tools/dash_parts/core.js`.

<details>
<summary><b>HTTP API</b> (gateway on port 9001)</summary>
<br>

| Area | Endpoints |
|---|---|
| Accounts | `POST /api/auth/signup`, `/api/auth/otp/verify`, `/api/auth/otp/resend`, `/api/auth/login`, `/api/auth/logout`, `/api/auth/quickstart`; `GET /api/me`, `POST /api/kyc` |
| Orders | `POST /api/order`, `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel` |
| Market data (public) | `GET /api/info`, `/api/market/{code}`, `/api/overview/{market}`, `/api/history/{market}/{ticker}`, `/api/stream/{code}`, `/api/leaderboard`, `/api/board/feed` |
| Wallet and watchlist | `GET /api/wallet`, `POST /api/wallet/deposit`, `POST /api/wallet/withdraw`, `GET/POST /api/watchlist`, `GET /api/balances` |
| Review and admin | `GET /api/review`, `POST /api/review/{id}`, `GET /api/admin/requests`, `POST /api/admin/decision`, `POST /api/fault/{node}/{on}`, `POST /api/admin/sim/{market}/{on}` |
| Proof | `GET /api/audit/{market}`, `GET /api/lab`, `POST /api/lab/attack/{name}`, `POST /api/lab/tamper/{market}/{on}`, `POST /api/admin/bench/start` |
| Validators | `POST /attest`, `GET /health`, `GET /api/nodes` |
</details>

## What is real and what is simulated

| Real in the prototype | Simulated |
|---|---|
| Saving and restoring the whole exchange (v2.2), checked by replaying the chain and by the audit | |
| Signatures (investor, validators, reviewer) and their on-chain verification | Identity checks, one-time codes, ID numbers |
| Withdrawal signatures, the free-cash check, and the audit of deposits and withdrawals | bKash, Nagad, Rocket, bank and card payments; 30-day chart history |
| Risk score, quorum, price band, nonce and expiry checks in the contract | Money, shares, reference prices, market data |
| Locking of funds, matching, settlement, record hashes | All nodes on one computer; a local test blockchain with one node (or four Besu nodes on that same computer) |
| Audit, attack tests, benchmark | Demo accounts whose keys the server also knows (real sign-ups keep the key in the browser) |
| Ticker, demo index, breadth, heatmap, movers and notices, computed from this system's own trades | The demo index itself (illustrative, not the DSEX); "Try it now" accounts skip identity checks |

Real trading would need a licensed broker and BSEC approval.

### Known limits

- One gateway orders the incoming orders, so there is no protection against unfair ordering.
- Orders are scored one at a time, so a large order split into small ones can stay routine. Scoring a trader's total
  value over a time window is the planned fix.
- Settlement is gross (no netting), so funds are locked per order.
- Nothing has been tested on separate machines or a public chain. Online (v2.2), every node still runs inside one
  free web service, and each start replays the saved transactions, so starts get slower as history grows.
- `test/BlockExDSE.test.js` still targets the v1 contract API; the Python suites above are the tests for the current
  contract. `tools/film_demo.js` still films the v2.0 screens.
- The leaderboard reads on-chain balances only for investors who have traded, and caches them for 8 seconds.

## Team

Capstone Project B (CSE 4098B), Department of Computer Science and Engineering,
**University of Liberal Arts Bangladesh (ULAB)**, 2026.

| Member | Research task |
|---|---|
| **Prisom Halder** | Project coordination and development; blockchain stock exchange feature study |
| **Sima Akter Tithe** | Edge computing framework adaptation |
| **Muskan Gouri** | Energy efficiency at the edge |
| **Md. Minhaz Hossen** | Integration and research gap |

**Supervisor:** Nafees Mansoor, PhD.

## Citation

If you use this work, please cite it (GitHub's *Cite this repository* button reads [CITATION.cff](CITATION.cff)):

```bibtex
@misc{blockexdse2026,
  author       = {Halder, Prisom and Tithe, Sima Akter and Gouri, Muskan and Hossen, Md. Minhaz},
  title        = {{BlockExDSE}: A Risk-Adaptive Edge Consensus Framework for Blockchain-Based Stock Exchange Settlement},
  year         = {2026},
  howpublished = {GitHub repository, version 2.2},
  url          = {https://github.com/whiteSoulX/BlockExDSE-}
}
```

## License

[MIT](LICENSE). Bundled third-party code: `dashboard/vendor/qrcode.js` (qrcode-generator 1.4.4, MIT) and the signing
bundle built from `@noble/curves` and `@noble/hashes` (MIT).

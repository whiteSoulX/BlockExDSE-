# Putting BlockExDSE online (free): Render + MongoDB Atlas

Version 2.2 runs the whole system (chain, contract, four edge validators, gateway, app) as **one free Render web
service**, and saves everything in a **free MongoDB Atlas cluster**, so the exchange continues after restarts.

| | Free plan | What it means here |
|---|---|---|
| **Render web service** | 0.1 CPU, 512 MB, sleeps after 15 minutes without visitors | The first visit after a quiet spell wakes it: allow 1 to 3 minutes. Every visit after that is normal speed. |
| **MongoDB Atlas cluster** | 512 MB storage, about 100 operations a second | Accounts, orders, trade records and the chain history: enough for thousands of trades. |

Both are free without a card. Money and identity checks stay simulated, exactly as in the local version.

## How saving works

The local chain (Hardhat) normally forgets everything when it stops. With `MONGO_URL` set:

1. **Chain.** A small relay (`edge/chain_relay.py`) sits in front of Hardhat. It sends transactions one at a time, gives
   each new block the current time, and records the transaction and that time in MongoDB (`chain_events`). On the next
   start the relay replays them in order with the same times, and Hardhat rebuilds **the identical chain**: same blocks,
   same transaction hashes, same balances (checked on every replay).
2. **Gateway.** About every 10 seconds, when something has changed, the gateway waits until no order is halfway through,
   then saves its state: accounts and sessions, orders, order books, trade records, wallet history, watchlists, market
   data and notices (`meta` + `snapshot_chunks`), together with the number of chain transactions it matches. It saves once
   more when the host stops the service.
3. **Readable copies.** Every order and every off-chain trade record is also written as its own document (`orders`,
   `trade_records`), so you can browse them in Atlas. Each trade record's SHA-256 hash is anchored on-chain, and the audit
   compares them.

A restart replays exactly the transactions that the last save matches, so the chain and the gateway always agree. After
a crash (no final save), at most the last few seconds are lost and the audit still passes. `scripts/persist_test.py`
checks all of this (30 checks, also in CI).

## Step 1: MongoDB Atlas (database)

1. Sign in at **https://www.mongodb.com/cloud/atlas/register** (Google or GitHub sign-in works).
2. **Create a cluster**: choose **Free**, provider **AWS**, region **Singapore (ap-southeast-1)**, any name, then Create.
3. **Database user**: Security > Database Access > Add New Database User. Choose a user name, click
   *Autogenerate Secure Password*, copy the password somewhere safe, role *Read and write to any database*, Add User.
4. **Network access**: Security > Network Access > Add IP Address > **Allow access from anywhere** (`0.0.0.0/0`).
   Render's free services have no fixed address, so a narrower rule would block them. The database still needs the
   user name and password.
5. **Connection string**: Database > Connect > Drivers > Python. Copy the `mongodb+srv://…` string and put the password
   from step 3 in place of `<db_password>`. This whole string is the secret `MONGO_URL`. Do not commit it or paste it in
   chats.

## Step 2: Render (web service)

1. Sign in at **https://dashboard.render.com** with GitHub and allow Render to read the `BlockExDSE-` repository.
2. **New > Blueprint**, pick the repository and the branch to deploy. Render reads [`render.yaml`](render.yaml).
3. When asked for **MONGO_URL**, paste the connection string from step 1. `ADMIN_PASSWORD` and `BROKER_PASSWORD` are
   generated for you.
4. **Apply**. The first build takes about 10 minutes (Docker image, contract compile). When the log shows
   `BlockExDSE is running`, open the service's `https://….onrender.com` address.

Every push to the deployed branch redeploys automatically, and the exchange continues from its last save.

## Step 3: staff sign-in

Online, the Admin and Broker demo buttons are hidden and the public demo passwords do not work. Sign in with
`admin@blockexdse.demo` or `broker@blockexdse.demo` and the password shown under the service's **Environment** page in
Render (`ADMIN_PASSWORD`, `BROKER_PASSWORD`). Investor demo accounts (Alice, Bob, Carol) and *Try it now* work as before.

## What is different online

- **Market bots** start switched off. An admin can switch them on (Admin > Market); they stop by themselves after
  30 minutes (`SIM_MAX_MIN`), because every bot trade is saved and replayed at each start.
- **The benchmark** is switched off: it sends thousands of test transactions. Run it on a local copy.
- **Validators 2 to 4** share one process (`--compact`) to fit in 512 MB. Each keeps its own key, port and checks.
- **The live board** (`/#board`) shows a QR code with the service's own https address.

## Start a fresh exchange

Saving keeps everything. To start over, stop the service (Render > Suspend), then in Atlas open
Database > Browse Collections and drop the database `blockexdse`, and resume. Or, with `MONGO_URL` set in a terminal:
`python edge/persist.py archive` (keeps the old data in collections named `old_…`).

## Saving on your own computer

`PERSIST_DIR=saved python run.py` saves to a folder instead of MongoDB; `MONGO_URL=… python run.py` uses a database.
Add `--compact` to use less memory. Without either variable nothing is saved, as in version 2.1.

## Limits

- The chain is still one Hardhat node inside the service: a practice chain, not a network of independent ledger nodes.
- Each start replays the saved transactions (about 3 ms each on a laptop; slower on the free CPU). A few thousand
  transactions take seconds to a few minutes.
- The free service may restart at any time; Render gives it about 30 seconds to stop, which the final save fits in.

// Hardhat + Mocha/Chai test suite for the BlockExDSE v2.2 settlement contract.
//
// Prerequisites to run this suite:
//   npm install --no-save @nomicfoundation/hardhat-ethers ethers chai
//   (or install @nomicfoundation/hardhat-toolbox and require it in hardhat.config.js)
//   Then run: npx hardhat test
//
// Note: These dev packages are not pinned in package.json so `npm ci` in CI stays lean;
// the end-to-end Python suites in scripts/ remain the default CI checks.

const { expect } = require("chai");
const { ethers } = require("hardhat");

describe("BlockExDSE v2.2", function () {
  const GP = ethers.encodeBytes32String("GP");
  const REF = 300n;
  const BAND_BPS = 875n; // ±8.75% (DSE slab for 201–500 BDT; allowed whole range 274..326)
  const RISK_NOTIONAL = 500_000n;
  const START_CASH = 2_000_000n;
  const START_SHARES = 2_500n;

  let contract, domain;
  let admin, compliance, outsider;
  let v1, v2, v3, v4;
  let buyer, seller;
  let nonceSeq = 1n;

  const nextNonce = () => nonceSeq++;
  const futureExpiry = async (sec = 3600) => {
    const blk = await ethers.provider.getBlock("latest");
    return BigInt(blk.timestamp) + BigInt(sec);
  };

  const ORDER_TYPES = {
    Order: [
      { name: "trader", type: "address" },
      { name: "ticker", type: "bytes32" },
      { name: "qty", type: "uint256" },
      { name: "price", type: "uint256" },
      { name: "side", type: "uint8" },
      { name: "otype", type: "uint8" },
      { name: "nonce", type: "uint256" },
      { name: "expiry", type: "uint256" },
    ],
  };

  const ATTEST_TYPES = {
    Attestation: [{ name: "batchRoot", type: "bytes32" }],
  };

  const CANCEL_TYPES = {
    Cancel: [{ name: "orderId", type: "uint256" }],
  };

  const WITHDRAW_TYPES = {
    Withdraw: [
      { name: "trader", type: "address" },
      { name: "amount", type: "uint256" },
      { name: "nonce", type: "uint256" },
      { name: "expiry", type: "uint256" },
    ],
  };

  async function makeOrder(signer, { ticker = GP, qty = 10n, price = REF, side = 0, otype = 0, nonce, expiry } = {}) {
    const o = {
      trader: signer.address,
      ticker,
      qty: BigInt(qty),
      price: BigInt(price),
      side,
      otype,
      nonce: nonce !== undefined ? BigInt(nonce) : nextNonce(),
      expiry: expiry !== undefined ? BigInt(expiry) : await futureExpiry(),
    };
    const sig = await signer.signTypedData(domain, ORDER_TYPES, o);
    return { order: o, sig };
  }

  async function attestBatch(orders, signers) {
    const hashes = [];
    for (const o of orders) hashes.push(await contract.hashOrder(o));
    const batchRoot = ethers.keccak256(ethers.concat(hashes));
    const sigs = [];
    for (const s of signers) sigs.push(await s.signTypedData(domain, ATTEST_TYPES, { batchRoot }));
    return ethers.concat(sigs);
  }

  async function placeSingle(traderSigner, validatorSigners, opts = {}, compSigner = null) {
    const { order, sig } = await makeOrder(traderSigner, opts);
    const attSigs = await attestBatch([order], validatorSigners);
    const compSig = compSigner
      ? await attestBatch([order], [compSigner])
      : "0x";
    return {
      order,
      sig,
      attSigs,
      compSig,
      txPromise: contract.placeOrders([order], [sig], attSigs, compSig),
    };
  }

  beforeEach(async function () {
    [admin, compliance, buyer, seller, outsider, v1, v2, v3, v4] = await ethers.getSigners();
    const Factory = await ethers.getContractFactory("BlockExDSE");
    contract = await Factory.deploy();
    await contract.waitForDeployment();

    const net = await ethers.provider.getNetwork();
    domain = {
      name: "BlockExDSE",
      version: "2",
      chainId: net.chainId,
      verifyingContract: await contract.getAddress(),
    };

    await contract.setValidators([v1.address, v2.address, v3.address, v4.address]);
    await contract.setCompliance(compliance.address);
    await contract.setRiskNotional(RISK_NOTIONAL);
    await contract.setTicker(GP, REF, BAND_BPS);
    await contract.registerTrader(buyer.address, START_CASH);
    await contract.registerTrader(seller.address, START_CASH);
    await contract.creditShares(seller.address, GP, START_SHARES);
  });

  describe("RACD risk scoring", function () {
    it("scores routine orders below 5000 (tier 0)", async function () {
      const score = await contract.riskScore(GP, 10n, REF, 0);
      expect(score).to.be.lt(5000n);
      expect(await contract.riskTier(GP, 10n, REF, 0)).to.equal(0);
    });

    it("escalates large orders (tier 1)", async function () {
      const score = await contract.riskScore(GP, 1700n, REF, 0);
      expect(score).to.be.gte(5000n);
      expect(await contract.riskTier(GP, 1700n, REF, 0)).to.equal(1);
    });

    it("escalates orders far from reference price (tier 1)", async function () {
      const score = await contract.riskScore(GP, 1n, 320n, 0);
      expect(score).to.be.gte(5000n);
      expect(await contract.riskTier(GP, 1n, 320n, 0)).to.equal(1);
    });
  });

  describe("Split orders (B-05)", function () {
    it("needs 4 approvals once a trader's recent orders add up to a risky value", async function () {
      await contract.setRiskWindow(600n);
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 900n })).txPromise;      // 270,000: routine
      const second = await placeSingle(buyer, [v1, v2, v3], { qty: 900n });         // 540,000 in total
      await expect(second.txPromise).to.be.revertedWith("quorum not reached for escalated order");
      await (await placeSingle(buyer, [v1, v2, v3, v4], { qty: 900n })).txPromise;

      await ethers.provider.send("evm_increaseTime", [1200]);                       // two windows later
      await ethers.provider.send("evm_mine", []);
      await expect((await placeSingle(buyer, [v1, v2, v3], { qty: 900n })).txPromise).to.emit(contract, "OrderPlaced");
    });
  });

  describe("Two reviewers (B-12)", function () {
    it("refuses one reviewer key alone and accepts both together", async function () {
      const reviewer2 = (await ethers.getSigners())[9];
      await contract.setSecondReviewer(reviewer2.address);
      const { order, sig } = await makeOrder(buyer, { qty: 1700n });
      const attSigs = await attestBatch([order], [v1, v2, v3]);
      const one = await attestBatch([order], [compliance]);
      const twice = await attestBatch([order], [compliance, compliance]);
      const both = await attestBatch([order], [compliance, reviewer2]);
      for (const bad of [one, twice]) {
        await expect(contract.placeOrders([order], [sig], attSigs, bad))
          .to.be.revertedWith("quorum not reached for escalated order");
      }
      await expect(contract.placeOrders([order], [sig], attSigs, both)).to.emit(contract, "OrderAttested");
      await expect(contract.setSecondReviewer(compliance.address)).to.be.revertedWith("reviewers must differ");
    });
  });

  describe("Consensus & security checks", function () {
    it("accepts a valid routine order with 3 of 4 validators and locks cash", async function () {
      const { txPromise } = await placeSingle(buyer, [v1, v2, v3], { qty: 10n, price: REF, side: 0 });
      await expect(txPromise).to.emit(contract, "OrderPlaced");
      expect(await contract.lockedCash(buyer.address)).to.equal(10n * REF);
      expect(await contract.cash(buyer.address)).to.equal(START_CASH - 10n * REF);
    });

    it("rejects unverified traders even with 4 valid validator signatures", async function () {
      const { txPromise } = await placeSingle(outsider, [v1, v2, v3, v4], { qty: 10n, price: REF, side: 0 });
      await expect(txPromise).to.be.revertedWith("trader not KYC verified");
    });

    it("rejects a forged investor signature even with 4 validator signatures", async function () {
      const forgedOrder = {
        trader: buyer.address,
        ticker: GP,
        qty: 10n,
        price: REF,
        side: 0,
        otype: 0,
        nonce: nextNonce(),
        expiry: await futureExpiry(),
      };
      const badSig = await outsider.signTypedData(domain, ORDER_TYPES, forgedOrder);
      const attSigs = await attestBatch([forgedOrder], [v1, v2, v3, v4]);
      await expect(contract.placeOrders([forgedOrder], [badSig], attSigs, "0x"))
        .to.be.revertedWith("bad trader signature");
    });

    it("rejects insufficient quorum on routine orders (1 or 2 sigs)", async function () {
      const { txPromise } = await placeSingle(buyer, [v1], { qty: 10n, price: REF, side: 0 });
      await expect(txPromise).to.be.revertedWith("quorum not reached");
    });

    it("rejects duplicate validator signatures", async function () {
      const { txPromise } = await placeSingle(buyer, [v1, v1, v1], { qty: 10n, price: REF, side: 0 });
      await expect(txPromise).to.be.revertedWith("duplicate validator signature");
    });

    it("rejects unknown validator signatures", async function () {
      const { txPromise } = await placeSingle(buyer, [v1, v2, outsider], { qty: 10n, price: REF, side: 0 });
      await expect(txPromise).to.be.revertedWith("unknown validator");
    });

    it("prevents downgrading an escalated order to 3 validator signatures", async function () {
      const { txPromise } = await placeSingle(buyer, [v1, v2, v3], { qty: 1700n, price: REF, side: 0 });
      await expect(txPromise).to.be.revertedWith("quorum not reached for escalated order");
    });

    it("accepts an escalated order with 4 validators", async function () {
      const { txPromise } = await placeSingle(buyer, [v1, v2, v3, v4], { qty: 1700n, price: REF, side: 0 });
      await expect(txPromise).to.emit(contract, "OrderAttested");
    });

    it("accepts an escalated order with 3 validators + 1 compliance reviewer", async function () {
      const { txPromise } = await placeSingle(buyer, [v1, v2, v3], { qty: 1700n, price: REF, side: 0 }, compliance);
      await expect(txPromise).to.emit(contract, "OrderAttested");
    });

    it("rejects replayed nonces, expired orders, and out-of-band prices", async function () {
      const fixedNonce = nextNonce();
      const first = await placeSingle(buyer, [v1, v2, v3], { qty: 1n, price: REF, side: 0, nonce: fixedNonce });
      await first.txPromise;

      const replay = await placeSingle(buyer, [v1, v2, v3], { qty: 1n, price: REF, side: 0, nonce: fixedNonce });
      await expect(replay.txPromise).to.be.revertedWith("nonce already used");

      const expired = await placeSingle(buyer, [v1, v2, v3, v4], {
        qty: 1n,
        price: REF,
        side: 0,
        expiry: (await futureExpiry(-60)),
      });
      await expect(expired.txPromise).to.be.revertedWith("order expired");

      const outOfBand = await placeSingle(buyer, [v1, v2, v3, v4], { qty: 1n, price: 350n, side: 0 });
      await expect(outOfBand.txPromise).to.be.revertedWith("price outside band");
    });
  });

  describe("Matching, settlement, cancellation, and hash anchoring", function () {
    it("matches a crossing pair at the resting price, refunds price improvement, and anchors once", async function () {
      await (await placeSingle(seller, [v1, v2, v3], { qty: 10n, price: 295n, side: 1 })).txPromise;
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 10n, price: 300n, side: 0 })).txPromise;

      await expect(contract.matchOrders(2n, 1n))
        .to.emit(contract, "TradeSettled")
        .withArgs(1n, 2n, 1n, 10n, 295n);

      expect(await contract.cash(buyer.address)).to.equal(START_CASH - 10n * 295n);
      expect(await contract.cash(seller.address)).to.equal(START_CASH + 10n * 295n);
      expect(await contract.holdings(buyer.address, GP)).to.equal(10n);
      expect(await contract.lockedCash(buyer.address)).to.equal(0n);
      expect(await contract.lockedShares(seller.address, GP)).to.equal(0n);

      const recHash = ethers.keccak256(ethers.toUtf8Bytes("off-chain-trade-1"));
      await expect(contract.anchorHash(1n, recHash)).to.emit(contract, "HashAnchored").withArgs(1n, recHash);
      await expect(contract.anchorHash(1n, recHash)).to.be.revertedWith("already anchored");
    });
    
    it("refuses to match an order after it has expired (B-03)", async function () {
      await (await placeSingle(seller, [v1, v2, v3], { qty: 10n, price: 300n, side: 1, expiry: await futureExpiry(60) })).txPromise;
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 10n, price: 300n, side: 0 })).txPromise;
      await ethers.provider.send("evm_increaseTime", [120]);
      await ethers.provider.send("evm_mine", []);
      await expect(contract.matchOrders(2n, 1n)).to.be.revertedWith("order expired");
    });

    it("rejects self-trading", async function () {
      await contract.creditShares(buyer.address, GP, 50n);
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 5n, price: 300n, side: 1 })).txPromise;
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 5n, price: 300n, side: 0 })).txPromise;
      await expect(contract.matchOrders(2n, 1n)).to.be.revertedWith("self trade");
    });

    it("requires investor signature to cancel a live limit order and unlocks funds", async function () {
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 10n, price: 290n, side: 0 })).txPromise;
      const badCancelSig = await outsider.signTypedData(domain, CANCEL_TYPES, { orderId: 1n });
      await expect(contract.cancelOrder(1n, badCancelSig)).to.be.revertedWith("cancel not signed by the trader");

      const okCancelSig = await buyer.signTypedData(domain, CANCEL_TYPES, { orderId: 1n });
      await expect(contract.cancelOrder(1n, okCancelSig)).to.emit(contract, "OrderCancelled").withArgs(1n, 10n);
      expect(await contract.lockedCash(buyer.address)).to.equal(0n);
      expect(await contract.cash(buyer.address)).to.equal(START_CASH);
    });
  });

  describe("Frozen accounts", function () {
    it("only the admin can freeze, and a frozen account cannot order, trade or withdraw", async function () {
      await expect(contract.connect(outsider).setFrozen(buyer.address, true)).to.be.revertedWith("not admin");
      await contract.creditShares(seller.address, GP, 50n);
      await (await placeSingle(seller, [v1, v2, v3], { qty: 5n, price: 300n, side: 1 })).txPromise;
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 5n, price: 300n, side: 0 })).txPromise;
      await expect(contract.setFrozen(buyer.address, true)).to.emit(contract, "AccountFrozen").withArgs(buyer.address, true);

      await expect((await placeSingle(buyer, [v1, v2, v3], { qty: 1n, price: 300n, side: 0 })).txPromise)
        .to.be.revertedWith("account frozen");
      await expect(contract.matchOrders(2n, 1n)).to.be.revertedWith("account frozen");
      const req = { trader: buyer.address, amount: 10n, nonce: nextNonce(), expiry: await futureExpiry() };
      const sig = await buyer.signTypedData(domain, WITHDRAW_TYPES, req);
      await expect(contract.withdrawCash(req.trader, req.amount, req.nonce, req.expiry, sig))
        .to.be.revertedWith("account frozen");

      await contract.setFrozen(buyer.address, false);
      await expect(contract.matchOrders(2n, 1n)).to.emit(contract, "TradeSettled");
    });
  });

  describe("Changing a resting order", function () {
    it("replaces it in one transaction, or leaves it untouched", async function () {
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 10n, price: 290n, side: 0 })).txPromise;
      const cancelSig = await buyer.signTypedData(domain, CANCEL_TYPES, { orderId: 1n });
      const replace = async (fields, sig = cancelSig) => {
        const { order, sig: traderSig } = await makeOrder(buyer, fields);
        const att = await attestBatch([order], [v1, v2, v3]);
        return contract.replaceOrder(1n, sig, [order], [traderSig], att, "0x");
      };

      await expect(replace({ qty: 1n, price: 1000n })).to.be.revertedWith("price outside band");
      await expect(replace({ side: 1 })).to.be.revertedWith("replacement does not match the order");
      const other = await outsider.signTypedData(domain, CANCEL_TYPES, { orderId: 1n });
      await expect(replace({}, other)).to.be.revertedWith("cancel not signed by the trader");
      expect(await contract.lockedCash(buyer.address)).to.equal(2900n);

      await expect(await replace({ qty: 20n, price: 300n })).to.emit(contract, "OrderCancelled").withArgs(1n, 10n);
      expect(await contract.lockedCash(buyer.address)).to.equal(6000n);
      expect((await contract.getOrder(2n)).remaining).to.equal(20n);
      expect((await contract.getOrder(1n)).remaining).to.equal(0n);
    });
  });

  describe("Price step", function () {
    it("refuses a price that is not on the step, and the step cannot change once orders exist", async function () {
      await contract.setTickSize(10n);
      await expect((await placeSingle(buyer, [v1, v2, v3], { qty: 1n, price: 305n, side: 0 })).txPromise).to.be.revertedWith("price not on tick");
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 1n, price: 300n, side: 0 })).txPromise;
      await expect(contract.setTickSize(1n)).to.be.revertedWith("tick is fixed once orders exist");
    });
  });

  describe("Batch auction", function () {
    let buyer2;
    const later = async () => { await ethers.provider.send("evm_increaseTime", [2]); await ethers.provider.send("evm_mine", []); };
    const place = async (who, opts) => (await (await placeSingle(who, [v1, v2, v3], opts)).txPromise).wait();

    beforeEach(async function () {
      buyer2 = outsider;
      await contract.registerTrader(buyer2.address, START_CASH);
      await contract.setAuctionInterval(1n);
    });

    it("turns continuous matching off and can be run by anyone, but not twice within the interval", async function () {
      await place(seller, { qty: 5n, price: 300n, side: 1 });
      await place(buyer, { qty: 5n, price: 300n, side: 0 });
      await expect(contract.matchOrders(2n, 1n)).to.be.revertedWith("auction market");
      await expect(contract.setAuctionInterval(5n)).to.be.revertedWith("matching mode is fixed once orders exist");
      await (await contract.connect(v1).runAuction(GP)).wait();
      expect((await contract.getOrder(1n)).remaining).to.equal(0n);
      await expect(contract.runAuction(GP)).to.be.revertedWith("too early");
    });

    it("trades everything at one price, whatever order the orders arrived in", async function () {
      await place(seller, { qty: 10n, price: 298n, side: 1 });
      await place(buyer, { qty: 5n, price: 299n, side: 0 });
      await place(buyer2, { qty: 10n, price: 305n, side: 0 });   // arrives last, offers most
      await later();
      await expect(contract.runAuction(GP)).to.emit(contract, "AuctionCleared");
      expect((await contract.getOrder(3n)).remaining).to.equal(0n);
      expect((await contract.getOrder(2n)).remaining).to.equal(5n);
      const t = await contract.getTrade(1n);
      expect(t.price >= 298n && t.price <= 305n).to.equal(true);
      expect(await contract.holdings(buyer2.address, GP)).to.equal(10n);
    });

    it("orders equal prices by the salted hash, not by arrival", async function () {
      await place(seller, { qty: 5n, price: 300n, side: 1 });
      await place(buyer, { qty: 5n, price: 300n, side: 0 });
      await place(buyer2, { qty: 5n, price: 300n, side: 0 });
      await later();
      const salt = (await ethers.provider.getBlock("latest")).hash;
      const key = async (id) => BigInt(ethers.keccak256(ethers.AbiCoder.defaultAbiCoder().encode(
        ["bytes32", "bytes32"], [(await contract.getOrder(id)).orderHash, salt])));
      const winner = (await key(2n)) < (await key(3n)) ? 2n : 3n;
      await (await contract.runAuction(GP)).wait();
      expect((await contract.getTrade(1n)).buyId).to.equal(winner);
    });

    it("cancels what is left of a market order, and never matches a trader with themselves", async function () {
      await contract.creditShares(buyer.address, GP, 10n);
      await place(buyer, { qty: 5n, price: 300n, side: 1 });
      await place(buyer, { qty: 5n, price: 326n, side: 0, otype: 1 });
      await later();
      await (await contract.runAuction(GP)).wait();
      expect((await contract.getOrder(2n)).status).to.equal(3n);
      expect((await contract.getOrder(1n)).remaining).to.equal(5n);
      expect(await contract.lockedCash(buyer.address)).to.equal(0n);
    });

    it("limits the open orders per stock and frees the places of expired ones", async function () {
      this.timeout(120000);
      const max = Number(await contract.MAX_BOOK());
      const soon = BigInt((await ethers.provider.getBlock("latest")).timestamp) + 600n;
      for (let i = 0; i < max; i++) await place(seller, { qty: 1n, price: 300n, side: 1, expiry: soon });
      const extra = await placeSingle(buyer, [v1, v2, v3], { qty: 1n, price: 300n, side: 0 });
      await expect(extra.txPromise).to.be.revertedWith("auction book is full");

      await ethers.provider.send("evm_increaseTime", [700]); await ethers.provider.send("evm_mine", []);
      await (await contract.runAuction(GP)).wait();
      await place(buyer, { qty: 1n, price: 300n, side: 0 });
    });
  });

  describe("Commission", function () {
    it("charges both sides, keeps nothing locked after partial fills, and returns it on cancel", async function () {
      await expect(contract.setFeeBps(201n)).to.be.revertedWith("fee too high");
      await contract.setFeeBps(40n);
      await (await placeSingle(buyer, [v1, v2, v3], { qty: 10n, price: 301n, side: 0 })).txPromise;
      expect(await contract.lockedCash(buyer.address)).to.equal(3022n);          // 3010 + 12
      await expect(contract.setFeeBps(0n)).to.be.revertedWith("fee is fixed once orders exist");
      for (const id of [2n, 3n]) {
        await (await placeSingle(seller, [v1, v2, v3], { qty: 3n, price: 299n, side: 1 })).txPromise;
        await contract.matchOrders(1n, id);
      }
      // two fills of 3 at the resting price 301: value 903, commission 3 on each side
      expect(await contract.cash(seller.address)).to.equal(START_CASH + 2n * (903n - 3n));
      expect(await contract.feesCollected()).to.equal(12n);
      const sig = await buyer.signTypedData(domain, CANCEL_TYPES, { orderId: 1n });
      await contract.cancelOrder(1n, sig);
      expect(await contract.lockedCash(buyer.address)).to.equal(0n);
      expect(await contract.cash(buyer.address)).to.equal(START_CASH - 2n * (903n + 3n));
    });
  });

  describe("Wallet (deposit and signed withdrawal)", function () {
    it("deposits cash and allows signed withdrawal only from free cash", async function () {
      await expect(contract.depositCash(buyer.address, 50_000n))
        .to.emit(contract, "CashDeposited")
        .withArgs(buyer.address, 50_000n);

      await (await placeSingle(buyer, [v1, v2, v3], { qty: 100n, price: 300n, side: 0 })).txPromise;
      const freeCash = await contract.cash(buyer.address);

      const badReq = { trader: buyer.address, amount: freeCash + 1n, nonce: nextNonce(), expiry: await futureExpiry() };
      const badSig = await buyer.signTypedData(domain, WITHDRAW_TYPES, badReq);
      await expect(contract.withdrawCash(badReq.trader, badReq.amount, badReq.nonce, badReq.expiry, badSig))
        .to.be.revertedWith("insufficient free cash");

      const req = { trader: buyer.address, amount: 10_000n, nonce: nextNonce(), expiry: await futureExpiry() };
      const sig = await buyer.signTypedData(domain, WITHDRAW_TYPES, req);
      await expect(contract.withdrawCash(req.trader, req.amount, req.nonce, req.expiry, sig))
        .to.emit(contract, "CashWithdrawn")
        .withArgs(buyer.address, 10_000n);

      await expect(contract.withdrawCash(req.trader, req.amount, req.nonce, req.expiry, sig))
        .to.be.revertedWith("nonce already used");
    });
  });
});

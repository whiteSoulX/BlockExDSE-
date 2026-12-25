/** Minimal Hardhat config: compile + local node only (deploy is done from Python).
 *  BLOCK_TIME_MS=500 makes the local chain mine one block every 500 ms (like a real chain) instead of instantly. */
// plugins for the contract tests; skipped when not installed, so the app still starts without them
for (const plugin of ["@nomicfoundation/hardhat-ethers", "@nomicfoundation/hardhat-chai-matchers"]) {
  try { require(plugin); } catch (e) { if (e.code !== "MODULE_NOT_FOUND") throw e; }
}
const bt = parseInt(process.env.BLOCK_TIME_MS || "0", 10);
module.exports = {
  solidity: {
    version: "0.8.20",
    settings: { optimizer: { enabled: true, runs: 200 }, evmVersion: "paris" },
  },
  networks: {
    hardhat: {
      chainId: 31337,
      // without this the local chain's clock runs one second ahead per block when blocks come faster than one a second,
      // and signed orders would then look expired to the contract
      allowBlocksWithSameTimestamp: true,
      // v2.2: when a saved chain is restored, the new chain starts at the saved chain's first block time (see edge/chain_relay.py)
      ...(process.env.HH_INITIAL_DATE ? { initialDate: process.env.HH_INITIAL_DATE } : {}),
      mining: bt > 0 ? { auto: false, interval: bt } : { auto: true },
    },
  },
};

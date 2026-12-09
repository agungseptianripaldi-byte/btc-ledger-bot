# BTC Ledger strategy

Goal: finish the 72-hour final window with the most BTC, where the score
also penalises the worst drawdown. Fees are 0.3% per side, so the bot
trades rarely and only on a confirmed trend against BTC.

- Assets: ETH, SOL, RAY (15-minute candles, prices in pBTC).
- Internal ledger simulation: the bot tracks its own BTC balance,
  positions, pending orders (filled at the next candle open), and the
  0.3% fee exactly as the harness defines them, so position sizing is
  based on real total holdings.
- Entry (30-40% of holdings): EMA8 above EMA32 by at least 0.2%,
  close above EMA32, 4-hour momentum above +1.2% (enough to clear the
  ~0.6% round-trip fee), recent volatility below a spike threshold,
  total exposure capped, 8-step cooldown after an exit.
- Exit (full position): stop-loss at -2.5% from entry, trailing exit
  2% below the peak close since entry, or trend break (EMA8 below
  EMA32) while profit is under 1%. Everything is closed near the end
  of the 288-step window.
- Eligibility: if no trade has filled by step 200, one 20% ETH buy is
  placed so the entry has at least one filled trade.
- Fully deterministic: no randomness, no network, stdlib only.

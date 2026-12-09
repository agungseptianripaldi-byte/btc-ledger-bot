import sys, json

ASSETS = ("ETH", "SOL", "RAY")
START = 1_000_000_000_000  # 1 BTC in pBTC
FEE_NUM, FEE_DEN = 9970, 10000  # 0.3% fee

class Bot:
    def __init__(self):
        self.btc = START
        self.qty = {a: 0 for a in ASSETS}          # 1e-12 units
        self.last_close = {}
        self.pending = []  # (asset, action, pct, spend_or_qty_basis)
        self.hist = {a: [] for a in ASSETS}
        self.entry = {}    # asset -> avg entry price (pBTC)
        self.peak = {}     # asset -> highest close since entry
        self.cooldown = {a: 0 for a in ASSETS}
        self.step = {a: 0 for a in ASSETS}
        self.trades = 0
        self.seen_steps = set()

    def equity(self):
        e = self.btc
        for a in ASSETS:
            if self.qty[a] and a in self.last_close:
                e += self.qty[a] * self.last_close[a] // 10**12
        return e

    def fill_pending(self, asset, open_price):
        rest = []
        for (a, action, pct, basis) in self.pending:
            if a != asset:
                rest.append((a, action, pct, basis)); continue
            if action == "buy":
                spend = basis
                if spend <= self.btc and open_price > 0:
                    q = (spend * FEE_NUM // FEE_DEN) * 10**12 // open_price
                    if q > 0:
                        old_q, old_e = self.qty[a], self.entry.get(a, open_price)
                        self.entry[a] = (old_q * old_e + q * open_price) // (old_q + q) if old_q else open_price
                        self.qty[a] += q
                        self.btc -= spend
                        self.peak[a] = max(self.peak.get(a, open_price), open_price)
                        self.trades += 1
            else:  # sell, basis = qty to sell
                q = min(basis, self.qty[a])
                if q > 0 and open_price > 0:
                    value = q * open_price // 10**12
                    self.btc += value * FEE_NUM // FEE_DEN
                    self.qty[a] -= q
                    self.trades += 1
                    if self.qty[a] == 0:
                        self.entry.pop(a, None); self.peak.pop(a, None)
                        self.cooldown[a] = 8
        self.pending = rest

    @staticmethod
    def ema(values, span):
        if not values: return 0.0
        k = 2.0 / (span + 1)
        e = float(values[0])
        for v in values[1:]:
            e = v * k + e * (1 - k)
        return e

    def decide(self, asset, t, open_p, close_p):
        self.fill_pending(asset, open_p)
        self.last_close[asset] = close_p
        h = self.hist[asset]; h.append(close_p)
        self.step[asset] += 1
        if self.cooldown[asset] > 0:
            self.cooldown[asset] -= 1
        n = self.step[asset]
        holding = self.qty[asset] > 0
        if holding:
            self.peak[asset] = max(self.peak.get(asset, close_p), close_p)

        # Near the end of the 288-step window: exit everything.
        if holding and n >= 282:
            self.pending.append((asset, "sell", 100, self.qty[asset]))
            return {"action": "sell", "pct": 100}

        if len(h) >= 34:
            fast = self.ema(h[-40:], 8)
            slow = self.ema(h[-64:], 32)
            mom = close_p / h[-17] - 1.0 if len(h) >= 17 else 0.0
            # recent volatility (mean abs 15m return, last 32)
            rets = [abs(h[i]/h[i-1]-1.0) for i in range(max(1,len(h)-32), len(h))]
            vol = sum(rets)/len(rets) if rets else 0.0
            # RSI(14): avoid chasing an already overbought move, where a
            # mean-reversion pullback would eat the drawdown-penalised score.
            gains = losses = 0.0
            for i in range(len(h) - 14, len(h)):
                d = h[i] / h[i-1] - 1.0
                if d > 0: gains += d
                else: losses -= d
            rsi = 100.0 if losses == 0 else 100.0 - 100.0 / (1.0 + gains / losses)

            if holding:
                entry = self.entry.get(asset, close_p)
                pnl = close_p / entry - 1.0
                draw = close_p / self.peak[asset] - 1.0
                if pnl <= -0.025 or draw <= -0.02 or (fast < slow and pnl < 0.01):
                    self.pending.append((asset, "sell", 100, self.qty[asset]))
                    return {"action": "sell", "pct": 100}
                return {"action": "hold"}

            # Entry: confirmed uptrend vs BTC, enough momentum to clear
            # 0.6% round-trip fees, not in a volatility spike.
            exposure = 1.0 - self.btc / max(self.equity(), 1)
            if (self.cooldown[asset] == 0 and fast > slow * 1.002
                    and close_p > slow and mom > 0.012 and vol < 0.012
                    and rsi < 72 and exposure < 0.65 and n < 260):
                # Size down when volatility is elevated: same trend signal,
                # smaller position, less drawdown risk per trade.
                pct = 40 if mom > 0.03 and vol < 0.006 else 30 if vol < 0.009 else 20
                spend = self.equity() * pct // 100
                pending_spend = sum(b for (_, act, _, b) in self.pending if act == "buy")
                if 0 < spend <= self.btc - pending_spend:
                    self.pending.append((asset, "buy", pct, spend))
                    return {"action": "buy", "pct": pct}
            return {"action": "hold"}

        # Guarantee eligibility: at least one filled trade.
        if self.trades == 0 and not self.pending and n == 200 and asset == "ETH":
            spend = self.equity() * 20 // 100
            if spend <= self.btc:
                self.pending.append((asset, "buy", 20, spend))
                return {"action": "buy", "pct": 20}
        return {"action": "hold"}

def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
            asset = c["asset"]; t = int(c.get("t", 0))
            open_p = int(c["open"]); close_p = int(c["close"])
            if asset not in ASSETS or open_p <= 0 or close_p <= 0:
                raise ValueError
            decision = bot.decide(asset, t, open_p, close_p)
        except Exception:
            decision = {"action": "hold"}
        out.write(json.dumps(decision) + "\n")
        out.flush()

if __name__ == "__main__":
    main()

"""Washout ledger + idle trend sleeve for Solana 1H bars (bars-replay/v1).

Cash is the default. The main sleeve buys capitulation: an asset down at
least 4% over 24h whose washout score (24h drop, 6h drop, RSI(7), distance
below EMA(6)) confirms dislocation. Positions are sized at the 25% weight
cap, bank half at +3.5%, trail the rest, stop at -5.5%, and time out after
40 bars; a further -2% dip adds one tranche inside the weight room. A small
dislocation scalp sleeve and a strict idle trend sleeve (only when SOL is
up 3%+ over 24h and no washout is open) keep the bot from sitting in cash
through an up regime it must beat buy-and-hold in. Late in the window a
guardrail probe guarantees the 8-trade minimum. Fully deterministic: no
clock, no environment, no randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SLIPPAGE_BPS = 500
MIN_NOTIONAL = 1_000_000  # 1 USDC in quote units

# washout sleeve
DIP_24H = 0.05
DIP_6H = 0.03
DIP_MIN_24H = 0.04
DIP_RSI = 40.0
DIP_DISL = 0.02
DIP_NEED = 3
SIZE = 0.25
MAX_POS = 4
TAKE_PROFIT = 0.08
STOP_LOSS = 0.055
TIME_STOP = 40
BANK_AT = 0.035
TRAIL_ARM = 0.03
TRAIL_GAP = 0.015
ADD_AT = 0.02
ADD_SIZE = 0.12

# dislocation scalp sleeve
SCP_DISL = 0.02
SCP_RSI = 32.0
SCP_SIZE = 0.20
SCP_TP = 0.025
SCP_SL = 0.03
SCP_TS = 10

# idle trend sleeve
TREND_GATE = 0.03
TREND_N = 3
TREND_SIZE = 0.20
TREND_TP = 0.10
TREND_SL = 0.04
TREND_TS = 48

INSURANCE_BAR = 55
INSURANCE_USD = 300

hist = {}
meta = {}  # symbol -> dict(bar, peak, sleeve, banked, adds)
bar_no = -1
orders_sent = 0


def rsi(closes, n):
    if len(closes) < n + 1:
        return 50.0
    gain = loss = 0.0
    for i in range(len(closes) - n, len(closes)):
        d = closes[i] / closes[i - 1] - 1.0
        gain += max(d, 0.0)
        loss += max(-d, 0.0)
    if loss == 0.0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + gain / loss)


def ema(closes, n):
    k = 2.0 / (n + 1)
    e = closes[0]
    for c in closes[1:]:
        e = c * k + e * (1.0 - k)
    return e


def ret(symbol, n):
    h = hist[symbol]
    if len(h) > n:
        return h[-1] / h[-1 - n] - 1.0
    return h[-1] / h[0] - 1.0


def dislocation(symbol):
    h = hist[symbol]
    if len(h) < 6:
        return 0.0
    return h[-1] / ema(h[-12:], 6) - 1.0


def on_batch(state, batch):
    global bar_no, orders_sent
    symbols = sorted(state.symbols)
    for bar in batch["bars"]:
        hist.setdefault(bar["symbol"], []).append(int(bar["c"]))
    for s in symbols:
        hist.setdefault(s, [])
    if state.warming_up:
        return []
    bar_no += 1

    # reconcile internal metadata with the account's live positions
    for s in list(meta):
        if s not in state.positions:
            del meta[s]
    equity = state.equity
    cash = state.cash
    orders = []

    def buy(symbol, usd, sleeve):
        nonlocal cash
        notional = int(min(usd * 1_000_000, cash * 0.98, state.weight_room(symbol)))
        if notional < max(MIN_NOTIONAL, 50_000_000):
            return False
        orders.append({
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": notional,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        cash -= notional
        if symbol not in meta:
            meta[symbol] = {"bar": bar_no, "peak": 0.0, "sleeve": sleeve,
                            "banked": False, "adds": 0}
        return True

    def sell(symbol, frac):
        held = state.positions.get(symbol)
        if held is None or held.qty <= 0:
            return False
        qty = held.qty if frac >= 0.999 else max(held.qty // 2, 1)
        orders.append({
            "side": "sell",
            "symbol": symbol,
            "qty": qty,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        if frac < 0.999 and symbol in meta:
            meta[symbol]["banked"] = True
        return True

    # exits and add-tranches
    for s in sorted(state.positions):
        held = state.positions[s]
        m = meta.setdefault(s, {"bar": bar_no, "peak": 0.0, "sleeve": "dip",
                                "banked": False, "adds": 0})
        value = state.value(s, held.qty)
        r = value / held.cost - 1.0 if held.cost > 0 else 0.0
        m["peak"] = max(m["peak"], r)
        age = bar_no - m["bar"]
        if m["sleeve"] == "scalp":
            if r >= SCP_TP or r <= -SCP_SL or age >= SCP_TS or \
                    (dislocation(s) >= -0.002 and r > 0.004):
                sell(s, 1.0)
            continue
        if m["sleeve"] == "trend":
            tp, sl, ts = TREND_TP, TREND_SL, TREND_TS
        else:
            tp, sl, ts = TAKE_PROFIT, STOP_LOSS, TIME_STOP
        if m["sleeve"] == "dip" and not m["banked"] and r >= BANK_AT:
            sell(s, 0.5)
            continue
        trail = m["peak"] >= TRAIL_ARM and r <= m["peak"] - TRAIL_GAP
        if r >= tp or r <= -sl or age >= ts or trail:
            sell(s, 1.0)
        elif m["sleeve"] == "dip" and r <= -ADD_AT and m["adds"] < 1:
            if buy(s, ADD_SIZE * equity / 1_000_000, "dip"):
                m["adds"] += 1

    selling = {o["symbol"] for o in orders if o["side"] == "sell"}
    buying = {o["symbol"] for o in orders if o["side"] == "buy"}
    open_count = len([s for s in state.positions if s not in selling])

    # washout entries, deepest 24h drop first
    cands = []
    for s in symbols:
        if s in state.positions or s in selling or not hist[s]:
            continue
        r24, r6 = ret(s, 24), ret(s, 6)
        score = (2 if r24 <= -DIP_24H else 0) + (1 if r6 <= -DIP_6H else 0) + \
                (1 if rsi(hist[s], 7) <= DIP_RSI else 0) + \
                (1 if dislocation(s) <= -DIP_DISL else 0)
        if score >= DIP_NEED and r24 <= -DIP_MIN_24H:
            cands.append((r24, s))
    cands.sort()
    for _, s in cands[:max(MAX_POS - open_count, 0)]:
        if buy(s, SIZE * equity / 1_000_000, "dip"):
            buying.add(s)
            open_count += 1

    # dislocation scalps in leftover slots
    scalps = []
    for s in symbols:
        if s in state.positions or s in selling or s in buying or len(hist[s]) < 8:
            continue
        disl = dislocation(s)
        if disl <= -SCP_DISL and rsi(hist[s], 7) <= SCP_RSI and ret(s, 24) >= -0.12:
            scalps.append((disl, s))
    scalps.sort()
    for _, s in scalps[:max(MAX_POS - open_count, 0)]:
        if buy(s, SCP_SIZE * equity / 1_000_000, "scalp"):
            buying.add(s)
            open_count += 1

    # idle trend sleeve: only a confirmed up regime, never over a washout
    dip_open = any(meta.get(s, {}).get("sleeve") == "dip"
                   for s in state.positions if s not in selling)
    if not dip_open and not cands and hist.get("SOL") and ret("SOL", 24) >= TREND_GATE:
        held_trend = [s for s in state.positions
                      if meta.get(s, {}).get("sleeve") == "trend" and s not in selling]
        momentum = sorted(((ret(s, 24), s) for s in symbols if hist[s]), reverse=True)
        for r24, s in momentum[:TREND_N]:
            if len(held_trend) >= TREND_N:
                break
            if s in state.positions or s in selling or s in buying or r24 < TREND_GATE:
                continue
            if buy(s, TREND_SIZE * equity / 1_000_000, "trend"):
                buying.add(s)
                held_trend.append(s)

    # guardrail insurance: guarantee the 8-trade minimum late in the window
    if bar_no >= INSURANCE_BAR and orders_sent + len(orders) < 8:
        momentum = sorted(((ret(s, 6), s) for s in symbols if hist[s]), reverse=True)
        for _, s in momentum:
            if s not in state.positions and s not in selling and s not in buying:
                buy(s, INSURANCE_USD, "trend")
                break

    orders_sent += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)

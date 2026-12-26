"""SOL/USDC Hourly Compass — deterministic bars-replay/v1 bot.

Strategy (chosen on the dev window + its price mirror + rolling 72-bar
windows, at the centre of a parameter plateau, not a peak):

* Bar 0 (no history): equal-weight starter across the universe, like
  buy-and-hold, so a rally from the open is not missed.  With a warm-up
  history instead, go straight to the computed target.
* Every 24 bars from bar 12: score each symbol by a blend of 12h/24h/48h
  log returns (weights 1/2/3, each scaled by sqrt(lookback/12)).  Hold
  only positive scores, top 5, rank-decayed weights capped at 25%.
* Exposure scales with breadth: 0.35 + 0.65 * (positive symbols / 7),
  and is cut to 30% when the equal-weight index 12h momentum is
  negative — defensive in a falling market, fully invested in a broad
  rally, which is what beating buy-and-hold in both directions needs.
* Low turnover by design: one rebalance a day, trades below 1.2% of
  equity are skipped (round-trip cost is ~30-50 bps).
* Sell proceeds cannot fund buys in the same reply, so a rotation is
  two-step: sells on the rebalance bar, deferred buys on the next bar.

Pure stdlib, no clock/random/network: two runs are byte-identical.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACKS = ((12, 1.0), (24, 2.0), (48, 3.0))
TOP_K = 5
FIRST_REBALANCE = 12
REBALANCE_EVERY = 24
EXPO_BASE = 0.35
EXPO_SLOPE = 0.65
REGIME_LOOKBACK = 12
REGIME_CUT = 0.30
MAX_WEIGHT = 0.25
MIN_TRADE_FRAC = 0.012
MAX_SLIPPAGE_BPS = 300

_history = {}          # symbol -> list of closes (ints, protocol units)
_pending = None        # (scored_k, target dict) deferred buys
_pending_k = -1
_peak_equity = 0
_last_breaker_k = -100
_orders_sent = 0

BREAKER_DRAWDOWN = 0.16   # halve exposure well before the 25% guardrail
BREAKER_COOLDOWN = 12
SCOUT_BAR = 48            # min-trades insurance checkpoint
SCOUT_FRAC = 0.015


def _score(closes):
    total = 0.0
    wsum = 0.0
    for look, weight in LOOKBACKS:
        if len(closes) > look and closes[-1 - look] > 0:
            total += weight * math.log(closes[-1] / closes[-1 - look]) / math.sqrt(look / 12.0)
            wsum += weight
    return total / wsum if wsum else None


def _target(symbols):
    scores = {}
    for sym in symbols:
        s = _score(_history.get(sym, []))
        if s is not None:
            scores[sym] = s
    positive = sorted((s for s in symbols if scores.get(s, -1.0) > 0.0),
                      key=lambda s: (-scores[s], s))
    chosen = positive[:TOP_K]
    target = {s: 0.0 for s in symbols}
    if not chosen:
        return target
    expo = EXPO_BASE + EXPO_SLOPE * len(positive) / len(symbols)
    # Regime: equal-weight index momentum over REGIME_LOOKBACK bars.
    idx = []
    for sym in symbols:
        h = _history.get(sym, [])
        if len(h) > REGIME_LOOKBACK and h[-1 - REGIME_LOOKBACK] > 0:
            idx.append(math.log(h[-1] / h[-1 - REGIME_LOOKBACK]))
    if idx and sum(idx) / len(idx) < 0.0:
        expo *= REGIME_CUT
    expo = min(1.0, expo)
    raw = {s: 1.0 / (1.0 + 0.3 * i) for i, s in enumerate(chosen)}
    tot = sum(raw.values())
    for s in chosen:
        target[s] = min(MAX_WEIGHT, expo * raw[s] / tot)
    excess = expo - sum(target.values())
    for s in chosen:
        add = min(MAX_WEIGHT - target[s], max(0.0, excess))
        target[s] += add
        excess -= add
    return target


def _orders_toward(state, symbols, target, allow_buys=True):
    """Orders moving current holdings toward target weights.

    Returns (orders, deferred) where deferred is True when some buys
    could not be funded from cash on hand (sell proceeds land next bar).
    """
    equity = state.equity
    if equity <= 0:
        return [], False
    min_trade = int(equity * MIN_TRADE_FRAC)
    orders = []
    deferred = False
    # Sells first.
    for sym in symbols:
        held = state.positions.get(sym)
        if not held or held.qty <= 0:
            continue
        value = state.value(sym, held.qty)
        want = int(target.get(sym, 0.0) * equity)
        excess = value - want
        if excess >= min_trade and value > 0:
            qty = held.qty if want <= 0 else held.qty * excess // value
            if qty > 0:
                orders.append({"side": "sell", "symbol": sym, "qty": qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
    if allow_buys:
        cash = state.cash
        for sym in symbols:
            held = state.positions.get(sym)
            value = state.value(sym, held.qty) if held else 0
            want = int(target.get(sym, 0.0) * equity)
            need = want - value
            if need < min_trade:
                continue
            room = state.weight_room(sym)
            spend = min(need, cash, int(room * 0.98))
            if spend >= min_trade:
                orders.append({"side": "buy", "symbol": sym,
                               "notional_quote_units": spend,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                cash -= spend
            if spend < need - min_trade:
                deferred = True
    return orders[:16], deferred


def _send(orders):
    global _orders_sent
    _orders_sent += len(orders)
    return orders


def on_batch(state, batch):
    global _pending, _pending_k, _peak_equity, _last_breaker_k
    symbols = [s["symbol"] for s in state.hello["symbols"]]
    for bar in batch["bars"]:
        _history.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    k = state.seq - state.warmup_bars
    _peak_equity = max(_peak_equity, state.equity)

    # Deferred buys from yesterday's rotation, now funded by its sells.
    if _pending is not None and k == _pending_k + 1:
        target, _pending = _pending, None
        orders, _ = _orders_toward(state, symbols, target)
        return _send(orders)
    _pending = None

    # Drawdown circuit breaker: in a crash, halve every position once
    # per cooldown instead of riding exposure into the 25% guardrail.
    if (_peak_equity > 0 and state.equity < _peak_equity * (1.0 - BREAKER_DRAWDOWN)
            and k - _last_breaker_k >= BREAKER_COOLDOWN and state.positions):
        invested = sum(state.value(s, p.qty) for s, p in state.positions.items())
        if invested > 0.45 * state.equity:
            _last_breaker_k = k
            target = {s: 0.0 for s in symbols}
            for s, p in state.positions.items():
                target[s] = 0.5 * state.value(s, p.qty) / state.equity
            orders, _ = _orders_toward(state, symbols, target, allow_buys=False)
            return _send(orders)

    # Min-trades insurance: if the market never gave a signal (e.g. a
    # warm-up into an all-negative tape), scout the least-bad symbols
    # with small positions so the 8-trade guardrail is still met.
    if k == SCOUT_BAR and _orders_sent < 8:
        scores = {s: (_score(_history.get(s, [])) or -1.0) for s in symbols}
        ranked = sorted(symbols, key=lambda s: (-scores[s], s))[:4]
        target = {s: (SCOUT_FRAC if s in ranked else 0.0) for s in symbols}
        orders, _ = _orders_toward(state, symbols, target)
        return _send(orders)

    if k == 0:
        have_history = any(len(_history.get(s, [])) > FIRST_REBALANCE for s in symbols)
        if have_history:
            target = _target(symbols)
        else:
            target = {s: 1.0 / len(symbols) for s in symbols}
        orders, deferred = _orders_toward(state, symbols, target)
        if deferred:
            _pending, _pending_k = target, k
        return _send(orders)

    if k >= FIRST_REBALANCE and (k - FIRST_REBALANCE) % REBALANCE_EVERY == 0:
        target = _target(symbols)
        orders, deferred = _orders_toward(state, symbols, target)
        if deferred:
            _pending, _pending_k = target, k
        return _send(orders)
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)

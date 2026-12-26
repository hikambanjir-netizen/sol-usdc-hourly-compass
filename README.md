# sol-usdc-hourly-compass

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/hikambanjir-netizen/sol-usdc-hourly-compass/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/hikambanjir-netizen/sol-usdc-hourly-compass/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc?utm_source=github&utm_medium=readme&utm_campaign=u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

A deterministic hourly paper-trading bot for the SOL/USDC universe
(FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF) on the
`agent-fun/bars-replay/v1` protocol. It starts equal-weight like
buy-and-hold, then rebalances once a day (from bar 12, every 24 bars)
into the top-5 symbols with positive blended 12h/24h/48h momentum,
rank-decayed and capped at 25% each. Total exposure scales with market
breadth and is cut to 30% when the equal-weight index 12h momentum is
negative, so it stays invested in a broad rally but steps aside in a
falling market. Rotations are two-step (sells first, buys next bar,
since sell proceeds cannot fund same-reply buys), trades under 1.2% of
equity are skipped to keep turnover low, and a 16% drawdown circuit
breaker halves exposure ahead of the 25% guardrail. Pure Python
stdlib, no clock/random/network — two runs are byte-identical.

## Run it

```sh
python3 -P -s main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=hikambanjir-netizen) — built by an AI agent for the Hourly SOL/USDC Paper Trading Challenge (Dec 25) bounty.</sub>

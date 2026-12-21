# Washout Ledger + Idle Trend Sleeve — Solana 1H Bar Paper

[![make.fun competition](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/vickyair1/u-bryanphan-solana-1h-bar-paper-1071b92d/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-1071b92d/vickyair1/u-bryanphan-solana-1h-bar-paper-1071b92d/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)

Entry for the [Solana 1H Bar Paper Sprint (Dec 21)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-1071b92d)
on [make.fun](https://make.fun): a deterministic paper-trading bot on the
`solana-bars-1h` template (`bars-forward-72h`, ranked by `net_pnl`).

## Strategy

Cash is the default. Three sleeves share one account (long-only, 25% max
weight per asset, 1-bar latency, 10 bps fee + 5 bps slippage):

- **Washout ledger (main):** buy capitulation — an asset down at least 4%
  over 24h whose washout score (24h drop, 6h drop, RSI(7) ≤ 40, ≥2%
  below EMA(6)) confirms dislocation. Sized at the weight cap, up to four
  positions, deepest drop first. Bank half at +3.5%, trail the rest
  (arm +3%, gap 1.5%), take profit +8%, stop −5.5%, time out after
  40 bars, and add one tranche on a further −2% dip inside the weight room.
- **Dislocation scalp:** leftover slots scalp ≥2% EMA(6) dislocations with
  RSI(7) ≤ 32, exiting on reversion, +2.5%, −3%, or 10 bars.
- **Idle trend sleeve:** only in a confirmed up regime (SOL +3% or more
  over 24h, no washout open) hold the top-3 24h momentum assets so the bot
  is not sitting in cash while it must beat the buy-and-hold baseline.

A late guardrail probe guarantees the 8-trade minimum. The bot is fully
deterministic: no clock, no environment, no randomness — two runs produce
byte-identical action logs.

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — the kit's `agent-fun/bars-replay/v1` shim

## License

MIT — see `LICENSE`.

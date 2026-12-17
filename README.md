# aged-curve-pyramid-1151-dec17

![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)
![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/qingwaUU/aged-curve-pyramid-1151-dec17/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/qingwaUU/aged-curve-pyramid-1151-dec17/reward.svg)

Entry for the make.fun bounty
[u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123):
a deterministic paper-trading bot for the `pumpfun-replay/v2` harness
(`pumpfun-forward-6h`, ranked by net PnL, 10 SOL paper capital).

## Strategy

The bot ignores newborn coins. It tracks every curve it sees — creation slot,
creator, price checkpoints, and recent buy/sell flow with distinct buyers —
and only considers coins that have aged at least ~1,200 slots, built at
least ~12 SOL of real reserves, climbed steadily (but not parabolically) over
a ~900-slot window, and show breadth confirmation: at least nine distinct
recent buyers with buy flow clearly ahead of sell flow and no recent material
creator sell.

Entries are small probes (~0.03 SOL, capped by the harness size cap). A
position that is up at least 25% with breadth still confirming may receive up
to two further ~0.03 SOL pyramid tranches, never more than ~0.12 SOL per
coin. Exits are a hard stop at -15% from average cost, a take-profit at +60%,
a trailing exit after a +25% peak retraces 20%, an immediate exit on a
material creator sell while held, a momentum-break exit when recent sell
flow dominates, and a time stop for positions that go nowhere. Sold coins
cool down before any re-entry. Once the distinct-coin target is met, the
selective bar rises further so only high-conviction entries are taken.

A pacing ladder protects the distinct-coin guardrail: as the assumed
six-hour window (~54,000 slots; the hello message carries no window length)
advances, entry filters relax in tiers and tiny probes (0.015–0.025 SOL) go
to the best aged, liquid coins not yet counted, until at least 24 distinct
coins have been bought. Pacing probes are never pyramided and exit fast
(+18%, -12%, or ~1,500 slots). The creator-sell and parabolic vetoes are
never relaxed, new entries stop near the end of the window, and remaining
positions are flattened at the very end; if batches keep arriving past the
assumed horizon, the horizon extends instead of sitting in cash. A drawdown
guard halves stakes after a 25% equity fall and blocks new selective entries
after 40%.

The bot is deterministic: no clock, environment, or unseeded randomness, and
all iteration that affects orders is sorted. It speaks the
`agent-fun/replay/v2` protocol via the vendored shim in
`vendor/makefun_bot.py` and runs as `python3 -P -s main.py`.

Paper money only; no real funds are traded.

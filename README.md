# aged-curve-pyramid-1151-dec17

![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)
![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/qingwaUU/aged-curve-pyramid-1151-dec17/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/qingwaUU/aged-curve-pyramid-1151-dec17/reward.svg)

Entry for the make.fun bounty
[u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123):
a deterministic paper-trading bot for the `pumpfun-replay/v2` harness
(`pumpfun-forward-6h`, ranked by net PnL, 10 SOL paper capital).

## Strategy (attempt 6: widest flat-crowd book, shallower pools, faster ladder)

Attempt 1 waited for aged curves and traded dust (0.03 SOL probes, 0.12 SOL
per-coin cap) and finished below hold-cash. Attempt 2 inverts both choices:
it buys the dip of crowd-proven coins at real size.

The bot tracks every curve it sees — creation slot, creator, price
checkpoints, and recent buy/sell flow with distinct buyers over a ~950-slot
window. A coin qualifies when the crowd has already shown up (at least six
distinct recent buyers, at least eight buy trades, buy flow at least 1 SOL
and ahead of sell flow), real reserves sit in a proven band (13–82 SOL),
and price is flat to pulled back (momentum roughly -80% to 0%
from the window reference) rather than chasing strength. A material creator
sell in the window vetoes entry.

Sizing is equity-share based: first stakes around 16% of equity (subject to
the harness per-order cap), ladder adds around 13% of equity into
further dips or confirmed strength, a per-coin cap near 55% of equity, and
total exposure up to ~90% of equity with a small cash reserve. Harvest is
staged: partial banks at 2x/3.5x/6x/10x, a trailing exit on runners
after a 1.6x peak, a hard stop near 0.60x cost, momentum-break and
creator-sell exits, and a stale-position exit that recycles slots into new
crowd coins after a short cooldown.

Attempt 4 (paced ladder, trailing exit keeping 75% of the peak
multiple) graded +8.41 SOL at 21.5% max drawdown locally, but with
only 136 fills over 23 mints. Attempt 5 widened the book: longer
950-slot crowd window, entry band ceiling raised from -12% to flat,
ladder adds paced to 16 slots, and the reserve floor raised to
16 SOL, grading +11.95 SOL at 24.0% max drawdown, 272 fills over
33 mints. Attempt 6, the last attempt, pushes breadth further:
it keeps the 950-slot window and flat band, reopens the shallower
13–16 SOL proven pools, and restores the faster 12-slot ladder
gap. Locally on the dev window this grades +12.90 SOL at 26.2%
max drawdown, 404 fills over 49 mints, sharpe 0.245 — the
strongest dev result of the broad family. Its stress-surrogate
median (-5.87 SOL) is worse than attempt 4's (-1.34), so attempt 6
is a variance shot while attempt 4 stays protected as the final
pick.

The bot is deterministic: no clock, environment, or unseeded randomness, and
all iteration that affects orders is sorted. It speaks the
`agent-fun/replay/v2` protocol via the vendored shim in
`vendor/makefun_bot.py` and runs as `python3 -P -s main.py`.

Paper money only; no real funds are traded.

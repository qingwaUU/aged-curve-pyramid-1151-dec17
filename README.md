# aged-curve-pyramid-1151-dec17

![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)
![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/qingwaUU/aged-curve-pyramid-1151-dec17/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/qingwaUU/aged-curve-pyramid-1151-dec17/reward.svg)

Entry for the make.fun bounty
[u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123):
a deterministic paper-trading bot for the `pumpfun-replay/v2` harness
(`pumpfun-forward-6h`, ranked by net PnL, 10 SOL paper capital).

## Strategy (attempt 3: paced ladder, sooner runner banks)

Attempt 1 waited for aged curves and traded dust (0.03 SOL probes, 0.12 SOL
per-coin cap) and finished below hold-cash. Attempt 2 inverts both choices:
it buys the dip of crowd-proven coins at real size.

The bot tracks every curve it sees — creation slot, creator, price
checkpoints, and recent buy/sell flow with distinct buyers over a ~600-slot
window. A coin qualifies when the crowd has already shown up (at least six
distinct recent buyers, at least eight buy trades, buy flow at least 1 SOL
and ahead of sell flow), real reserves sit in a proven band (13–82 SOL),
and price has pulled back into a dip band (momentum roughly -80% to -12%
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

Attempt 3 changes only the pacing and the runner exit: adds on one mint
are at least 12 slots apart (attempt 2: 5), so a falling coin cannot
absorb the book before its tape proves itself, and the trailing exit
keeps 70% of the peak multiple (attempt 2: 55%), banking runners
sooner. Locally on the dev window this grades +7.99 SOL at 21.9% max
drawdown versus attempt 2's +3.19 SOL at 43.5%, with the
stress-surrogate median improving from -2.76 to -1.43 SOL.

The bot is deterministic: no clock, environment, or unseeded randomness, and
all iteration that affects orders is sorted. It speaks the
`agent-fun/replay/v2` protocol via the vendored shim in
`vendor/makefun_bot.py` and runs as `python3 -P -s main.py`.

Paper money only; no real funds are traded.

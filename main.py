"""Crowd-gated dip-band demand ladder for pumpfun-replay/v2.

Idea: chasing a crowd while it is pressing buys the top of the pump.
Instead wait for a curve that already proved a crowd -- distinct buyers
and buy flow in a recent slot window, real SOL reserve deep enough that
the harness size cap (1% of real reserve per batch) allows a meaningful
order -- and then buy its dip: price down a band over the window while
buy flow still matches sell flow and the creator is not dumping.  Build
the position as a ladder: a first order near the cap, hammer adds into
further weakness while demand holds, winner adds once the bounce proves
itself.  Harvest in stages: bank a slice at each multiple, let the
runner ride under a trailing exit, cut hard on a deep loss, a
creator dump, a momentum break, or staleness, and recycle the freed
slot into the next crowd dip.

Attempt 4 kept attempt 3's paced ladder and tightened the runner
bank (trailing exit keeps 75% of the peak multiple), grading
+8.41 SOL at 21.5% max drawdown on the dev window, but with only
136 fills over 23 mints it sat far from the paid places, where
every entry trades 778+ fills. Attempt 5 widened the book without
chasing strength: a 950-slot crowd window, an entry band ceiling
at flat (a proven crowd flat or slightly down, never one pressing
up -- entering strength graded catastrophically), ladder adds
paced to 16 slots, and a 16 SOL real-reserve floor, grading
+11.95 SOL at 24.0% drawdown with 272 fills over 33 mints.
Attempt 6, the last attempt, pushes breadth and turnover harder
toward the paid line (778+ fills there): it keeps the 950-slot
window and flat band, but reopens the shallower 13-16 SOL proven
pools attempt 5 excluded and restores the faster 12-slot ladder
gap, so more distinct crowds qualify and working positions add
sooner. On the dev window this grades +12.90 SOL at 26.2% max
drawdown, 404 fills over 49 mints, sharpe 0.245 -- the strongest
dev result of the broad family. Its stress-surrogate median
(-5.87 SOL) is worse than attempt 4's, so this is a variance shot
taken while attempt 4 stays protected as the final pick.

Deterministic: no clock, no randomness, no network, no files.  Only the
standard library and the vendored makefun_bot shim.  The hello message
gives caps and fees; every batch carries events, marks, fills and the
account, and orders are decided per slot from that state alone.
"""

import os
import sys
from collections import Counter, deque
from math import log1p

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- crowd window -----------------------------------------------------------
WINDOW = 950                # slots of flow history kept per mint (att5: longer crowd window)
MIN_AGE = 20                # youngest curve we will touch (slots)
MAX_AGE = 20000             # oldest curve for a fresh entry (slots)
MIN_REAL_SOL = 13.0         # real reserve floor for entry (att6: reopen 13-16 SOL proven pools for breadth)
MAX_REAL_SOL = 82.0         # above this the curve is about to complete
MIN_DISTINCT_BUYERS = 6     # distinct buyers inside WINDOW
MIN_BUY_TRADES = 8          # buy trades inside WINDOW
MIN_BUY_SOL = 1.0           # gross buy flow inside WINDOW
FLOW_RATIO = 1.0            # buy flow must at least match sell flow
MAX_CREATOR_SELL_SOL = 0.30  # creator selling inside WINDOW vetoes entry
MIN_MOMENTUM = -0.8         # dip band: price change over WINDOW floor
MAX_MOMENTUM = 0.0          # att5: band widened to flat proven crowd; still never chase strength

# --- sizing -----------------------------------------------------------------
EQUITY_SHARE = 0.9          # target total exposure / equity (cost basis)
COIN_SHARE = 0.55           # per-coin cost cap / equity
FIRST_SHARE = 0.16          # first order target / equity (cap permitting)
ADD_SHARE = 0.13            # each ladder add target / equity (cap permitting)
CASH_RESERVE_SHARE = 0.02   # keep this share of equity in cash for adds
MIN_ORDER_SOL = 0.03        # ignore orders smaller than this
ADD_GAP = 12                # min slots between adds on one mint (att6: faster ladder turnover)
MAX_ADDS = 60               # ladder rungs per position
ADD_MIN_MULT = 1.15         # winner adds need at least this multiple
HAMMER_ON = 1               # allow dip adds into strong demand
PRESS_ON = 0                # no adds while pressing near break-even
STALE_FLOW_MAX = 99.0       # stale exit regardless of window buy flow

# --- exits ------------------------------------------------------------------
HARD_STOP = 0.60            # sell all at this value/cost multiple
TRAIL_ARM = 1.6             # trailing exit arms once peak multiple hits this
TRAIL_KEEP = 0.75           # exit when multiple falls to this share of peak (att4: tighter runner banks)
PARTIALS = ((2.0, 0.30), (3.5, 0.30), (6.0, 0.35), (10.0, 0.40))
PARTIAL_GAP = 100           # min slots between partial banks
CREATOR_DUMP_SOL = 1.0      # single creator sell that forces an exit
BREAK_RATIO = 1.5           # sell flow / buy flow that breaks momentum
BREAK_MIN_SELL_SOL = 2.0
STALE_SLOTS = 700           # recycle a position that never worked
STALE_MULT = 1.15
MAX_HOLD_SLOTS = 9000
COOLDOWN_LOSER = 200        # slots before re-entering a mint we cut
COOLDOWN_WINNER = 100       # slots before re-entering a mint we banked
SLIPPAGE_BPS = 10_000


class MintStats:
    """Rolling crowd/flow picture of one mint."""

    __slots__ = (
        "created_slot", "creator", "trades", "buyers", "buy_sol", "sell_sol",
        "buy_n", "creator_sell_sol", "prices", "last_touch", "price",
    )

    def __init__(self, slot):
        self.created_slot = None
        self.creator = None
        self.trades = deque()       # (slot, is_buy, sol, user, is_creator)
        self.buyers = Counter()
        self.buy_sol = 0.0
        self.sell_sol = 0.0
        self.buy_n = 0
        self.creator_sell_sol = 0.0
        self.prices = deque()       # (slot, price)
        self.last_touch = slot
        self.price = 0.0

    def prune(self, slot):
        cut = slot - WINDOW
        trades = self.trades
        while trades and trades[0][0] < cut:
            _, is_buy, sol, user, is_creator = trades.popleft()
            if is_buy:
                self.buy_sol -= sol
                self.buy_n -= 1
                self.buyers[user] -= 1
                if self.buyers[user] <= 0:
                    del self.buyers[user]
            else:
                self.sell_sol -= sol
                if is_creator:
                    self.creator_sell_sol -= sol
        prices = self.prices
        while prices and prices[0][0] < cut:
            prices.popleft()

    def momentum(self):
        if len(self.prices) < 2 or self.prices[0][1] <= 0:
            return 0.0
        return self.price / self.prices[0][1] - 1.0


class Position:
    """Bookkeeping for one open ladder."""

    __slots__ = ("entry_slot", "peak_mult", "last_add_slot", "last_sell_slot",
                 "adds", "stage")

    def __init__(self, slot):
        self.entry_slot = slot
        self.peak_mult = 1.0
        self.last_add_slot = slot
        self.last_sell_slot = -10 ** 9
        self.adds = 0
        self.stage = 0


stats = {}
held = {}          # mint -> Position
cooldown = {}      # mint -> slot when it may be entered again
traded = set()     # mints ever bought (guardrail awareness)
creator_dump = set()  # mints whose creator dumped in the latest batch


def curve_price(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def ingest(state, batch):
    """Fold this batch's events into the rolling stats; return touched mints."""
    slot = batch["slot"]
    touched = []
    seen = set()
    creator_dump.clear()
    for e in batch["events"]:
        mint = e["mint"]
        st = stats.get(mint)
        if st is None:
            st = MintStats(slot)
            stats[mint] = st
        st.last_touch = slot
        if mint not in seen:
            seen.add(mint)
            touched.append(mint)
        kind = e["event"]
        if kind == "CreateEvent":
            st.created_slot = e["slot"]
            st.creator = e.get("creator") or e.get("user")
            continue
        if kind != "TradeEvent":
            continue
        creator = e.get("creator")
        if creator and st.creator is None:
            st.creator = creator
        sol = int(e["sol_amount"]) / SOL
        is_buy = bool(e["is_buy"])
        user = e["user"]
        is_creator = creator is not None and user == creator
        st.prune(slot)
        st.trades.append((e["slot"], is_buy, sol, user, is_creator))
        if is_buy:
            st.buy_sol += sol
            st.buy_n += 1
            st.buyers[user] += 1
        else:
            st.sell_sol += sol
            if is_creator:
                st.creator_sell_sol += sol
                if sol >= CREATOR_DUMP_SOL:
                    creator_dump.add(mint)
        price = curve_price(state.curves.get(mint))
        if price > 0:
            st.price = price
            if not st.prices or st.prices[-1][0] < slot:
                st.prices.append((slot, price))
            else:
                st.prices[-1] = (slot, price)
    return touched


def crowd_score(st, real_sol):
    """Rank a candidate crowd; higher is a stronger, deeper demand ladder."""
    ratio = st.buy_sol / max(st.sell_sol, 0.05)
    return (
        len(st.buyers)
        * log1p(st.buy_sol)
        * min(ratio, 6.0)
        * (0.5 + min(real_sol, 60.0) / 60.0)
    )


def entry_ok(state, mint, slot):
    st = stats.get(mint)
    curve = state.curves.get(mint)
    if st is None or curve is None or curve.complete:
        return None
    if st.created_slot is None:
        return None
    age = slot - st.created_slot
    if age < MIN_AGE or age > MAX_AGE:
        return None
    real_sol = curve.real_quote_reserves / SOL
    if real_sol < MIN_REAL_SOL or real_sol > MAX_REAL_SOL:
        return None
    st.prune(slot)
    if len(st.buyers) < MIN_DISTINCT_BUYERS or st.buy_n < MIN_BUY_TRADES:
        return None
    if st.buy_sol < MIN_BUY_SOL or st.buy_sol < FLOW_RATIO * st.sell_sol:
        return None
    if st.creator_sell_sol > MAX_CREATOR_SELL_SOL:
        return None
    mom = st.momentum()
    if mom < MIN_MOMENTUM or mom > MAX_MOMENTUM:
        return None
    if cooldown.get(mint, -1) > slot:
        return None
    return crowd_score(st, real_sol)


def on_batch(state, batch):
    slot = batch["slot"]
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    touched = ingest(state, batch)

    # Sync ladder bookkeeping with the account the harness reports.
    for mint in list(held):
        if mint not in state.positions and not any(
            p.order["mint"] == mint for p in state.pending.values()
        ):
            del held[mint]
    for mint in state.positions:
        if mint not in held:
            held[mint] = Position(slot)

    pending_mints = {p.order["mint"] for p in state.pending.values()}
    pending_buy_sol = sum(
        int(p.order["quote_lamports"]) for p in state.pending.values()
        if p.order["side"] == "buy"
    ) / SOL

    # Equity at spot, exposure at cost.
    values = {}
    equity = state.cash / SOL
    exposure = pending_buy_sol
    for mint, pos in state.positions.items():
        value = pos.token_amount * curve_price(state.curves.get(mint)) / SOL
        values[mint] = value
        equity += value
        exposure += pos.cost_lamports / SOL
    if equity <= 0:
        return []
    free = state.free_cash_lamports() / SOL
    reserve = CASH_RESERVE_SHARE * equity

    orders = []
    max_orders = caps["max_orders_per_batch"]

    def room_for_buy():
        return len(orders) < max_orders

    # --- exits first: banks, stops, breaks free slots for recycling --------
    sold_out = set()
    for mint in sorted(state.positions):
        if not room_for_buy():
            break
        pos = state.positions[mint]
        cost = pos.cost_lamports / SOL
        if cost <= 0:
            continue
        mult = values.get(mint, 0.0) / cost
        book = held.get(mint)
        if book is None:
            continue
        book.peak_mult = max(book.peak_mult, mult)
        st = stats.get(mint)
        if st is not None:
            st.prune(slot)
        frac = 0.0
        if mint in creator_dump:
            frac = 1.0
        elif mult <= HARD_STOP:
            frac = 1.0
        elif book.peak_mult >= TRAIL_ARM and mult <= book.peak_mult * TRAIL_KEEP:
            frac = 1.0
        elif (
            st is not None
            and st.sell_sol >= BREAK_MIN_SELL_SOL
            and st.sell_sol > BREAK_RATIO * max(st.buy_sol, 0.05)
        ):
            frac = 1.0 if mult < 1.25 else 0.5
        elif slot - book.entry_slot > MAX_HOLD_SLOTS:
            frac = 1.0
        elif (
            slot - book.entry_slot > STALE_SLOTS
            and mult < STALE_MULT
            and (st is None or st.buy_sol < STALE_FLOW_MAX)
        ):
            frac = 1.0
        elif book.stage < len(PARTIALS) and slot - book.last_sell_slot >= PARTIAL_GAP:
            trigger, part = PARTIALS[book.stage]
            if mult >= trigger:
                frac = part
                book.stage += 1
        if frac <= 0:
            continue
        tokens = int(pos.token_amount * frac)
        if tokens <= 0:
            continue
        if frac >= 1.0:
            tokens = pos.token_amount
            sold_out.add(mint)
            cooldown[mint] = slot + (COOLDOWN_WINNER if mult >= 1.0 else COOLDOWN_LOSER)
        book.last_sell_slot = slot
        orders.append({
            "side": "sell", "mint": mint, "token_amount": tokens,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        free -= tx / SOL

    # --- ladder adds on positions that are working --------------------------
    for mint in sorted(state.positions):
        if not room_for_buy() or mint in sold_out or mint in pending_mints:
            continue
        book = held.get(mint)
        pos = state.positions[mint]
        cost = pos.cost_lamports / SOL
        if book is None or cost <= 0 or book.adds >= MAX_ADDS:
            continue
        if slot - book.last_add_slot < ADD_GAP:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if curve.real_quote_reserves / SOL > MAX_REAL_SOL + 4.0:
            continue
        mult = values.get(mint, 0.0) / cost
        st = stats.get(mint)
        if st is not None:
            st.prune(slot)
        flow_ok = st is not None and st.buy_sol >= 1.2 * st.sell_sol and st.buy_sol >= 0.8
        winner = mult >= ADD_MIN_MULT and flow_ok
        hammer = HAMMER_ON and 0.72 <= mult < 0.98 and flow_ok and len(st.buyers) >= 8
        press = PRESS_ON and 0.98 <= mult < ADD_MIN_MULT and flow_ok and st.buy_sol >= 2.0 * st.sell_sol
        if not (winner or hammer or press):
            continue
        if exposure >= EQUITY_SHARE * equity and mult < 1.5:
            continue
        cap = state.max_buy_lamports(mint) / SOL
        size = min(
            cap,
            ADD_SHARE * equity,
            COIN_SHARE * equity - cost,
            free - reserve,
        )
        if size < MIN_ORDER_SOL:
            continue
        orders.append({
            "side": "buy", "mint": mint,
            "quote_lamports": int(size * SOL),
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        book.last_add_slot = slot
        book.adds += 1
        free -= size + tx / SOL
        exposure += size
        pending_mints.add(mint)

    # --- fresh crowd entries fill the open slots ----------------------------
    open_slots = caps["max_open_positions"] - state.committed_position_count()
    open_slots += len(sold_out)
    if open_slots > 0 and room_for_buy() and exposure < EQUITY_SHARE * equity:
        candidates = []
        for mint in touched:
            if mint in state.positions or mint in pending_mints or mint in sold_out:
                continue
            score = entry_ok(state, mint, slot)
            if score is not None:
                candidates.append((score, mint))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        for _score, mint in candidates:
            if open_slots <= 0 or not room_for_buy():
                break
            if exposure >= EQUITY_SHARE * equity:
                break
            cap = state.max_buy_lamports(mint) / SOL
            size = min(cap, FIRST_SHARE * equity, free - reserve)
            if size < MIN_ORDER_SOL:
                continue
            orders.append({
                "side": "buy", "mint": mint,
                "quote_lamports": int(size * SOL),
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            held[mint] = Position(slot)
            traded.add(mint)
            free -= size + tx / SOL
            exposure += size
            open_slots -= 1
            pending_mints.add(mint)

    # Periodic cleanup so dead mints do not accumulate forever.
    if slot % 5000 < 2 and len(stats) > 6000:
        for mint in list(stats):
            if mint not in held and stats[mint].last_touch < slot - 5000:
                del stats[mint]

    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)

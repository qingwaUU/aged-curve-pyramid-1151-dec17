"""Aged-curve pyramid bot for pumpfun-replay/v2 (paper only).

Idea: ignore the newborn-coin lottery. Wait until a bonding curve has aged
roughly a thousand slots, built real SOL depth, and climbed steadily over a
medium window with many distinct recent buyers and buy flow ahead of sell
flow. Take a small probe, pyramid one or two similar tranches only while the
position is already winning and breadth still confirms, and leave on a hard
stop, a trailing retrace after a strong peak, a creator sell, a momentum
break, or a time stop. A pacing ladder relaxes the entry filters late in the
assumed six-hour window so the distinct-coin guardrail is met with tiny
probes on the best aged, liquid coins available, without ever overriding the
creator-sell or parabolic vetoes.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# Window pacing: hello carries no window length; six hours is ~54k slots.
WINDOW_SLOTS = 54000
TARGET_DISTINCT = 24

# Selective entry filters.
AGE_MIN = 1200
DEPTH_MIN_SOL = 12.0
REF_SLOTS = 900
GAIN_MIN = 0.25
GAIN_MAX = 1.20
RECENT_SLOTS = 600
BUYERS_MIN = 9
FLOW_RATIO_MIN = 1.50
BUY_FLOW_MIN_SOL = 2.5
RECENT_DROP_VETO = -0.15
CREATOR_SELL_VETO_SLOTS = 2000
CREATOR_SELL_MATERIAL_SOL = 0.25

# Sizing.
PROBE_LAMPORTS = 30_000_000          # 0.03 SOL
ADD_LAMPORTS = 30_000_000            # 0.03 SOL
MAX_PER_COIN_LAMPORTS = 120_000_000  # 0.12 SOL
MAX_TRANCHES = 3
ADD_GAIN_MIN = 0.25
ADD_GAP_SLOTS = 600
BUY_SLIPPAGE_BPS = 1200
SELL_SLIPPAGE_BPS = 6000
MIN_BUY_LAMPORTS = 12_000_000        # above the 0.01 SOL round-trip floor

# Exits.
STOP_GAIN = -0.15
TRAIL_ARM_GAIN = 0.25
TRAIL_DROP = 0.20
TAKE_PROFIT_GAIN = 0.60
TIME_STOP_SLOTS = 4500
TIME_STOP_GAIN_MAX = 0.05
COOLDOWN_SLOTS = 3000


class Coin:
    __slots__ = ("created", "creator", "hist", "flow", "creator_sell_slot",
                 "creator_sell_sol", "trades")

    def __init__(self, slot):
        self.created = slot
        self.creator = None
        self.hist = []          # (slot, price) checkpoints
        self.flow = []          # (slot, is_buy, quote_sol, user)
        self.creator_sell_slot = -10 ** 9
        self.creator_sell_sol = 0.0
        self.trades = 0


coins = {}
held_meta = {}        # mint -> dict(entry_slot, tranches, peak, last_add)
cooldown_until = {}
bought_mints = set()  # confirmed filled buys (distinct-coin guardrail)
first_slot = None
initial_capital = None
effective_window = WINDOW_SLOTS


def price_of(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def ref_price(coin, slot, back):
    """Checkpoint price at or before slot-back; earliest if none that old."""
    target = slot - back
    best = None
    for s, p in coin.hist:
        if s <= target:
            best = p
        else:
            break
    if best is None and coin.hist:
        best = coin.hist[0][1]
    return best


def recent_flow(coin, slot):
    buy_sol = 0.0
    sell_sol = 0.0
    buyers = set()
    cutoff = slot - RECENT_SLOTS
    for s, is_buy, q, user in coin.flow:
        if s < cutoff:
            continue
        if is_buy:
            buy_sol += q
            if user:
                buyers.add(user)
        else:
            sell_sol += q
    return buy_sol, sell_sol, len(buyers)


def ingest(state, batch):
    slot = batch["slot"]
    touched = []
    seen = set()
    for f in batch["fills"]:
        if f["side"] == "buy" and f["status"] == "filled":
            if int(f["quote_lamports"]) >= 10_000_000:
                bought_mints.add(f["mint"])
    for e in batch["events"]:
        mint = e["mint"]
        coin = coins.get(mint)
        if coin is None:
            coin = Coin(e["slot"])
            coins[mint] = coin
        kind = e["event"]
        if kind == "CreateEvent":
            coin.created = e["slot"]
            coin.creator = e.get("creator") or e.get("user")
        elif kind == "TradeEvent":
            coin.trades += 1
            if coin.creator is None:
                coin.creator = e.get("creator")
            quote_sol = int(e.get("quote_amount") or e.get("sol_amount") or 0) / SOL
            is_buy = bool(e.get("is_buy"))
            user = e.get("user")
            coin.flow.append((e["slot"], is_buy, quote_sol, user))
            if len(coin.flow) > 600:
                coin.flow = [x for x in coin.flow if x[0] >= slot - 1800]
            if (not is_buy) and user and coin.creator and user == coin.creator:
                if quote_sol >= CREATOR_SELL_MATERIAL_SOL:
                    coin.creator_sell_slot = e["slot"]
                    coin.creator_sell_sol = quote_sol
        curve = state.curves.get(mint)
        p = price_of(curve)
        if p > 0 and (not coin.hist or slot - coin.hist[-1][0] >= 75):
            coin.hist.append((slot, p))
            if len(coin.hist) > 80:
                coin.hist = coin.hist[-80:]
        if mint not in seen:
            seen.add(mint)
            touched.append(mint)
    return touched


def pacing_tier(progress, distinct):
    if progress >= 0.80 and distinct < TARGET_DISTINCT:
        return 4
    if progress >= 0.60 and distinct < 18:
        return 3
    if progress >= 0.40 and distinct < 12:
        return 2
    if progress >= 0.20 and distinct < 6:
        return 1
    return 0


# tier -> (age_min, depth_sol, gain_min, buyers_min, ratio_min, probe_lamports)
TIERS = {
    0: (AGE_MIN, DEPTH_MIN_SOL, GAIN_MIN, BUYERS_MIN, FLOW_RATIO_MIN, PROBE_LAMPORTS),
    1: (600, 6.0, 0.05, 4, 1.10, 25_000_000),
    2: (300, 3.0, -0.05, 2, 0.90, 20_000_000),
    3: (150, 2.0, -0.20, 1, 0.0, 15_000_000),
    4: (80, 1.2, -0.40, 1, 0.0, 15_000_000),
}


def on_batch(state, batch):
    global first_slot, initial_capital, effective_window
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot
        initial_capital = int(state.hello["capital"]["lamports"])
    touched = ingest(state, batch)
    elapsed = max(0, slot - first_slot)
    # Hello carries no window length. Assume six hours; if batches keep
    # arriving past that horizon, extend it rather than sitting in cash.
    while elapsed > effective_window:
        effective_window += WINDOW_SLOTS // 2
    progress = min(1.0, elapsed / effective_window)
    caps = state.hello["caps"]
    max_orders = caps["max_orders_per_batch"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    pending_mints = {p.order["mint"] for p in state.pending.values()}
    orders = []

    # Approximate equity for the drawdown guard.
    equity = state.cash
    for mint in sorted(state.positions):
        pos = state.positions[mint]
        equity += int(pos.token_amount * price_of(state.curves.get(mint)))
    dd = 0.0
    if initial_capital:
        dd = max(0.0, 1.0 - equity / initial_capital)
    stake_scale = 0.5 if dd > 0.25 else 1.0
    entries_blocked = dd > 0.40

    # --- exits first -----------------------------------------------------
    for mint in sorted(state.positions):
        if len(orders) >= max_orders:
            break
        if mint in pending_mints:
            continue
        pos = state.positions[mint]
        curve = state.curves.get(mint)
        p = price_of(curve)
        if p <= 0 or pos.token_amount <= 0:
            continue
        meta = held_meta.get(mint)
        if meta is None:
            meta = {"entry_slot": slot, "tranches": 1, "peak": p, "last_add": slot,
                    "tier": 0}
            held_meta[mint] = meta
        meta["peak"] = max(meta["peak"], p)
        cost_price = pos.cost_lamports / pos.token_amount if pos.token_amount else p
        gain = p / cost_price - 1.0 if cost_price > 0 else 0.0
        coin = coins.get(mint)
        reason = None
        if progress >= 0.985:
            reason = "late-flatten"
        elif coin is not None and slot - coin.creator_sell_slot <= 300 \
                and coin.creator_sell_slot >= meta["entry_slot"]:
            reason = "creator-sell"
        elif gain >= TAKE_PROFIT_GAIN:
            reason = "take-profit"
        elif meta.get("tier", 0) > 0 and (gain >= 0.18 or gain <= -0.12
                                          or slot - meta["entry_slot"] >= 1500):
            reason = "pacing-exit"  # tiny guardrail probes: bank or cut fast
        elif gain <= STOP_GAIN:
            reason = "stop"
        elif meta["peak"] >= cost_price * (1.0 + TRAIL_ARM_GAIN) \
                and p <= meta["peak"] * (1.0 - TRAIL_DROP):
            reason = "trailing"
        elif coin is not None:
            buy_sol, sell_sol, _ = recent_flow(coin, slot)
            if sell_sol >= 2.0 and sell_sol > 2.2 * max(buy_sol, 0.01) and gain < 0.15:
                reason = "momentum-break"
            elif slot - meta["entry_slot"] >= TIME_STOP_SLOTS and gain < TIME_STOP_GAIN_MAX:
                reason = "time-stop"
        if reason:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            pending_mints.add(mint)
            cooldown_until[mint] = slot + COOLDOWN_SLOTS
            held_meta.pop(mint, None)
            free -= tx

    if progress >= 0.95:
        return orders

    distinct = len(bought_mints)
    tier = pacing_tier(progress, distinct)
    age_min, depth_min, gain_min, buyers_min, ratio_min, probe = TIERS[tier]
    if tier == 0 and distinct >= TARGET_DISTINCT:
        # Guardrail already met: only high-conviction selective entries.
        depth_min = max(depth_min, 15.0)
        buyers_min += 3
        ratio_min += 0.3
    if tier == 0 and entries_blocked:
        return orders
    probe = int(probe * stake_scale)

    open_slots = caps["max_open_positions"] - state.committed_position_count()
    # Pacing rotation: free a slot from a stale flat position if urgent.
    if tier >= 1 and open_slots <= 0 and len(orders) < max_orders:
        worst = None
        for mint in sorted(state.positions):
            if mint in pending_mints:
                continue
            meta = held_meta.get(mint)
            pos = state.positions[mint]
            p = price_of(state.curves.get(mint))
            if meta is None or p <= 0 or slot - meta["entry_slot"] < 3000:
                continue
            gain = p / (pos.cost_lamports / pos.token_amount) - 1.0
            if gain < 0.05 and (worst is None or gain < worst[0]):
                worst = (gain, mint)
        if worst is not None:
            mint = worst[1]
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": state.positions[mint].token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            pending_mints.add(mint)
            cooldown_until[mint] = slot + COOLDOWN_SLOTS
            held_meta.pop(mint, None)
            free -= tx
            return orders  # slot frees once the sell fills

    # --- pyramid adds on winners ----------------------------------------
    for mint in sorted(state.positions):
        if len(orders) >= max_orders:
            break
        if mint in pending_mints or entries_blocked:
            continue
        meta = held_meta.get(mint)
        pos = state.positions[mint]
        p = price_of(state.curves.get(mint))
        coin = coins.get(mint)
        if meta is None or coin is None or p <= 0:
            continue
        if meta.get("tier", 0) > 0:
            continue  # never pyramid a pacing probe
        if meta["tranches"] >= MAX_TRANCHES or slot - meta["last_add"] < ADD_GAP_SLOTS:
            continue
        gain = p / (pos.cost_lamports / pos.token_amount) - 1.0
        if gain < ADD_GAIN_MIN:
            continue
        if slot - coin.creator_sell_slot <= CREATOR_SELL_VETO_SLOTS:
            continue
        buy_sol, sell_sol, buyers = recent_flow(coin, slot)
        if buyers < 5 or buy_sol < 1.2 * max(sell_sol, 0.01):
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(int(ADD_LAMPORTS * stake_scale), cap,
                     MAX_PER_COIN_LAMPORTS - pos.cost_lamports)
        if amount < MIN_BUY_LAMPORTS or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        pending_mints.add(mint)
        meta["tranches"] += 1
        meta["last_add"] = slot
        free -= amount + tx

    # --- new entries from coins touched this batch -----------------------
    candidates = []
    for mint in touched:
        if mint in state.positions or mint in pending_mints:
            continue
        if tier > 0 and mint in bought_mints:
            continue  # pacing probes must add new distinct coins
        if slot < cooldown_until.get(mint, -1):
            continue
        coin = coins.get(mint)
        curve = state.curves.get(mint)
        if coin is None or curve is None or curve.complete:
            continue
        if slot - coin.created < age_min:
            continue
        real_sol = curve.real_quote_reserves / SOL
        if real_sol < depth_min:
            continue
        if slot - coin.creator_sell_slot <= CREATOR_SELL_VETO_SLOTS:
            continue
        p = price_of(curve)
        if p <= 0:
            continue
        ref = ref_price(coin, slot, REF_SLOTS)
        if not ref:
            continue
        gain = p / ref - 1.0
        if gain < gain_min or gain > GAIN_MAX:
            continue
        near = ref_price(coin, slot, 150)
        if near and not (RECENT_DROP_VETO <= p / near - 1.0 <= 0.35):
            continue  # falling knife, or already vertical in the last 150 slots
        buy_sol, sell_sol, buyers = recent_flow(coin, slot)
        if buyers < buyers_min:
            continue
        if ratio_min > 0 and buy_sol < ratio_min * max(sell_sol, 0.01):
            continue
        if tier == 0 and buy_sol < BUY_FLOW_MIN_SOL:
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(probe, cap)
        if amount < MIN_BUY_LAMPORTS:
            continue
        score = (min(gain, 1.0) * 2.0 + min(buyers, 20) / 20.0
                 + min(buy_sol, 10.0) / 10.0 + min(real_sol, 40.0) / 80.0)
        # Pacing prefers coins not yet counted toward the guardrail.
        if mint in bought_mints:
            score -= 1.0
        candidates.append((-score, mint, amount))
    candidates.sort()

    new_entries = 0
    for _neg_score, mint, amount in candidates:
        if len(orders) >= max_orders or new_entries >= 2:
            break
        if open_slots <= 0 or free < amount + tx:
            break
        orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                       "max_slippage_bps": BUY_SLIPPAGE_BPS})
        pending_mints.add(mint)
        held_meta[mint] = {"entry_slot": slot, "tranches": 1,
                           "peak": price_of(state.curves.get(mint)),
                           "last_add": slot, "tier": tier}
        free -= amount + tx
        open_slots -= 1
        new_entries += 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)

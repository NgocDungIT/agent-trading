"""One SIGNAL_ONLY cycle per H4 close, and the advisory position review per D1 close.

Per symbol, independently (one symbol failing never stops the others):
1. Apply the newly closed H4 bars to the open paper position, if any.
2. On a new D1 bar, update the setup (fresh, kept, expired or cancelled).
3. On a new H4 bar, check the trigger; plan the entry at the current ask/bid; ask Claude to
   APPROVE or REJECT; journal everything and send the signal. An approved signal becomes a paper
   position, managed by the same code as the backtest.

Running a cycle twice on the same bars changes nothing. Only the newest H4 bar is checked for a
trigger: after downtime, triggers on missed bars are not replayed (and a trigger found more than
`claude.max_trigger_delay_minutes` after its bar closed is skipped). Two cycles must not run at
the same time; the scheduler runs them one after another. No order reaches the broker in this mode.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Any

import pandas as pd

from src import indicators as ind
from src import strategy as st
from src.analyzer import FilterOutcome, ReviewOutcome, filter_setup, review_position
from src.claude_runner import ClaudeRunner
from src.config import Settings
from src.data import server_to_utc
from src.journal import Journal, StrategyState
from src.mt5_client import MT5Client
from src.snapshot import MarketFrames, fetch_frames, snapshot_from_frames
from src.telegram_bot import Notifier

log = logging.getLogger(__name__)

SIDE_VI = {"long": "MUA", "short": "BÁN"}


@dataclass(frozen=True)
class Services:
    client: MT5Client
    settings: Settings
    runner: ClaudeRunner
    journal: Journal
    notifier: Notifier


def run_cycle(services: Services, symbols: list[str] | None = None, now_server: int | None = None) -> dict[str, str]:
    """Run every configured symbol; returns a short outcome per symbol."""
    results: dict[str, str] = {}
    for base in symbols or list(services.settings.app.symbols):
        try:
            results[base] = run_symbol(services, base, now_server)
        except Exception as exc:  # one symbol must not stop the others
            log.exception("cycle for %s failed", base)
            results[base] = f"error: {exc}"
    return results


def run_symbol(services: Services, base: str, now_server: int | None = None) -> str:
    app = services.settings.app
    journal = services.journal
    market = fetch_frames(services.client, services.settings, base, now_server)

    state = journal.load_state(base)
    d1_last, h4_last = market.d1.index[-1], market.h4.index[-1]
    if _manage_papers(services, base, market):
        if d1_last != state.last_d1:  # D1 bars closing while holding are not searched for setups
            journal.save_state(base, replace(state, setup=None, last_d1=d1_last))
        return "holding paper position"

    if d1_last != state.last_d1:
        setup, reason = st.update_setup(state.setup, market.w1, market.d1, app)
        journal.add_decision(base, d1_last, "setup", reason)
        state = replace(state, setup=setup, last_d1=d1_last)
        journal.save_state(base, state)
    if state.setup is None:
        return "no setup"
    if h4_last == state.last_h4:
        return "H4 bar already checked"

    return _check_trigger(services, base, market, replace(state, last_h4=h4_last))


def atr_d1_at(d1: pd.DataFrame, atr_series: pd.Series, time: pd.Timestamp, merged_sunday: bool) -> float:
    """ATR of the newest D1 bar that had closed by `time`, as the backtest would have known it.

    A D1 bar closes a day after it opens; a Sunday stub folded into Monday closes two days after.
    """
    days = pd.to_timedelta([2 if merged_sunday and t.day_of_week == 6 else 1 for t in d1.index], unit="D")
    known = atr_series[(d1.index + days) <= time]
    return float(known.iloc[-1]) if len(known) else float(atr_series.iloc[0])


def _manage_papers(services: Services, base: str, market: MarketFrames) -> bool:
    """Apply newly closed H4 bars to the symbol's open paper position. True while one stays open.

    Each bar uses the ATR D1 known at its open, like the backtest.
    """
    app = services.settings.app
    journal, cfg = services.journal, app.strategy
    atr_series = ind.atr(market.d1, app.indicators.atr_period)
    merged = app.symbols[base].merge_sunday_d1
    holding = False
    for position_id, _, pos, last_bar in journal.open_papers(base):
        new_bars = market.h4[market.h4.index > last_bar]
        for time, bar in new_bars.iterrows():
            atr_d1 = atr_d1_at(market.d1, atr_series, time, merged)
            pos = st.manage_position_on_bar(
                pos, time, bar["open"], bar["high"], bar["low"], bar["spread"] * market.spec.point, atr_d1, cfg
            )
            last_bar = time
            if pos.closed:
                break
        with journal.atomic():
            journal.update_paper(position_id, pos, last_bar)
            if pos.closed:
                journal.add_decision(base, last_bar, "paper", "closed", f"R {pos.r_multiple:+.2f}", position_id)
        if pos.closed:
            services.notifier.send(format_paper_closed(base, position_id, pos))
        else:
            holding = True
    return holding


def _keep_setup(
    journal: Journal, base: str, state: StrategyState, stage: str, outcome: str, reason: str,
    subject_id: str | None = None,
) -> None:  # fmt: skip
    """Journal why the newest H4 bar gave no signal and mark it checked; the setup stays active."""
    with journal.atomic():
        journal.add_decision(base, state.last_h4, stage, outcome, reason, subject_id)
        journal.save_state(base, state)


def _check_trigger(services: Services, base: str, market: MarketFrames, state: StrategyState) -> str:
    """Trigger, entry plan and Claude's verdict for the newest H4 bar (`state.last_h4`).

    The setup survives a missing trigger, a weekend block or a rejected entry plan, and is used up
    once Claude has answered. Everything after Claude's answer is written in one transaction before
    any message is sent, so a failure there cannot make the next run ask Claude again.
    """
    app, journal = services.settings.app, services.journal
    setup, h4_last = state.setup, market.h4.index[-1]
    assert setup is not None
    if not st.h4_trigger(market.h4, setup, app.indicators):
        journal.save_state(base, state)
        return "no trigger"
    now_utc = server_to_utc(market.now_server, app.data.server_utc_offset_hours)
    delay = now_utc - (h4_last + pd.Timedelta(hours=4))
    if delay > pd.Timedelta(minutes=app.claude.max_trigger_delay_minutes):
        _keep_setup(journal, base, state, "trigger", "stale", f"run {delay} after the trigger bar closed")
        return "stale trigger"
    if app.risk.block_btc_weekend and base == "BTCUSD" and now_utc.day_of_week >= 5:
        _keep_setup(journal, base, state, "trigger", "btc_weekend", "no new BTC entries at weekends")
        return "btc weekend"

    setup_id = f"{base}-{setup.side}-{h4_last:%Y%m%dT%H%M}"
    atr_d1 = float(ind.atr(market.d1, app.indicators.atr_period).iloc[-1])
    entry = market.tick.ask if setup.side == "long" else market.tick.bid
    plan, reason = st.plan_entry(setup, entry, atr_d1, app)
    if plan is None:
        _keep_setup(journal, base, state, "entry", reason, "", setup_id)
        return reason

    snapshot = snapshot_from_frames(market, services.settings, base)
    outcome = filter_setup(
        services.runner,
        snapshot,
        setup_payload(setup, plan, atr_d1, h4_last),
        setup_id,
        app.claude.max_retries,
        app.claude.retry_pause_seconds,
    )
    verdict = outcome.verdict
    with journal.atomic():
        journal.add_decision(base, h4_last, "entry", reason, "", setup_id)
        _journal_analysis(journal, base, "filter", setup_id, outcome)
        journal.add_decision(base, h4_last, "claude", verdict.verdict, verdict.reason, setup_id)
        if verdict.verdict == "APPROVE":
            journal.open_paper(setup_id, base, st.open_position(plan, now_utc), h4_last)
            journal.add_decision(base, h4_last, "paper", "opened", f"entry {plan.entry}", setup_id)
        journal.save_state(base, replace(state, setup=None))
    services.notifier.send(format_signal(base, plan, outcome, app.risk.risk_per_trade_pct))
    return verdict.verdict


def review_open_positions(services: Services, now_server: int | None = None) -> dict[str, str]:
    """Claude's advisory note on every open paper position; the bot never acts on it."""
    journal, claude = services.journal, services.settings.app.claude
    results: dict[str, str] = {}
    markets: dict[str, MarketFrames] = {}
    for base in sorted({symbol for _, symbol, _, _ in journal.open_papers()}):
        try:  # bring every paper up to date first, so a position already stopped out is not reviewed
            markets[base] = fetch_frames(services.client, services.settings, base, now_server)
            _manage_papers(services, base, markets[base])
        except Exception as exc:
            log.exception("updating paper positions of %s failed", base)
            results[base] = f"error: {exc}"
    for position_id, base, pos, _ in journal.open_papers():
        if base not in markets:
            continue
        try:
            snapshot = snapshot_from_frames(markets[base], services.settings, base)
            outcome = review_position(
                services.runner,
                snapshot,
                position_payload(pos, snapshot.market.mid),
                position_id,
                claude.max_retries,
                claude.retry_pause_seconds,
            )
            review = outcome.review
            action = review.action if review else None
            reason = review.reason if review else f"Claude không trả lời hợp lệ: {outcome.attempts.last_error[:200]}"
            with journal.atomic():
                _journal_analysis(journal, base, "review", position_id, outcome)
                journal.add_review(base, position_id, action, reason)
            services.notifier.send(format_review(base, position_id, pos, snapshot.market.mid, action, reason))
            results[position_id] = action or "error"
        except Exception as exc:  # one position must not stop the others
            log.exception("review of %s failed", position_id)
            results[position_id] = f"error: {exc}"
    return results


# --- Payloads and messages ---------------------------------------------------------------------------


def setup_payload(setup: st.Setup, plan: st.EntryPlan, atr_d1: float, trigger_bar: pd.Timestamp) -> dict[str, Any]:
    return {
        "side": setup.side,
        "size": setup.size,
        "entry": plan.entry,
        "sl": plan.sl,
        "tp1": plan.tp1,
        "risk_distance_atr_d1": round(plan.risk_distance / atr_d1, 2),
        "d1_swing_utc": setup.swing_time.isoformat(),
        "pullback_extreme": setup.pullback_extreme,
        "setup_found_on_d1_utc": setup.found_at.isoformat(),
        "trigger_h4_bar_utc": trigger_bar.isoformat(),
    }


def unrealized_r(pos: st.Position, price: float) -> float:
    """R of the closed parts plus the open remainder marked at `price`."""
    s = st.sign(pos.side)
    return pos.r_multiple + pos.remaining * s * (price - pos.entry) / pos.risk_distance


def position_payload(pos: st.Position, price: float) -> dict[str, Any]:
    return {
        "side": pos.side,
        "size": pos.size,
        "entry": pos.entry,
        "current_sl": pos.sl,
        "tp1": pos.tp1,
        "tp1_done": pos.tp1_done,
        "remaining_fraction": pos.remaining,
        "best_price_since_entry": pos.extreme,
        "opened_utc": pos.opened_at.isoformat(),
        "r_now": round(unrealized_r(pos, price), 2),
    }


def _journal_analysis(journal: Journal, base: str, kind: str, subject_id: str, outcome: FilterOutcome | ReviewOutcome) -> None:
    if isinstance(outcome, FilterOutcome):
        answer = None if outcome.failed else outcome.verdict
    else:
        answer = outcome.review
    journal.add_analysis(
        base,
        kind,
        subject_id,
        outcome.prompt,
        outcome.attempts.raw,
        None if answer is None else answer.model_dump(),
        outcome.attempts.errors,
        outcome.attempts.duration_s,
        outcome.attempts.cli_version,
    )


def format_signal(base: str, plan: st.EntryPlan, outcome: FilterOutcome, risk_pct: float) -> str:
    v = outcome.verdict
    head = f"[SIGNAL_ONLY] {base} {SIDE_VI[plan.side]} - Claude {v.verdict} (độ tin cậy {v.confidence:.2f})"
    if outcome.failed:
        head += " - Claude lỗi, tự động từ chối"
    lines = [
        head,
        f"Vào ~{plan.entry:g} | SL {plan.sl:g} | TP1 {plan.tp1:g} (2R, đóng một nửa)",
        f"Rủi ro {risk_pct * plan.size:g}% (size {plan.size:g})",
        f"Wyckoff: {v.wyckoff.context}. {v.wyckoff.note}".strip(),
        f"Lý do: {v.reason}",
    ]
    if v.risks:
        lines.append("Rủi ro cần để ý: " + "; ".join(v.risks))
    if v.verdict == "APPROVE":
        lines.append("Đã mở lệnh giấy để theo dõi; không có lệnh thật nào được gửi.")
    return "\n".join(lines)


def format_paper_closed(base: str, position_id: str, pos: st.Position) -> str:
    exits = ", ".join(f"{f.reason} {f.price:g} ({f.fraction:.0%})" for f in pos.fills)
    return f"[SIGNAL_ONLY] Đóng lệnh giấy {base} {SIDE_VI[pos.side]} ({position_id}): R {pos.r_multiple:+.2f}\nThoát: {exits}"


def format_review(base: str, position_id: str, pos: st.Position, price: float, action: str | None, reason: str) -> str:
    return (
        f"[SIGNAL_ONLY] Claude xem lại lệnh giấy {base} {SIDE_VI[pos.side]} ({position_id}): {action or 'LỖI'}\n"
        f"R hiện tại {unrealized_r(pos, price):+.2f}, SL {pos.sl:g}\n"
        f"{reason}\n(Chỉ để tham khảo, bot không tự đóng lệnh theo nhận xét này.)"
    )

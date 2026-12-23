"""Lightweight zero-dependency FSRS-inspired spaced-repetition scheduler for family wrong questions.

Adapts Open Spaced Repetition's FSRS-4.5/FSRS-5 power-law forgetting curve and (stability, difficulty)
memory state into pure standard-library Python with no external dependencies, no database writes, and
strict adherence to household evidence rules:
- Unverified / pending / not-wrong records are never scheduled.
- Stale followups prior to an original-text correction (`followup_basis == 'history'`) are ignored.
- Correction (`订正`) or helped retest (`少量提示` / `逐步帮助` / `看过讲解或答案`) advances cautiously
  and never jumps to long intervals; only independent new-item verification (`独立尝试` + `相近的新题或新片段`
  or `independent_correct` retry) meaningfully extends the interval.
- Never outputs percentages ('%') or claims mastery ('已掌握').
"""
import datetime as dt
import math
import re

DECAY = -0.5
FACTOR = 19.0 / 81.0  # R(t=S, S) == 0.90
DESIRED_RETENTION = 0.9
MIN_DAYS = 1
MAX_DAYS = 60

AGAIN = 1
HARD = 2
GOOD = 3
EASY = 4

_FAIL_CUE = re.compile(r'(?:^|[，,。；;\s])(?:复测仍错|仍错|还是错|又错|没做对|未做对|答错|做错|不会做|依然错|重做错|没背出|背不出|默错)(?!.*(?:全对|做对了|改对|订正对|独立过))')
_VERDICT_PASS = '[核定:独立做对]'
_VERDICT_HELP = '[核定:提示懂]'
_VERDICT_FAIL = '[核定:仍错]'

# FSRS-5 standard default parameters (MIT-licensed open-spaced-repetition/py-fsrs subset)
_W6 = 1.48   # difficulty linear step
_W7 = 0.06   # difficulty mean reversion
_W8 = 1.54   # recall stability factor
_W9 = 0.14   # stability decay exponent
_W10 = 1.01  # retrievability sensitivity
_W11 = 1.94  # forget stability base
_W12 = 0.11  # forget difficulty exponent
_W13 = 0.29  # forget stability exponent
_W14 = 2.27  # forget retrievability sensitivity
_W15 = 0.29  # hard penalty
_W16 = 2.61  # easy bonus
_W17 = 0.50  # short-term stability factor
_W18 = 0.65  # short-term stability offset
_D0_GOOD = 5.0


def _parse_day(value):
    text = str(value or '').strip()[:10]
    if len(text) != 10:
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _epoch_day(value):
    try:
        return dt.datetime.fromtimestamp(float(value), dt.timezone(dt.timedelta(hours=8))).date()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _clamp(val, lo, hi):
    return lo if val < lo else hi if val > hi else val


def retrievability(elapsed_days, stability):
    """FSRS-5 power-law retrievability in (0, 1]. Equals 0.9 when elapsed_days == stability."""
    if stability <= 0:
        return 0.0
    elapsed = max(0.0, float(elapsed_days))
    return (1.0 + FACTOR * elapsed / float(stability)) ** DECAY


def _next_interval(stability, desired=DESIRED_RETENTION):
    """Interval (days) at which retrievability drops to desired retention."""
    raw = (float(stability) / FACTOR) * (desired ** (1.0 / DECAY) - 1.0)
    return int(_clamp(round(raw), MIN_DAYS, MAX_DAYS))


def _step(stability, difficulty, elapsed_days, rating, same_item=False):
    """Advance FSRS-5 (stability, difficulty) for one chronological review event.

    - Linear-damped difficulty update prevents Difficulty Hell on repeated lapses.
    - Same-day HARD (assisted correction) schedules +1 day overnight consolidation (not +3d!).
    - Short-term cramming factor prevents rapid same-day repetition from inflating intervals.
    """
    r = retrievability(elapsed_days, stability)
    delta_d = -_W6 * (rating - 3)
    d_linear = difficulty + delta_d * ((10.0 - difficulty) / 9.0)
    d_next = _clamp(_W7 * _D0_GOOD + (1.0 - _W7) * d_linear, 1.0, 10.0)

    if rating == AGAIN:
        # FSRS-5 post-lapse stability (capped cleanly to prompt timely revisit without total amnesia)
        s_forget = _W11 * (d_next ** -_W12) * (((stability + 1.0) ** _W13) - 1.0) * math.exp(_W14 * (1.0 - r))
        s_next = _clamp(min(stability * 0.5, max(1.0, s_forget)), 1.0, 2.0)
        return s_next, d_next

    if rating == HARD:
        # Correction or assisted attempt: overnight +1d consolidation on same day; cautious growth later.
        if elapsed_days <= 0:
            s_next = 1.0
        elif stability < 4.0:
            s_next = _clamp(max(stability * 1.25, 2.0), 1.0, 4.0)
        else:
            s_next = _clamp(stability * 1.12, 2.0, 10.0)
        return s_next, d_next

    # GOOD or EASY (verified independent recall)
    if elapsed_days <= 0 or r > 0.95:
        # FSRS-5 short-term stability guard: prevent same-day cramming from inflating long intervals!
        short_mult = math.exp(_W17 * (rating - 3 + _W18))
        cap = 3.0 if same_item else 5.0
        s_next = _clamp(stability * min(short_mult, 1.5 if same_item else 1.8), 1.0, cap)
        return s_next, d_next

    # Standard FSRS-5 recall stability gain (grows meaningfully only after real spacing)
    hard_pen = _W15 if rating == HARD else 1.0
    easy_bon = _W16 if rating == EASY else 1.0
    gain = math.exp(_W8) * (11.0 - d_next) * (stability ** -_W9) * (math.exp(_W10 * (1.0 - r)) - 1.0) * hard_pen * easy_bon
    if same_item:
        # Re-doing the exact same question is weaker evidence than an unseen similar variant
        s_next = _clamp(stability * (1.0 + gain * 0.45), 2.0, 14.0)
    else:
        s_next = _clamp(stability * (1.0 + gain), 2.0, MAX_DAYS)
    return s_next, d_next


def _event_from_followup(f):
    """Map one saved 订正 / 复测 record into (day, rating, same_item, kind_label).

    Prefers explicit structured parent/auto verdicts (`[核定:...]`) over regex fallback,
    and ignores unverified `待家长核对` submissions so unverified guesses never advance FSRS.
    """
    if f.get('followup_basis') == 'history':
        return None
    day = _parse_day(f.get('day')) or _parse_day(f.get('created'))
    if day is None:
        return None
    kind = str(f.get('followup_kind') or '').strip()
    assist = str(f.get('assistance') or '').strip()
    rel = str(f.get('practice_relation') or '').strip()
    note = str(f.get('note') or '')

    if kind == '待家长核对':
        return None
    if _VERDICT_FAIL in note:
        return (day, AGAIN, False, '复测仍错')
    if _VERDICT_PASS in note:
        return (day, GOOD, rel != '相近的新题或新片段', '独立新题复测' if rel == '相近的新题或新片段' else '独立复测')
    if _VERDICT_HELP in note:
        return (day, HARD, True, '提示后理顺')

    if _FAIL_CUE.search(note):
        return (day, AGAIN, False, '复测仍错')
    if kind == '订正':
        return (day, HARD, True, '已订正')
    if kind in ('复测', '独立复测'):
        if assist == '独立尝试':
            if rel == '相近的新题或新片段':
                return (day, GOOD, False, '独立新题复测')
            return (day, GOOD, True, '独立复测')
        return (day, HARD, True, '辅助复测')
    return (day, HARD, True, kind or '跟进')


def _event_from_retry(retry):
    """Map one current-basis topic_retries row into (day, rating, same_item, kind_label)."""
    day = _epoch_day(retry.get('created_at'))
    if day is None:
        return None
    outcome = str(retry.get('outcome') or '').strip()
    if outcome == 'independent_correct':
        return (day, GOOD, False, '独立新题再试对')
    if outcome == 'independent_wrong':
        return (day, AGAIN, False, '独立新题再试错')
    if outcome in ('not_independent', 'parent_check', 'not_new'):
        return (day, HARD, True, '非独立或原题再试')
    return None


def schedule_wrong(record, followups=(), retries=(), today=None):
    """Compute a read-only FSRS review plan for one wrong-question record.

    Returns None when the record's basis is pending verification or marked not-wrong.
    Otherwise returns a compact dict with no '%' and no '已掌握'.
    """
    note = str(record.get('note') or '')
    if '待核（未判定' in note or '待重新核对是否仍错' in note:
        return None
    if '识别误差不算错' in note:
        return None

    today_date = _parse_day(today) or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    origin_day = _parse_day(record.get('day')) or _parse_day(record.get('created')) or today_date

    # Initial state right after making the mistake: high difficulty, 1-day stability.
    stability = 1.0
    difficulty = 6.8
    last_day = origin_day
    events = []

    for f in followups or ():
        ev = _event_from_followup(f)
        if ev is not None:
            events.append(ev)
    for rt in retries or ():
        ev = _event_from_retry(rt)
        if ev is not None:
            events.append(ev)

    events.sort(key=lambda e: e[0])
    independent_passes = 0
    last_label = '原错题'
    last_rating = AGAIN

    for ev_day, rating, same_item, label in events:
        elapsed = max(0, (ev_day - last_day).days)
        effective_rating = rating
        # Second+ well-spaced independent fresh-item pass earns Easy progression.
        if rating == GOOD and not same_item and independent_passes >= 1 and elapsed >= 6:
            effective_rating = EASY
        stability, difficulty = _step(stability, difficulty, elapsed, effective_rating, same_item=same_item)
        if rating == GOOD and not same_item:
            independent_passes += 1
        elif rating == AGAIN:
            independent_passes = 0
        last_day = max(last_day, ev_day)
        last_label = label
        last_rating = rating

    recommended_days = _next_interval(stability)
    next_day = last_day + dt.timedelta(days=recommended_days)
    elapsed_now = max(0, (today_date - last_day).days)
    overdue_days = max(0, (today_date - next_day).days)
    due_now = next_day <= today_date

    # Urgency score (0..100 integer) for sorting priority consolidation only (never a percentage).
    r_now = retrievability(elapsed_now, stability)
    forget_pressure = (1.0 - r_now) * 70.0
    if not events:
        urgency = int(_clamp(round(65.0 + min(35.0, elapsed_now * 5.0)), 1, 100))
    elif last_rating == AGAIN:
        urgency = int(_clamp(round(75.0 + min(25.0, overdue_days * 5.0)), 1, 100))
    elif due_now:
        urgency = int(_clamp(round(50.0 + forget_pressure * 0.45 + min(20.0, overdue_days * 3.0)), 1, 100))
    else:
        urgency = int(_clamp(round(forget_pressure * 0.5), 1, 49))

    if not events:
        stage_label = '待首次订正'
        reason = '尚未订正，建议尽早完成订正并在1至3天内安排首次独立复测。'
    elif last_rating == AGAIN:
        stage_label = '复测仍错 · 需短期再练'
        reason = '最近一次复测仍有错误，间隔已自动缩短，建议%d天内换相近新题再试。' % recommended_days
    elif due_now:
        stage_label = '已到期 · 建议今日复测' if overdue_days == 0 else '已逾期%d天 · 优先复测' % overdue_days
        reason = '上次为%s（%s），按记忆曲线推算今日遗忘风险升高，建议独立换新题复测。' % (last_label, last_day.isoformat())
    elif independent_passes == 0:
        stage_label = '订正后待独立复测'
        reason = '上次为%s，尚未经过独立新题验证，建议 %s（+%d天）复测。' % (last_label, next_day.isoformat(), recommended_days)
    else:
        stage_label = '巩固中 · 下次 %s 复测' % next_day.isoformat()[5:]
        reason = '已通过%d次独立新题验证，按间隔曲线下次建议 %s（+%d天）再查。' % (independent_passes, next_day.isoformat(), recommended_days)

    return dict(
        recommended_days=recommended_days,
        next_review_on=next_day.isoformat(),
        last_review_on=last_day.isoformat(),
        due_now=due_now,
        overdue_days=overdue_days,
        urgency=urgency,
        independent_passes=independent_passes,
        stage_label=stage_label,
        reason=reason,
    )

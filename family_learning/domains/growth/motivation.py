"""M2 Mental Health & Growth Motivation Engine (SDT + Growth Mindset + Big-Five Temperament Adaptation).

Pure Python standard library; zero new services or external frameworks.
Read paths are strictly 0-DDL (check sqlite_master before querying) and return
warm defaults when unconfigured. Write paths create narrow tables on first use
inside the caller's transaction.

Child-facing payloads are strictly single-child isolated and sanitized:
- Never expose parent private notes, teacher answer keys, praise coaching scripts,
  overload diagnostics, or other children's records.
- Never generate mastery percentages, sibling rankings, streak penalties, or
  negative/clinical personality labels.
"""
import datetime as dt
import re

TZ = dt.timezone(dt.timedelta(hours=8))


class MotivationError(ValueError):
    def __init__(self, message, status=400, code='invalid_motivation_request'):
        super().__init__(message)
        self.status = status
        self.code = code


PROFILE_CATALOG = {
    'curiosity_style': {
        'label': '好奇与理解方式',
        'hint': '参考开放性倾向，只用于调节提示语与切入方式',
        'options': [
            {'value': 'why_first', 'label': '先懂为什么', 'desc': '讲清原理和来龙去脉再动手练'},
            {'value': 'hands_on', 'label': '动手试一试', 'desc': '先做一道小例子，在操作里找感觉'},
            {'value': 'story', 'label': '故事与情境', 'desc': '放进生活场景或故事里更容易记住'},
        ],
    },
    'structure_need': {
        'label': '任务秩序与节律',
        'hint': '参考尽责性倾向，用来决定分步颗粒度',
        'options': [
            {'value': 'step_by_step', 'label': '分步打勾', 'desc': '喜欢清晰步骤，每做完一步划掉一项'},
            {'value': 'timebox', 'label': '短时专注盒', 'desc': '适合 5–15 分钟短块专注，到点喘口气'},
            {'value': 'flexible', 'label': '自主排顺序', 'desc': '喜欢自己挑先做哪科，掌控节奏更有劲'},
        ],
    },
    'social_energy': {
        'label': '互动与求助方式',
        'hint': '参考外向度与归属需求，帮助家长选对陪伴姿势',
        'options': [
            {'value': 'teach_back', 'label': '讲给家长听', 'desc': '喜欢当小老师复述思路，讲完记得更牢'},
            {'value': 'co_work', 'label': '安静陪开头', 'desc': '开头 5 分钟有人安静陪在旁边最容易进入状态'},
            {'value': 'independent', 'label': '独立安静区', 'desc': '更喜欢不被频繁打断，卡住了再主动招手'},
        ],
    },
    'sensitivity_care': {
        'label': '面对难题与压力的防护',
        'hint': '参考情绪敏感度，决定防压迫与过载阈值',
        'options': [
            {'value': 'gentle_start', 'label': '轻启动护自信', 'desc': '清单太长容易发怵；默认只亮眼前 1 件事、5 分钟轻启动'},
            {'value': 'steady', 'label': '稳步按节奏', 'desc': '常规展示列表，保持平稳节奏与适度休息'},
            {'value': 'challenge', 'label': '喜欢闯难题', 'desc': '有余力时愿意先啃难一点的题，享受攻克感'},
        ],
    },
}

AUTONOMY_SUGGESTIONS = ('自由阅读', '画画与手工', '科学小问号', '运动放松', '听故事或音乐')

MOOD_OPTIONS = {
    'ready': {'label': '精力不错', 'reply': '状态挺稳！挑一件顺手的小事开头吧。'},
    'calm': {'label': '平平淡淡', 'reply': '平平淡淡也很好，先试 5 分钟，顺了就接着走。'},
    'tired': {'label': '有点累', 'reply': '累了就别硬扛，可以先按暂停键歇 3 分钟，或只做最轻的一件。'},
    'stuck': {'label': '有点卡壳', 'reply': '卡壳说明大脑正在长新连接。可以歇一会儿，或点一下找家长搭把手。'},
}

DEFAULT_PROFILE = {
    'curiosity_style': 'why_first',
    'structure_need': 'step_by_step',
    'social_energy': 'teach_back',
    'sensitivity_care': 'gentle_start',
    'autonomy_pick': '自由阅读',
}

VALID_OPTIONS = {
    key: {opt['value'] for opt in spec['options']}
    for key, spec in PROFILE_CATALOG.items()
}

EVENT_KINDS = frozenset({'mood', 'pause', 'help_request', 'autonomy_explore', 'focus_order'})
_ALLOWED_PROFILE_FIELDS = frozenset({'child_id', *DEFAULT_PROFILE.keys()})
_ALLOWED_EVENT_FIELDS = frozenset({'kind', 'mood', 'text', 'item_id', 'request_key', 'day'})
_PRIVATE_MARKER_RE = re.compile(r'(参考答案|教师参考|标准答案|正确答案|原答[:：]|答案[:：]).*')
_PREFIX_CLEAN_RE = re.compile(r'^(【待核】|错题[:：]|语文错题[:：]?|数学错题[:：]?|英语错题[:：]?|科学错题[:：]?)+')


def _now_iso(now=None):
    if now is None:
        return dt.datetime.now(TZ).isoformat(timespec='seconds')
    if isinstance(now, dt.datetime):
        return now.isoformat(timespec='seconds')
    return str(now)


def _today_iso(today=None):
    if today:
        return str(today)
    return dt.datetime.now(TZ).date().isoformat()


def _has_table(c, name):
    return c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _ensure(c):
    c.execute("""CREATE TABLE IF NOT EXISTS child_motivation_profiles (
        child_id TEXT PRIMARY KEY,
        curiosity_style TEXT NOT NULL DEFAULT 'why_first',
        structure_need TEXT NOT NULL DEFAULT 'step_by_step',
        social_energy TEXT NOT NULL DEFAULT 'teach_back',
        sensitivity_care TEXT NOT NULL DEFAULT 'gentle_start',
        autonomy_pick TEXT NOT NULL DEFAULT '自由阅读',
        updated_at TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS child_motivation_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        child_id TEXT NOT NULL,
        day TEXT NOT NULL,
        kind TEXT NOT NULL,
        mood TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL DEFAULT '',
        item_id TEXT NOT NULL DEFAULT '',
        request_key TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )""")
    c.execute(
        "CREATE INDEX IF NOT EXISTS idx_motivation_events_child_day "
        "ON child_motivation_events(child_id, day, id)"
    )
    c.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_motivation_events_req "
        "ON child_motivation_events(child_id, request_key) WHERE request_key <> ''"
    )


def read_profile(c, child_id):
    """Read one child's temperament/motivation profile. Strictly 0-DDL."""
    base = dict(DEFAULT_PROFILE, child_id=child_id, configured=False, updated_at='', version=0)
    if not child_id or not _has_table(c, 'child_motivation_profiles'):
        return base
    row = c.execute(
        'SELECT child_id,curiosity_style,structure_need,social_energy,sensitivity_care,autonomy_pick,updated_at,version '
        'FROM child_motivation_profiles WHERE child_id=?',
        (child_id,),
    ).fetchone()
    if row is None:
        return base
    out = dict(base)
    for k in ('curiosity_style', 'structure_need', 'social_energy', 'sensitivity_care'):
        if row[k] in VALID_OPTIONS[k]:
            out[k] = row[k]
    if isinstance(row['autonomy_pick'], str) and row['autonomy_pick'].strip():
        out['autonomy_pick'] = row['autonomy_pick'].strip()[:40]
    out['configured'] = True
    out['updated_at'] = row['updated_at'] or ''
    out['version'] = int(row['version'] or 1)
    return out


def save_profile(c, child_id, payload, now=None):
    """Validate and upsert one child's motivation preferences inside caller's write tx."""
    if not isinstance(payload, dict):
        raise MotivationError('偏好设置格式不正确')
    extra = set(payload) - _ALLOWED_PROFILE_FIELDS
    if extra:
        raise MotivationError('包含未允许的偏好字段')
    if not isinstance(child_id, str) or not child_id.strip():
        raise MotivationError('请先选择孩子')
    _ensure(c)
    current = read_profile(c, child_id)
    next_vals = {k: current[k] for k in DEFAULT_PROFILE}
    for k in ('curiosity_style', 'structure_need', 'social_energy', 'sensitivity_care'):
        if k in payload:
            val = payload[k]
            if not isinstance(val, str) or val not in VALID_OPTIONS[k]:
                raise MotivationError(f'“{PROFILE_CATALOG[k]["label"]}”选项无效')
            next_vals[k] = val
    if 'autonomy_pick' in payload:
        pick = payload['autonomy_pick']
        if not isinstance(pick, str):
            raise MotivationError('每日自主探索主题必须是文字')
        pick = re.sub(r'\s+', ' ', pick).strip()
        if len(pick) > 40:
            raise MotivationError('每日自主探索主题请控制在 40 字以内')
        next_vals['autonomy_pick'] = pick or DEFAULT_PROFILE['autonomy_pick']
    stamp = _now_iso(now)
    c.execute(
        """INSERT INTO child_motivation_profiles
           (child_id, curiosity_style, structure_need, social_energy, sensitivity_care, autonomy_pick, updated_at, version)
           VALUES (?, ?, ?, ?, ?, ?, ?, 1)
           ON CONFLICT(child_id) DO UPDATE SET
             curiosity_style=excluded.curiosity_style,
             structure_need=excluded.structure_need,
             social_energy=excluded.social_energy,
             sensitivity_care=excluded.sensitivity_care,
             autonomy_pick=excluded.autonomy_pick,
             updated_at=excluded.updated_at,
             version=child_motivation_profiles.version + 1""",
        (
            child_id,
            next_vals['curiosity_style'],
            next_vals['structure_need'],
            next_vals['social_energy'],
            next_vals['sensitivity_care'],
            next_vals['autonomy_pick'],
            stamp,
        ),
    )
    return read_profile(c, child_id)


def record_child_event(c, child_id, day, payload, now=None):
    """Idempotently save a child camp check-in event (mood/pause/help/autonomy/focus_order)."""
    if not isinstance(payload, dict):
        raise MotivationError('提交格式不正确')
    if set(payload) - _ALLOWED_EVENT_FIELDS:
        raise MotivationError('请求包含未允许的字段')
    kind = payload.get('kind')
    if not isinstance(kind, str) or kind not in EVENT_KINDS:
        raise MotivationError('不支持的营地记录类型')
    if not isinstance(day, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        raise MotivationError('日期格式不正确')
    mood = ''
    if kind == 'mood':
        raw_mood = payload.get('mood')
        if not isinstance(raw_mood, str) or raw_mood not in MOOD_OPTIONS:
            raise MotivationError('请选择当前心情状态')
        mood = raw_mood
    elif 'mood' in payload and payload['mood'] not in ('', None):
        raise MotivationError('该操作不需要填写心情字段')
    text = payload.get('text', '')
    if text is None:
        text = ''
    if not isinstance(text, str):
        raise MotivationError('文字内容格式不正确')
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) > 240:
        raise MotivationError('文字内容请控制在 240 字以内')
    if kind == 'autonomy_explore' and not text:
        raise MotivationError('写一句今天想自己探索的小事吧')
    item_id = payload.get('item_id', '')
    if item_id is None:
        item_id = ''
    if not isinstance(item_id, str) or len(item_id) > 80:
        raise MotivationError('事项标识无效')
    item_id = item_id.strip()
    if kind == 'focus_order' and not item_id:
        raise MotivationError('请先选择想先做的那一项功课')
    req_key = payload.get('request_key', '')
    if req_key is None:
        req_key = ''
    if not isinstance(req_key, str) or len(req_key) > 80:
        raise MotivationError('提交编号无效')
    req_key = req_key.strip()

    _ensure(c)
    if req_key:
        existing = c.execute(
            'SELECT id,child_id,day,kind,mood,text,item_id,created_at FROM child_motivation_events '
            'WHERE child_id=? AND request_key=?',
            (child_id, req_key),
        ).fetchone()
        if existing is not None:
            return dict(existing)
    stamp = _now_iso(now)
    cur = c.execute(
        'INSERT INTO child_motivation_events(child_id,day,kind,mood,text,item_id,request_key,created_at) '
        'VALUES(?,?,?,?,?,?,?,?)',
        (child_id, day, kind, mood, text, item_id, req_key, stamp),
    )
    return dict(
        id=cur.lastrowid,
        child_id=child_id,
        day=day,
        kind=kind,
        mood=mood,
        text=text,
        item_id=item_id,
        created_at=stamp,
    )


def today_events(c, child_id, day):
    """Read today's child check-in signals. Strictly 0-DDL."""
    summary = {
        'day': day,
        'mood': '',
        'mood_label': '',
        'mood_reply': '',
        'mood_at': '',
        'pause_count': 0,
        'last_pause_at': '',
        'help_requests': [],
        'autonomy_explore': '',
        'autonomy_at': '',
        'focus_item_id': '',
    }
    if not child_id or not day or not _has_table(c, 'child_motivation_events'):
        return summary
    rows = c.execute(
        'SELECT id,kind,mood,text,item_id,created_at FROM child_motivation_events '
        'WHERE child_id=? AND day=? ORDER BY id ASC',
        (child_id, day),
    ).fetchall()
    for r in rows:
        kind = r['kind']
        if kind == 'mood' and r['mood'] in MOOD_OPTIONS:
            summary['mood'] = r['mood']
            summary['mood_label'] = MOOD_OPTIONS[r['mood']]['label']
            summary['mood_reply'] = MOOD_OPTIONS[r['mood']]['reply']
            summary['mood_at'] = r['created_at'] or ''
        elif kind == 'pause':
            summary['pause_count'] += 1
            summary['last_pause_at'] = r['created_at'] or ''
        elif kind == 'help_request':
            summary['help_requests'].append({
                'id': r['id'],
                'text': r['text'] or '希望家长来搭把手',
                'item_id': r['item_id'] or '',
                'created_at': r['created_at'] or '',
            })
        elif kind == 'autonomy_explore' and r['text']:
            summary['autonomy_explore'] = r['text']
            summary['autonomy_at'] = r['created_at'] or ''
        elif kind == 'focus_order' and r['item_id']:
            summary['focus_item_id'] = r['item_id']
    summary['help_requests'] = summary['help_requests'][-5:]
    return summary


def recent_implicit_signals(c, child_id, today, days=14):
    """Read last N days of child camp events to infer invisible adaptation hints (0-DDL)."""
    out = {'days': days, 'pause_total': 0, 'help_total': 0, 'tired_stuck_days': 0, 'ready_days': 0, 'autonomy_days': 0, 'total_events': 0}
    if not child_id or not today or not _has_table(c, 'child_motivation_events'):
        return out
    try:
        cutoff = (dt.date.fromisoformat(str(today)) - dt.timedelta(days=days)).isoformat()
    except ValueError:
        return out
    rows = c.execute(
        'SELECT day,kind,mood FROM child_motivation_events WHERE child_id=? AND day>=? ORDER BY id ASC',
        (child_id, cutoff),
    ).fetchall()
    tired_days, ready_days, auto_days = set(), set(), set()
    for r in rows:
        out['total_events'] += 1
        k = r['kind']
        if k == 'pause':
            out['pause_total'] += 1
        elif k == 'help_request':
            out['help_total'] += 1
        elif k == 'mood':
            if r['mood'] in ('tired', 'stuck'):
                tired_days.add(r['day'])
            elif r['mood'] == 'ready':
                ready_days.add(r['day'])
        elif k == 'autonomy_explore':
            auto_days.add(r['day'])
    out['tired_stuck_days'] = len(tired_days)
    out['ready_days'] = len(ready_days)
    out['autonomy_days'] = len(auto_days)
    return out


def read_state(c, child_id, day):
    """Read profile, today's signals, and 14-day implicit signals in one pass (0-DDL)."""
    return {
        'profile': read_profile(c, child_id),
        'signals': today_events(c, child_id, day),
        'recent': recent_implicit_signals(c, child_id, day, days=14),
    }


def resolve_implicit_adaptation(profile, recent):
    """Silently refine defaults from observed behavior so parents don't face a 17-button questionnaire."""
    effective = dict(profile)
    recent = recent or {}
    notes = []
    configured = bool(profile.get('configured'))

    if not configured:
        if recent.get('pause_total', 0) >= 2 or recent.get('tired_stuck_days', 0) >= 2:
            effective['sensitivity_care'] = 'gentle_start'
            notes.append('近期观察到孩子在卡壳或累时会用暂停放松，已悄悄保持「轻启动·每次只看 1 件事 + 5 分钟开头」，无需手动填表。')
        elif recent.get('ready_days', 0) >= 3 and recent.get('tired_stuck_days', 0) == 0:
            effective['sensitivity_care'] = 'steady'
            notes.append('近两周孩子状态比较平稳，已自动保持「稳步按节奏」展示；觉得多时孩子仍可一键只看 1 件事。')
        if recent.get('help_total', 0) >= 2:
            effective['social_energy'] = 'co_work'
            notes.append('孩子卡住时愿意主动招手求助，开头 5 分钟安静陪坐往往最省力。')

    if not notes:
        if configured:
            notes.append('正按你微调过的偏好悄悄适配孩子端展示与负荷阈值（平时无需反复设置，需要调整时展开即可）。')
        else:
            notes.append('已默认启用「轻启动护自信」隐形适配（孩子端一次只亮 1 件事、5 分钟起步），系统会随日常使用悄悄调整，不用先填问卷。')

    return effective, ' '.join(notes)


def adaptations(profile):
    """Deterministic, transparent adaptation hints derived from non-labeling preferences."""
    curiosity = profile.get('curiosity_style', 'why_first')
    structure = profile.get('structure_need', 'step_by_step')
    social = profile.get('social_energy', 'teach_back')
    sensitivity = profile.get('sensitivity_care', 'gentle_start')

    focus_first = sensitivity == 'gentle_start'
    micro_min = 5 if (sensitivity == 'gentle_start' or structure == 'timebox') else 10
    overload_threshold = {'gentle_start': 3, 'steady': 4, 'challenge': 5}.get(sensitivity, 3)

    welcome_map = {
        ('gentle_start', 'why_first'): '一次只看眼前 1 件事，先试 5 分钟，弄懂一个小道理就超棒。',
        ('gentle_start', 'hands_on'): '一次只看眼前 1 件事，先动手试 5 分钟，动起来就会顺很多。',
        ('gentle_start', 'story'): '一次只看眼前 1 件事，把它当成今天的小探险，先试 5 分钟。',
        ('challenge', 'why_first'): '选一件你想先攻克的事，想透原理再下手，节奏由你定。',
        ('challenge', 'hands_on'): '挑一件最想攻克的任务先试手，看看今天能跨过几个卡点。',
        ('challenge', 'story'): '挑一件最想先做的事，带着好奇心出发吧。',
    }
    welcome_cue = welcome_map.get(
        (sensitivity, curiosity),
        '先挑一项自己想先做的事，做完歇一会儿，再看看今天的成长。',
    )

    help_prompt = {
        'teach_back': '卡住时别着急，试着把题意讲给家长听，讲着讲着灵感就来了。',
        'co_work': '开头有点难？可以请家长安静陪你开个头，顺过前 5 分钟就会轻松很多。',
        'independent': '卡住了可以先按「我的暂停键」歇 3 分钟换换脑子，需要时再招手找家长。',
    }.get(social, '卡住了很正常，可以歇 3 分钟，也可以随时请家长搭把手。')

    parent_tip_parts = []
    if sensitivity == 'gentle_start':
        parent_tip_parts.append('清单压迫感会放大畏难：先陪孩子挑 1 件 5 分钟内能上手的小事，再谈后面')
    elif sensitivity == 'challenge':
        parent_tip_parts.append('孩子愿意接受适度挑战：先肯定拆解策略，不因卡壳急着代答')
    else:
        parent_tip_parts.append('保持平稳节奏，完成一段后留出喘气时间')
    if social == 'teach_back':
        parent_tip_parts.append('复盘时请他当“小老师”讲一遍思路，胜过家长反复讲解')
    elif social == 'co_work':
        parent_tip_parts.append('开头 5 分钟安静陪坐帮他越过启动阻力，进入状态后逐步退后')
    else:
        parent_tip_parts.append('给足不被打断的独立空间，等他主动招手再介入')

    return {
        'focus_first_mode': focus_first,
        'micro_start_minutes': micro_min,
        'overload_threshold': overload_threshold,
        'welcome_cue': welcome_cue,
        'help_prompt': help_prompt,
        'parent_strategy_tip': '；'.join(parent_tip_parts) + '。',
    }


def _safe_child_title(raw_title, subject=''):
    text = str(raw_title or '').strip()
    text = _PRIVATE_MARKER_RE.sub('', text)
    text = _PREFIX_CLEAN_RE.sub('', text).strip(' ：:·|-')
    text = re.sub(r'\s+', ' ', text).strip()
    if not text:
        text = f'{subject}学习小步' if subject else '一次认真尝试'
    return text[:48] + ('…' if len(text) > 48 else '')


def sanitize_child_text(raw, limit=200):
    """Strip parent-private markers, percentage mastery, and '已掌握' before rendering to child."""
    text = str(raw or '').strip()
    text = _PRIVATE_MARKER_RE.sub('', text)
    text = text.replace('%', '％').replace('已掌握', '稳步巩固中')
    text = re.sub(r'\s+', ' ', text).strip()
    return text[:limit]


def _is_unresolved_wrong(record):
    title = str(record.get('title') or '').strip()
    note = str(record.get('note') or '')
    if '【待核】' in title or '待核（未判定' in note or '家长核定：不算错' in note:
        return True
    if title.startswith(('错题：', '错题:')) or '错题：' in title[:8]:
        return True
    if '【题目】' in note and '【孩子原答】' in note:
        return True
    return False


def victory_wall(child_name, records, limit=8):
    """Derive child-safe growth-mindset victories strictly from this child's own records.

    Privacy guarantee: NEVER includes record['note'], teacher answers, parent comments,
    or other children's rows.
    """
    own = [r for r in (records or []) if r.get('child') == child_name]
    by_id = {r['id']: r for r in own if isinstance(r.get('id'), int)}

    # Collect followups per parent record id
    followups_by_parent = {}
    for r in own:
        fk = r.get('followup_kind') or ''
        rel = r.get('related_record_id')
        if fk in ('订正', '复测', '独立复测') and isinstance(rel, int):
            followups_by_parent.setdefault(rel, []).append(r)

    wins = []
    seen_keys = set()

    # 1. Resolved wrong questions (retest wins & corrections)
    for parent_id, fups in followups_by_parent.items():
        parent = by_id.get(parent_id)
        if not parent:
            continue
        p_note = str(parent.get('note') or '')
        if '待核（未判定' in p_note or '家长核定：不算错' in p_note:
            continue
        latest = max(fups, key=lambda x: (str(x.get('day') or ''), int(x.get('id') or 0)))
        fk = latest.get('followup_kind') or '订正'
        is_retest = fk in ('复测', '独立复测')
        subj = str(parent.get('subject') or latest.get('subject') or '综合').strip() or '综合'
        title = _safe_child_title(parent.get('title') or latest.get('title'), subj)
        day = str(latest.get('day') or parent.get('day') or '')
        key = ('wrong_win', parent_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        wins.append({
            'id': f'win-{parent_id}-{latest.get("id", 0)}',
            'day': day,
            'subject': subj,
            'title': title,
            'kind': 'retest_win' if is_retest else 'correction_step',
            'badge_label': '独立跨过卡点' if is_retest else '认真订正一步',
            'encouragement': (
                '上次遇到卡点，你靠自己重新试了一遍——大脑又长出新连接了！'
                if is_retest
                else '把卡住的地方理顺了，每一次订正都是在给大脑升级。'
            ),
        })

    # 2. Standalone progress & interest moments (excluding raw wrong items & linked followups already counted)
    for r in own:
        fk = r.get('followup_kind') or ''
        rel = r.get('related_record_id')
        if fk in ('订正', '复测', '独立复测') and isinstance(rel, int):
            continue
        cat = str(r.get('category') or '')
        if cat not in ('学习进展', '兴趣'):
            continue
        if cat == '学习进展' and _is_unresolved_wrong(r):
            continue
        subj = str(r.get('subject') or ('自主探索' if cat == '兴趣' else '成长')).strip() or '成长'
        title = _safe_child_title(r.get('title'), subj)
        day = str(r.get('day') or '')
        rid = r.get('id', 0)
        key = ('moment', rid)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        is_interest = cat == '兴趣'
        wins.append({
            'id': f'moment-{rid}',
            'day': day,
            'subject': subj,
            'title': title,
            'kind': 'interest_spark' if is_interest else 'progress_note',
            'badge_label': '自主探索火花' if is_interest else '成长小脚印',
            'encouragement': (
                '好奇心是最好的引擎，保留这份自己想去探索的热情！'
                if is_interest
                else '又留下一个踏实的脚印，持续的小步积累最有力。'
            ),
        })

    wins.sort(key=lambda w: (w['day'], w['kind'] == 'retest_win', w['id']), reverse=True)
    return wins[:limit]


def praise_cues(child_name, profile, records, signals, today):
    """Generate 1-3 concrete, evidence-backed process-praise coaching scripts for parents."""
    today_iso = _today_iso(today)
    try:
        cutoff = (dt.date.fromisoformat(today_iso) - dt.timedelta(days=7)).isoformat()
    except ValueError:
        cutoff = ''

    wins = victory_wall(child_name, records, limit=12)
    recent_wins = [w for w in wins if not cutoff or (w['day'] and w['day'] >= cutoff)]
    cues = []

    retest = next((w for w in recent_wins if w['kind'] == 'retest_win'), None)
    if retest:
        cues.append({
            'focus': '肯定攻克策略（胜任感）',
            'script': f'“上次【{retest["subject"]}】的「{retest["title"]}」还卡了一下，这周你愿意重新试并理顺了，说明一步步拆开想这个方法真管用！”',
            'evidence': f'{retest["day"]} · {retest["badge_label"]}',
        })
    else:
        corr = next((w for w in recent_wins if w['kind'] == 'correction_step'), None)
        if corr:
            cues.append({
                'focus': '把错误变成成长信号（成长型思维）',
                'script': f'“刚才【{corr["subject"]}】「{corr["title"]}」你没有逃避，而是把错处认真订正明白了，这正是大脑长新连接的时候。”',
                'evidence': f'{corr["day"]} · {corr["badge_label"]}',
            })

    if signals.get('pause_count', 0) > 0 or signals.get('help_requests'):
        cues.append({
            'focus': '肯定自我调节与求助（心理安全）',
            'script': '“今天遇到卡壳时你主动按下暂停/找我搭把手，没有硬扛着发脾气，这是特别成熟的学习习惯。”',
            'evidence': f'今日暂停 {signals.get("pause_count", 0)} 次 · 求助 {len(signals.get("help_requests") or [])} 次',
        })

    if signals.get('autonomy_explore'):
        cues.append({
            'focus': '看见自主探索（自主感）',
            'script': f'“看到你今天自己安排了「{signals["autonomy_explore"]}」，我很喜欢你为自己的好奇心留时间。”',
            'evidence': f'{signals.get("day", today_iso)} · 今日自主探索',
        })
    else:
        prog = next((w for w in recent_wins if w['kind'] in ('progress_note', 'interest_spark')), None)
        if prog and len(cues) < 2:
            cues.append({
                'focus': '肯定持续投入（过程归因）',
                'script': f'“我注意到你最近在【{prog["subject"]}】留下了「{prog["title"]}」这份认真记录，稳稳往前走比一次考满分更重要。”',
                'evidence': f'{prog["day"]} · {prog["badge_label"]}',
            })

    if not cues:
        adapt = adaptations(profile)
        cues.append({
            'focus': '开启无压正向对话（归属感）',
            'script': '“今天不用一下做完所有事，你挑一件最顺手的小事先试 5 分钟，做完我们再一起看。”',
            'evidence': adapt['parent_strategy_tip'],
        })

    return cues[:3]


def overload_guard(profile, signals, overdue_count=0, due_review_count=0):
    """Evaluate child mental-load guardrail without punishing or diagnosing."""
    adapt = adaptations(profile)
    threshold = adapt['overload_threshold']
    active_load = max(0, int(overdue_count or 0)) + max(0, int(due_review_count or 0))
    mood = signals.get('mood') or ''
    helps = signals.get('help_requests') or []
    pauses = int(signals.get('pause_count') or 0)

    reasons = []
    if mood in ('tired', 'stuck'):
        reasons.append(f'孩子今天在营地表达「{MOOD_OPTIONS[mood]["label"]}」')
    if helps:
        reasons.append(f'孩子今天发出了 {len(helps)} 次「需要搭把手」求助')
    if pauses >= 2:
        reasons.append(f'孩子今天已使用暂停休息 {pauses} 次')
    if active_load >= threshold:
        reasons.append(f'待清逾期与到期复习合计 {active_load} 项（高于当前舒适阈值 {threshold} 项）')

    if (
        active_load >= threshold + 2
        or (mood in ('tired', 'stuck') and active_load >= threshold)
        or (helps and mood in ('tired', 'stuck'))
    ):
        level = 'high'
        suggestion = '建议今晚先减量保休息和亲子关系：只保留 1–2 件最关键的事，其余复习往后顺延，不硬扛。'
    elif reasons:
        level = 'caution'
        suggestion = '建议放慢节奏：先共情回应孩子的卡点或累意，挑 1 件 5 分钟能完成的小事恢复信心。'
    else:
        level = 'ok'
        suggestion = '当前学习负荷在舒适区间内，继续保持“自主开头 + 具体过程肯定”。'

    return {
        'level': level,
        'active_load': active_load,
        'threshold': threshold,
        'reasons': reasons,
        'suggestion': suggestion,
    }


def build_parent_snapshot(child, records, today, state, overdue_count=0, due_review_count=0):
    """Parent-facing motivation & mental-health coaching snapshot."""
    profile = state['profile']
    signals = state['signals']
    effective_profile, implicit_hint = resolve_implicit_adaptation(profile, state.get('recent'))
    adapt = adaptations(effective_profile)
    wins = victory_wall(child['name'], records, limit=6)
    return {
        'child_id': child['id'],
        'profile': profile,
        'effective_profile': effective_profile,
        'implicit_hint': implicit_hint,
        'catalog': PROFILE_CATALOG,
        'autonomy_suggestions': list(AUTONOMY_SUGGESTIONS),
        'adaptations': adapt,
        'today_signals': signals,
        'victories': wins,
        'victory_count': len(wins),
        'praise_cues': praise_cues(child['name'], effective_profile, records, signals, today),
        'praise_rule': '夸具体策略、努力与自我调节，不贴「真聪明 / 又粗心」特质标签，不比较兄弟。',
        'overload_guard': overload_guard(effective_profile, signals, overdue_count=overdue_count, due_review_count=due_review_count),
    }


def build_child_snapshot(child, records, today, state):
    """Child-facing growth camp snapshot (strictly isolated and sanitized)."""
    profile = state['profile']
    signals = state['signals']
    effective_profile, _ = resolve_implicit_adaptation(profile, state.get('recent'))
    adapt = adaptations(effective_profile)
    wins = victory_wall(child['name'], records, limit=8)
    return {
        'today': _today_iso(today),
        'focus_first_mode': adapt['focus_first_mode'],
        'micro_start_minutes': adapt['micro_start_minutes'],
        'welcome_cue': adapt['welcome_cue'],
        'help_prompt': adapt['help_prompt'],
        'autonomy_pick': effective_profile.get('autonomy_pick') or DEFAULT_PROFILE['autonomy_pick'],
        'autonomy_suggestions': list(AUTONOMY_SUGGESTIONS),
        'mood_options': [
            {'value': k, 'label': v['label'], 'reply': v['reply']}
            for k, v in MOOD_OPTIONS.items()
        ],
        'checkin': signals,
        'victories': wins,
        'victory_count': len(wins),
        'growth_note': '这里只记录你认真尝试和跨过卡点的脚印：不排名、不扣分，卡住了可以随时歇一会儿或找家长搭把手。',
    }

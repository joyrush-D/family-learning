"""M6 Multi-Mistake Progressive Practice Generator + Cognitive Error Causes + Paper-Photo Grading.

Produces 1-5 structured mistake drafts from a single photographed exam page and/or voice note,
each equipped with:
  - Neutral cognitive error cause (`prereq_gap | concept_mix | constraint_miss | step_skip | recall_slip`)
  - Optional normalized `bbox` `[x1, y1, x2, y2]` (0..1000) for client-side Canvas cropping & ink erasure
  - 2-3 scaffolded improvement questions (`warmup` -> `variant` -> `transfer`)
  - Whitelisted `lab_spec` JSON (edulab-style safe parameterized inline SVG micro-labs)
  - Optional `audio_text` for English active-recall dictation
  - Deterministic arithmetic verification (`math_verifier`) + 1-shot DeepTutor auto-correction

SECURITY & PEDAGOGY INVARIANT:
- `parent_reference` and `expected_answer` are STRICTLY parent/backend-only and stripped before Child Camp.
- `hints` are Socratic micro-hints (never give away copyable final answers).
"""
import re

from ...core import llm
from . import math_verifier, scaffolds


ERROR_CAUSES = {
    'prereq_gap': {'label': '前置概念待巩固', 'strategy': '先退回 1 步先修小概念热身，再做原题型'},
    'concept_mix': {'label': '易混概念辨析', 'strategy': '通过对比示例与可视化实验拉开两个概念边界'},
    'constraint_miss': {'label': '审题漏关键条件', 'strategy': '先圈关键词/单位/否定词，再动手作答'},
    'step_skip': {'label': '中间步骤跳跃', 'strategy': '拆出显性 1-2-3 中间步，标记退位/移项/要点'},
    'recall_slip': {'label': '提取滑失（偶发笔误）', 'strategy': '用 1 道快变式 + 隔夜轻提取加固即可'},
}
_VALID_LAB_TYPES = frozenset(('borrow', 'div_remainder', 'fraction', 'area', 'number_line', 'segment_bar'))

_ITEM_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['role', 'role_label', 'prompt', 'hints', 'coach_question', 'parent_reference', 'answer_type', 'expected_answer', 'audio_text'],
    'properties': {
        'role': {'type': 'string', 'enum': ['warmup', 'variant', 'transfer']},
        'role_label': {'type': 'string'},
        'prompt': {'type': 'string'},
        'hints': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 2},
        'coach_question': {'type': 'string'},
        'parent_reference': {'type': 'string'},
        'answer_type': {'type': 'string', 'enum': ['math', 'remainder', 'english_spell', 'chinese_exact', 'open']},
        'expected_answer': {'type': 'string'},
        'audio_text': {'type': 'string'},
    },
}

_TRANSCRIBE_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['items'],
    'properties': {
        'items': {
            'type': 'array',
            'minItems': 1,
            'maxItems': 6,
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['item_no', 'subject', 'question_text', 'child_written', 'unclear_flag', 'unclear_note', 'bbox'],
                'properties': {
                    'item_no': {'type': 'string'},
                    'subject': {'type': 'string'},
                    'question_text': {'type': 'string'},
                    'child_written': {'type': 'string'},
                    'unclear_flag': {'type': 'boolean'},
                    'unclear_note': {'type': 'string'},
                    'bbox': {'type': 'array', 'items': {'type': 'integer'}, 'minItems': 0, 'maxItems': 4},
                },
            },
        },
    },
}

_PRACTICE_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['subject', 'wrong_title', 'wrong_summary', 'error_cause', 'encouragement', 'items'],
    'properties': {
        'subject': {'type': 'string'},
        'wrong_title': {'type': 'string'},
        'wrong_summary': {'type': 'string'},
        'error_cause': {'type': 'string', 'enum': list(ERROR_CAUSES.keys())},
        'encouragement': {'type': 'string'},
        'items': {'type': 'array', 'minItems': 2, 'maxItems': 3, 'items': _ITEM_SCHEMA},
    },
}

_MULTI_MISTAKES_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['mistakes'],
    'properties': {
        'mistakes': {
            'type': 'array',
            'minItems': 1,
            'maxItems': 5,
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['subject', 'wrong_title', 'wrong_summary', 'error_cause', 'encouragement', 'bbox', 'items'],
                'properties': {
                    'subject': {'type': 'string'},
                    'wrong_title': {'type': 'string'},
                    'wrong_summary': {'type': 'string'},
                    'error_cause': {'type': 'string', 'enum': list(ERROR_CAUSES.keys())},
                    'encouragement': {'type': 'string'},
                    'bbox': {
                        'type': 'array',
                        'items': {'type': 'integer'},
                        'minItems': 0,
                        'maxItems': 4,
                    },
                    'items': {'type': 'array', 'minItems': 2, 'maxItems': 3, 'items': _ITEM_SCHEMA},
                },
            },
        },
    },
}

_PAPER_GRADE_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['verdict', 'summary', 'item_results'],
    'properties': {
        'verdict': {'type': 'string', 'enum': ['independent_pass', 'helped_pass', 'still_wrong']},
        'summary': {'type': 'string'},
        'item_results': {
            'type': 'array',
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['item_id', 'observed_answer', 'status', 'note'],
                'properties': {
                    'item_id': {'type': 'string'},
                    'observed_answer': {'type': 'string'},
                    'status': {'type': 'string', 'enum': ['correct', 'wrong', 'unclear']},
                    'note': {'type': 'string'},
                },
            },
        },
    },
}

_JUDGMENT_WORDS_RE = re.compile(r'(又?粗心|马虎|太笨|真笨|好蠢|考砸|不及格|怎么老错|说了[好多几八十]+遍|不长记性|太差)')


def _clean_neutral_title(raw):
    s = _JUDGMENT_WORDS_RE.sub('', str(raw or ''))
    s = re.sub(r'[，,。！!？?；;]{2,}', '，', s)
    s = re.sub(r'\s+', ' ', s).strip(' ，,。！!？?')
    return s


def _sanitize_lab_spec(spec):
    if not isinstance(spec, dict):
        return None
    ltype = str(spec.get('type') or '').strip()
    if ltype not in _VALID_LAB_TYPES:
        return None
    out = {'type': ltype}
    for k, v in spec.items():
        if k == 'type':
            continue
        if isinstance(v, (int, float)) and -1000 <= v <= 10000:
            out[k] = v
        elif isinstance(v, str) and len(v) <= 24:
            out[k] = v
    return out


def _sanitize_bbox(bbox):
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return []
    try:
        vals = [max(0, min(1000, int(v))) for v in bbox]
    except (TypeError, ValueError):
        return []
    if vals[2] <= vals[0] or vals[3] <= vals[1]:
        return []
    return vals


def infer_error_cause(text, subject=''):
    s = str(text or '')
    if any(k in s for k in ('单位', '看错', '漏看', '审题', '没看清', '问的是', '多看', '漏条件')):
        return 'constraint_miss'
    if any(k in s for k in ('混淆', '搞混', '周长', '面积', '形近字', '同音字', '戴', '带', '时态', '单复数', '区分')):
        return 'concept_mix'
    if any(k in s for k in ('忘退位', '忘进位', '漏写', '跳步', '没标', '步骤', '移项', '抄错')):
        return 'step_skip'
    if any(k in s for k in ('听不懂', '不会', '原理', '概念', '余数', '通分', '分数', '不懂')):
        return 'prereq_gap'
    return 'recall_slip'


def _default_coach_question(role, hints):
    if role == 'warmup':
        return '先不急着算结果，请孩子指着例题说说：第一步要先看哪个数字或条件？'
    if role == 'transfer':
        return '做完后先别急着对答案：让孩子当小老师，把每一步怎么想的口头讲一遍，再自己检查一遍。'
    if hints:
        return f'如果孩子卡住，先轻声问一句：「{hints[0]}」'
    return '引导孩子把中间步骤写出来，问一句：“这一步的数字是怎么变过来的？”'


def _norm_items(raw_items):
    out = []
    raw_list = list(raw_items or [])[:3]
    role_defaults = {'warmup': '例题带看', 'variant': '引导练习', 'transfer': '独立做并自查'}
    stage_defaults_3 = {
        'warmup': (3, '第 1 段（约 3 分钟 · 带看例题）'),
        'variant': (6, '第 2 段（约 6 分钟 · 引导练习）'),
        'transfer': (6, '第 3 段（约 6 分钟 · 独立做并自己检查）'),
    }
    stage_defaults_2 = {
        'warmup': (5, '第 1 段（约 5 分钟 · 带看例题）'),
        'variant': (10, '第 2 段（约 10 分钟 · 引导后独立做并自查）'),
        'transfer': (10, '第 2 段（约 10 分钟 · 独立做并自己检查）'),
    }
    valid_types = ('math', 'remainder', 'english_spell', 'chinese_exact', 'open')
    smap = stage_defaults_3 if len(raw_list) >= 3 else stage_defaults_2
    for idx, it in enumerate(raw_list, 1):
        role = it.get('role') if it.get('role') in role_defaults else ('warmup' if idx == 1 else ('transfer' if idx == 3 else 'variant'))
        hints = [str(h).strip()[:160] for h in (it.get('hints') or []) if str(h).strip()][:2]
        if not hints:
            hints = ['先放慢一点，把题目里的关键数字或关键词圈出来看看。']
        atype = str(it.get('answer_type') or 'open').strip().lower()
        if atype not in valid_types:
            atype = 'open'
        exp = str(it.get('expected_answer') or '').strip()[:120]
        if not exp:
            atype = 'open'
        mins, stitle = smap.get(role, (5, f'第 {idx} 段（约 5 分钟）'))
        coach_q = str(it.get('coach_question') or '').strip()[:220] or _default_coach_question(role, hints)
        item = {
            'id': f'q{idx}',
            'role': role,
            'role_label': str(it.get('role_label') or role_defaults[role])[:24],
            'stage_minutes': int(it.get('stage_minutes') or mins),
            'stage_title': str(it.get('stage_title') or stitle)[:48],
            'coach_question': coach_q,
            'prompt': str(it.get('prompt') or '').strip()[:500],
            'hints': hints,
            'parent_reference': str(it.get('parent_reference') or '').strip()[:400],
            'answer_type': atype,
            'expected_answer': exp,
        }
        audio_text = str(it.get('audio_text') or '').strip()[:120]
        if audio_text:
            item['audio_text'] = audio_text
        lab = _sanitize_lab_spec(it.get('lab_spec'))
        if lab:
            item['lab_spec'] = lab
        out.append(item)
    return [x for x in out if x['prompt']]


def transcribe_paper_photo(cfg, child, image_items, note=''):
    """M7 Step 1 (0-DDL): Verbatim-transcribe child's handwritten work BEFORE judging right/wrong or generating practice."""
    clean_note = str(note or '').strip()[:600]
    state = llm.model_state(cfg.data)
    llm_err = ''
    if state.get('configured') and image_items:
        user_parts = [{
            'type': 'text',
            'text': (
                f'孩子年级：{child.get("grade") or "小学"}。\n'
                f'家长补充说明：{clean_note or "（无额外说明，请转写图中可见题目及孩子手写答案）"}\n'
                '请把图片中涉及的题目原文与孩子实际手写答案原样转写出来，保留孩子原来的写法和错误，不要帮孩子改正！'
            ),
        }]
        for raw_bytes, mime in list(image_items)[:4]:
            user_parts.append({'type': 'image_url', 'image_url': {'url': llm.image_data_url(raw_bytes, mime)}})
        try:
            res = llm.chat_json(
                [
                    {
                        'role': 'system',
                        'content': (
                            '你是一位严谨的试卷手写转写助手。当前是“家长先核对原写”环节，必须严格遵守：\n'
                            '1. 只做原样转写：分别输出 item_no（题号，如“第3题”）、subject（数学/语文/英语/科学/综合）、'
                            'question_text（印刷/原题面）、child_written（孩子实际手写的算式或答案，原样保留错字、错数或漏写，绝不帮孩子改正！）；\n'
                            '2. 严禁判定对错，严禁给评价，严禁出巩固题；\n'
                            '3. 任何字迹模糊、被涂改、反光遮挡或拿不准的数字/符号，必须置 unclear_flag=true，'
                            '并在 unclear_note 明确标出题号和看不清的位置（例如“第3题十位手写数字像1也像7，请家长确认”）；看得很清楚则 unclear_flag=false、unclear_note=""；\n'
                            '4. bbox 返回该题在第一张图中的归一化位置 [x1,y1,x2,y2]（0..1000 整数），无法定位返回 []。严格返回 JSON。'
                        ),
                    },
                    {'role': 'user', 'content': user_parts},
                ],
                _TRANSCRIBE_SCHEMA,
                'family_m7_photo_transcribe',
                data_path=cfg.data,
                db_path=cfg.db_path,
                timeout=45,
                max_tokens=1800,
            )
            items = []
            for idx, it in enumerate(list(res.get('items') or [])[:6], 1):
                qtxt = str(it.get('question_text') or '').strip()[:360]
                cw = str(it.get('child_written') or '').strip()[:240]
                if not qtxt and not cw:
                    continue
                items.append({
                    'id': f't{idx}',
                    'item_no': str(it.get('item_no') or f'第{idx}题').strip()[:20],
                    'subject': str(it.get('subject') or _detect_local_subject(f'{qtxt} {clean_note}') or '数学')[:24],
                    'question_text': qtxt,
                    'child_written': cw,
                    'unclear_flag': bool(it.get('unclear_flag')),
                    'unclear_note': str(it.get('unclear_note') or '').strip()[:160],
                    'bbox': _sanitize_bbox(it.get('bbox')),
                })
            if items:
                return {'source': 'llm', 'items': items, 'llm_error': ''}
        except (llm.LLMUnavailable, llm.LLMError) as e:
            llm_err = str(e)

    # Clean offline / degraded fallback: never silently pretend AI read the photo!
    subj = _detect_local_subject(clean_note)
    m_no = re.search(r'(第\s*[0-9一二三四五六七八九十]+\s*题)', clean_note)
    item_no = m_no.group(1).replace(' ', '') if m_no else '第1题'
    m_written = re.search(r'(?:算成|写成|答成|写成了|填了|写了)\s*([^\s，,。；;]{1,32})', clean_note)
    guessed_written = m_written.group(1) if m_written else ''
    unclear_note = (
        f'{item_no} AI 视觉识图失败（{llm_err}），本次未读取照片内容，请去「营地与设置」更新密钥，或先对照原图手动填写题目与孩子原写'
        if llm_err
        else f'{item_no} 当前未配置视觉识图模型（本地模式），请对照原图核对并补填题目与孩子实际写的答案'
    )
    return {
        'source': 'local',
        'llm_error': llm_err,
        'items': [{
            'id': 't1',
            'item_no': item_no,
            'subject': subj if subj != '综合' else '数学',
            'question_text': clean_note or '（请对照原图简写题面，如 42 - 15）',
            'child_written': guessed_written,
            'unclear_flag': True,
            'unclear_note': unclear_note,
            'bbox': [],
        }],
    }


def _local_math_practice(text, seen_prompts=(), difficulty_policy='first_attempt'):
    """Deterministic tailored math practice with real-number parameterized `lab_spec` + 15-min parent coaching prompts."""
    seen_blob = ' '.join(str(p) for p in (seen_prompts or ()))
    hold_level = difficulty_policy == 'hold_same_level'

    # 1. Subtraction with borrowing
    m_sub = re.search(r'(\d{2,3})\s*[-−]\s*(\d{1,3})', text)
    if m_sub or any(k in text for k in ('退位', '借位', '减法')):
        candidates = (
            [(32, 15, 24, 16), (41, 16, 33, 18), (52, 17, 43, 18)]
            if hold_level
            else [(52, 17, 43, 18), (61, 26, 54, 19), (73, 28, 62, 27), (84, 39, 71, 25)]
        )
        v1, v2, t1, t2 = candidates[0]
        for pair in candidates:
            if f'{pair[0]} - {pair[1]}' not in seen_blob:
                v1, v2, t1, t2 = pair
                break
        ans = v1 - v2
        lab_borrow = {'type': 'borrow', 'a': v1, 'b': v2}
        lab_seg = {'type': 'segment_bar', 'a': t1, 'b': t2, 'label_a': '原有绘本', 'label_b': '借走'}
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '保难度同型例题' if hold_level else '例题带看（热身）',
                'prompt': f'先把 {v1} 想成捆好的铅笔：拆开 1 捆十变成 10 支散的，{v1} 可以写成「{(v1 // 10 - 1) * 10} + ？」（填问号里的数）',
                'hints': [
                    f'原来有 {v1 // 10} 捆十和 {v1 % 10} 支散的，拆开 1 捆后，散的铅笔多了 10 支。',
                    f'算一算 10 + {v1 % 10} 等于多少？',
                ],
                'coach_question': f'先不急着列竖式，问孩子：「{v1} 里拆开 1 捆十给个位，十位还剩几捆？散的变成几支？」',
                'parent_reference': f'拆成 {(v1 // 10 - 1) * 10} + {10 + v1 % 10}，帮孩子看见十位少了 1、个位多了 10。',
                'answer_type': 'math', 'expected_answer': str(10 + v1 % 10),
                'lab_spec': lab_borrow,
            },
            {
                'role': 'variant', 'role_label': '保难度引导跟练' if hold_level else '引导练习（换新数字）',
                'prompt': f'用刚才拆捆的办法算一算新题：{v1} - {v2} = ？（写下你的计算过程和结果）',
                'hints': [
                    f'个位 {v1 % 10} 不够减 {v2 % 10}，先向十位退 1 当 10，用 {10 + v1 % 10} 减 {v2 % 10}。',
                    f'十位被退走 1 之后还剩 {v1 // 10 - 1}，再减 {v2 // 10}。',
                ],
                'coach_question': f'让孩子先在十位点一个退位小点，问一句：「个位算完后，十位现在是几减 {v2 // 10}？」',
                'parent_reference': f'参考结果：{v1} - {v2} = {ans}（十位退 1 后是 {v1 // 10 - 1} - {v2 // 10} = {ans // 10}）。',
                'answer_type': 'math', 'expected_answer': str(ans),
                'lab_spec': lab_borrow,
            },
            {
                'role': 'transfer', 'role_label': '独立做并自己检查',
                'prompt': f'生活小场景：书架上有 {t1} 本绘本，借走了 {t2} 本，还剩多少本？做完自己用加法验算，并口头说说“十位为什么要少 1”。',
                'hints': ['先画两条线段判断是求“一共”还是求“还剩”，再注意个位不够减时的退位。'],
                'coach_question': '这题先忍住不提示，等孩子独立写完自查后，请他当小老师讲一遍“十位为什么少 1”，确认不是蒙的。',
                'parent_reference': f'参考结果：{t1} - {t2} = {t1 - t2}；能说清“拆了 1 个十给个位，所以十位少 1”就是真懂了。',
                'answer_type': 'open', 'expected_answer': '',
                'lab_spec': lab_seg,
            },
        ])

    # 2. Negative numbers / number line (middle/upper elementary)
    if any(k in text for k in ('负数', '正负', '有理数', '数轴')) or re.search(r'-\d+\s*[+\-]', text):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '在数轴上站在 -3 的位置，向右走 5 格，会停在数字几？（可打开下方数轴演示）',
                'hints': ['向右走是“加上正数”：先走 3 格回到 0，再多走 2 格。'],
                'parent_reference': '参考结果：-3 + 5 = 2。',
                'answer_type': 'math', 'expected_answer': '2',
                'lab_spec': {'type': 'number_line', 'start': -3, 'step': 5},
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '计算新题：-4 + 7 = ？（先在脑海或数轴里看看越过 0 之后还多几格）',
                'hints': ['从 -4 向右走 4 格到 0，总共走 7 格，还会超过 0 几格？'],
                'parent_reference': '参考结果：-4 + 7 = 3。',
                'answer_type': 'math', 'expected_answer': '3',
                'lab_spec': {'type': 'number_line', 'start': -4, 'step': 7},
            },
        ])

    # 3. Perimeter & Area
    if any(k in text for k in ('周长', '面积', '长方形', '正方形')):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '一个长 5 米、宽 3 米的小花园，给它外圈围一圈木栅栏（求周长），一共需要多少米栅栏？',
                'hints': ['长方形有两条长和两条宽：先算长 + 宽，再乘 2。'],
                'parent_reference': '参考结果：(5 + 3) × 2 = 16（米）。',
                'answer_type': 'math', 'expected_answer': '16',
                'lab_spec': {'type': 'area', 'w': 5, 'h': 3},
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '还是这个长 5 米、宽 3 米的小花园，往里面铺满 1 平方米草砖（求面积），需要多少块？',
                'hints': ['每行能铺 5 块，一共铺 3 行，用乘法数总格子数。'],
                'parent_reference': '参考结果：5 × 3 = 15（平方米）。重点确认周长与面积公式不再混淆。',
                'answer_type': 'math', 'expected_answer': '15',
                'lab_spec': {'type': 'area', 'w': 5, 'h': 3},
            },
        ])

    # 4. Carry addition
    m_add = re.search(r'(\d{2,3})\s*[+＋]\s*(\d{1,3})', text)
    if m_add or any(k in text for k in ('进位', '加法')):
        candidates = [(38, 25), (47, 26), (59, 24)]
        v1, v2 = next((p for p in candidates if f'{p[0]} + {p[1]}' not in seen_blob), candidates[0])
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': f'先看个位：{v1 % 10} + {v2 % 10} = ？（算完想想满 10 后往十位进几）',
                'hints': ['先把两个个位加起来，超过 10 的那 1 个十要进到十位。'],
                'parent_reference': f'参考结果：{v1 % 10} + {v2 % 10} = {v1 % 10 + v2 % 10}（满十进一）。',
                'answer_type': 'math', 'expected_answer': str(v1 % 10 + v2 % 10),
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': f'试做这道新题：{v1} + {v2} = ？（记得给进上来的 1 做个小记号）',
                'hints': [f'个位满十向十位进 1，十位算 {v1 // 10} + {v2 // 10} + 1。'],
                'parent_reference': f'参考结果：{v1} + {v2} = {v1 + v2}。',
                'answer_type': 'math', 'expected_answer': str(v1 + v2),
            },
        ])

    # 5. Division / remainder
    if any(k in text for k in ('余数', '除法', '÷')):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '把 11 颗草莓每盘放 3 颗，能装满几盘？盘外还多几颗？（写如：3余2）',
                'hints': ['想 3 的乘法口诀：三几最接近 11 且不超过 11？'],
                'parent_reference': '3 盘余 2 颗（11 ÷ 3 = 3 …… 2）。',
                'answer_type': 'remainder', 'expected_answer': '3余2',
                'lab_spec': {'type': 'div_remainder', 'total': 11, 'group': 3},
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '23 块积木每 4 块搭一座小塔，最多能搭几座完整小塔？还剩几块？',
                'hints': ['先算四几二十，剩下的积木一定比 4 块少！'],
                'parent_reference': '23 ÷ 4 = 5 …… 3，确认孩子知道余数必须小于除数 4。',
                'answer_type': 'remainder', 'expected_answer': '5余3',
                'lab_spec': {'type': 'div_remainder', 'total': 23, 'group': 4},
            },
        ])

    # 6. Fractions
    if any(k in text for k in ('分数', '通分', '几分之几')):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '把一张披萨平均切 4 块，先吃 1 块，又吃 2 块，一共吃了这张披萨的几分之几？（如 3/4）',
                'hints': ['每一块的大小没变（还是 4 份里的 1 份），只需要数吃了几块。'],
                'parent_reference': '1/4 + 2/4 = 3/4（分母不变，只加分子）。',
                'answer_type': 'math', 'expected_answer': '3/4',
                'lab_spec': {'type': 'fraction', 'num1': 1, 'den1': 4, 'num2': 2, 'den2': 4},
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '想一想：1/2 和 1/4 块大小不一样，先把 1/2 变成同样大小的 4 等份，再算 1/2 + 1/4 = ？',
                'hints': ['把 1/2 那一大块再从中间切一刀，就变成了几个 1/4？'],
                'parent_reference': '1/2 = 2/4，所以 2/4 + 1/4 = 3/4。',
                'answer_type': 'math', 'expected_answer': '3/4',
                'lab_spec': {'type': 'fraction', 'num1': 1, 'den1': 2, 'num2': 1, 'den2': 4},
            },
        ])

    # 7. Decimals
    if any(k in text for k in ('小数', '小数点')):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '2.5 元加 1.3 元等于多少元？（把元对元、角对角，小数点对齐）',
                'hints': ['先算 5 角 + 3 角 = 8 角，再算 2 元 + 1 元 = 3 元。'],
                'parent_reference': '参考结果：2.5 + 1.3 = 3.8。',
                'answer_type': 'math', 'expected_answer': '3.8',
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '计算新题：3.5 + 1.25 = ？（注意 3.5 的百分位可以补 0 看成 3.50 再对齐小数点）',
                'hints': ['3.50 的小数点与 1.25 竖着对齐，从百分位加起。'],
                'parent_reference': '参考结果：3.5 + 1.25 = 4.75。',
                'answer_type': 'math', 'expected_answer': '4.75',
            },
        ])

    # 8. General math fallback (with segment bar for word problems)
    sc = scaffolds.math_concept_card(text)
    lab = {'type': 'segment_bar', 'a': 24, 'b': 16, 'label_a': '第一段', 'label_b': '第二段'} if any(k in text for k in ('应用题', '线段', '相差', '一共', '还剩')) else None
    return _norm_items([
        {
            'role': 'warmup', 'role_label': '热身超小步',
            'prompt': f'先热身一小步：{sc["micro_step"]}',
            'hints': [sc['life_analogy'][:120]],
            'parent_reference': f'前置概念：{sc["prereq_name"]}。',
            'lab_spec': lab,
        },
        {
            'role': 'variant', 'role_label': '变式巩固',
            'prompt': f'回到今天卡住的这道题型（{sc["concept"]}）：把步骤写成 1、2、3 三步，再独立重算一遍！',
            'hints': ['每写完一步都回看一眼数字有没有抄错或漏单位。'],
            'parent_reference': sc['check_prompt'],
            'lab_spec': lab,
        },
    ])


def _local_english_practice(text):
    """Split English practice cleanly into Grammar vs Vocabulary/Phonics (with active-recall audio)."""
    if scaffolds.detect_english_kind(text) == 'grammar':
        clean = _clean_neutral_title(text)[:36] or '英语语法句型'
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '找时间/主语信号词',
                'prompt': f'针对「{clean}」：先写出决定动词变形的 1 个信号词（比如主语是 he/she/it，或时间词 yesterday/now/every day）：',
                'hints': ['看到 every day / often 看主语是否三单；看到 yesterday / last 动词变过去式；看到 now 用 be + doing。'],
                'parent_reference': '确认孩子先圈出“主语/时间信号词”再决定词形，而不是凭感觉蒙。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'variant', 'role_label': '语境词形变式',
                'prompt': '看主语信号词填空：She usually ______ (read) picture books in the evening.',
                'hints': ['时间词 usually 表示经常习惯，主语 She 是第三人称单数，动词末尾要加什么？'],
                'parent_reference': '参考答案：reads（一般现在时第三人称单数加 -s）。',
                'answer_type': 'english_spell', 'expected_answer': 'reads',
                'audio_text': 'She usually reads picture books in the evening.',
            },
            {
                'role': 'transfer', 'role_label': '仿写一句新表达',
                'prompt': '按刚才的语法规则，换一个你熟悉的主语和动作，自己写一句完整的英文短句：',
                'hints': ['先检查主语是谁、时间是什么时候，再核对动词形态。'],
                'parent_reference': '只要主谓一致或时态对应正确，立刻肯定孩子“先找信号词”的审题动作。',
                'answer_type': 'open', 'expected_answer': '',
            },
        ])

    words = scaffolds.extract_english_words(text)
    w = words[0] if words else 'library'
    card = scaffolds.english_word_card(w)
    blank_sent = re.sub(re.escape(w), '______', card['sentence'], flags=re.IGNORECASE)
    if '______' not in blank_sent:
        blank_sent = 'I practice the word ______ today.'
    ph_txt = '、'.join(p['chunk'] for p in (card.get('phonics') or []))
    return _norm_items([
        {
            'role': 'warmup', 'role_label': '听音拼写（遮盖记忆）',
            'prompt': f'点上方喇叭听两遍发音（释义：{card["meaning"] or "目标核心词"}，共 {len(w)} 个字母），不看答案直接听写拼出这个词：',
            'hints': [
                f'自然拼读音节：{card["syllables"]}' + (f'（重点组合：{ph_txt}）' if ph_txt else ''),
                f'记忆提示：{card["memory_tip"]}',
            ],
            'parent_reference': f'正确拼写：{w}（音节 {card["syllables"]} {card.get("ipa", "")}）',
            'answer_type': 'english_spell', 'expected_answer': w,
            'audio_text': w,
        },
        {
            'role': 'variant', 'role_label': '语境辨词填空',
            'prompt': f'听整句或读句子，把正确单词填进横线：{blank_sent}',
            'hints': ['结合整句话意思回忆刚才的拼写，特别留意中间容易漏的字母。'],
            'parent_reference': f'参考例句：{card["sentence"]}',
            'answer_type': 'english_spell', 'expected_answer': w,
            'audio_text': card['sentence'],
        },
        {
            'role': 'transfer', 'role_label': '自己造一小句',
            'prompt': f'用刚才练的这个词写一句属于你自己的短句（3–7 个词就行）：',
            'hints': ['可以从 "I like ..."、"We went to ..." 或 "This is ..." 开头。'],
            'parent_reference': '只要用词表意贴切即可肯定，鼓励在生活情境中复现。',
            'answer_type': 'open', 'expected_answer': '',
        },
    ])


def _local_chinese_practice(text):
    """4 high-leverage K12 Chinese tracks: typo/radical, poetry recitation, reading 3-step, writing."""
    kind = scaffolds.detect_chinese_kind(text)
    clean = _clean_neutral_title(text)[:36] or '语文卡点'

    if kind == 'poetry':
        # Extract quoted verse line if parent provided one (e.g. 「床前明月光」)
        m_quote = re.search(r'[「“"《]([^」”"》]{4,24})[」”"》]', str(text or ''))
        verse = m_quote.group(1).strip() if m_quote else ''
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '先想画面与易错字',
                'prompt': f'针对「{clean}」：先用一句话说出这句诗/课文描绘的画面，并指出最容易写错的那 1 个字是什么偏旁：',
                'hints': ['结合意思记偏旁，比机械抄写 10 遍记得牢得多。'],
                'parent_reference': '确认孩子理解诗句意思和关键易错字的偏旁来源。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'variant', 'role_label': '遮盖精准默写',
                'prompt': (f'盖住课本，完整默写这句（共 {len(re.sub(r"[^一-龥]", "", verse))} 字）：' if verse else '盖住课本，把刚卡住的那 1–2 句完整默写出来（系统/家长将逐字核对）：'),
                'hints': ['写完一个字停半秒，检查容易漏笔画或多一点的易错字。'],
                'parent_reference': (f'标准原句：{verse}（逐字核对偏旁与标点）。' if verse else '对照课本逐字核对，表扬写对的易错字。'),
                'answer_type': 'chinese_exact' if verse else 'open',
                'expected_answer': verse,
            },
        ])

    if kind == 'reading':
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '第 1 步：回原文定位',
                'prompt': f'针对阅读题「{clean}」：先不要写长答案，只写出你在原文中找到的 1 句关键定位句（或 2 个核心关键词）：',
                'hints': ['把题目里的名词/动词带回段落里扫读，答案 80% 藏在原句附近。'],
                'parent_reference': '先核对是否定位到正确段落/原句，解决“凭空瞎答”的核心痛点。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'variant', 'role_label': '第 2 步：三步答题槽',
                'prompt': '按三步公式把回答补完整：① 用了什么手法/抓住了什么描写 → ② 写出了对象什么特点 → ③ 表达了什么情感或道理：',
                'hints': ['三点缺一不可，先写短语再连成通顺的一句话。'],
                'parent_reference': '检查是否包含“内容/手法 + 特点 + 情感”三要素，按点肯定孩子的条理。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'transfer', 'role_label': '思路复盘',
                'prompt': '总结一句给自己看的审题提醒：下次再遇到同类阅读题，我第一步要先做什么？',
                'hints': ['例如“先回原文画定位句，再看问的是特点还是情感”。'],
                'parent_reference': '让孩子用自己的话固化答题流程。',
                'answer_type': 'open', 'expected_answer': '',
            },
        ])

    if kind == 'writing':
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '抓主干理顺病句',
                'prompt': f'针对「{clean}」：先把核心句子压缩成最简主干「谁 + 干什么」（不超过 10 个字），检查搭配顺不顺：',
                'hints': ['去掉“的/地/得”前面的修饰语，立刻能看出是不是缺主语或搭配不当。'],
                'parent_reference': '主干通顺后再加细节，解决病句和写话跑偏。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'variant', 'role_label': '感官细节扩写',
                'prompt': '给刚才的主干句子添上至少 1 个“看到的动作/表情”或“听到的声音”，扩写成一句生动的话：',
                'hints': ['把“很高兴”换成具体动作，比如“眼睛弯成月牙，忍不住跳了起来”。'],
                'parent_reference': '重点表扬孩子用具体动作/画面替代空泛形容词。',
                'answer_type': 'open', 'expected_answer': '',
            },
        ])

    # Default: 形近字 / 同音字 / 错别字字理辨析
    m_pair = re.search(r'[「“"‘]?([\u4e00-\u9fff])[」”"’]?\s*(?:和|与|、|/|跟)\s*[「“"‘]?([\u4e00-\u9fff])[」”"’]?', str(text or ''))
    if m_pair:
        c1, c2 = m_pair.group(1), m_pair.group(2)
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '字理偏旁对比',
                'prompt': f'仔细看「{c1}」和「{c2}」长得不一样的那一半（偏旁/部件），分别用它们各组 1 个你最熟悉的词：',
                'hints': [f'想想「{c1}」的偏旁和什么意思有关，「{c2}」又和什么有关。'],
                'parent_reference': f'核对「{c1}」「{c2}」组词是否准确，帮孩子通过形旁表意拉开区别。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'variant', 'role_label': '语境辨析造句',
                'prompt': f'试着用 1 句话同时把「{c1}」和「{c2}」都用进去，写完自己检查一遍有没有写串：',
                'hints': ['把两个词放进同一个小故事里，下次默写立刻能想到画面。'],
                'parent_reference': f'确认两个字在句子里位置无误，肯定孩子自己检查字形的习惯。',
                'answer_type': 'open', 'expected_answer': '',
            },
        ])

    return _norm_items([
        {
            'role': 'warmup', 'role_label': '偏旁字理定位',
            'prompt': f'针对「{clean}」：先写出最容易写错的那 1 个字/词，并用一句话说出它的偏旁和意思有什么关系：',
            'hints': ['汉字多是形声字：一边表意、一边表音，找到意思线索就不易忘。'],
            'parent_reference': '引导孩子通过偏旁与意思建立联系，取代机械重复抄写。',
            'answer_type': 'open', 'expected_answer': '',
        },
        {
            'role': 'variant', 'role_label': '语境迁移写一句',
            'prompt': '遮住原题，把刚理清的这个字/词用进一句你自己造的新句子里，并逐字自查：',
            'hints': ['写完当小检查员，再盯一遍易错字的笔画和偏旁。'],
            'parent_reference': '核对字形无误后重点表扬“先想字理、写完自查”的方法。',
            'answer_type': 'open', 'expected_answer': '',
        },
    ])


def _detect_local_subject(text, hint_subject=''):
    s = str(text or '')
    if hint_subject in ('数学', '语文', '英语', '科学') and not any(k in s for k in ('英语', '单词', '数学', '语文', '古诗', '退位', '余数', '分数')):
        return hint_subject
    if scaffolds.extract_english_words(s) or any(k in s for k in ('英语', '单词', '拼写', '时态', '三单', '单复数')):
        return '英语'
    if any(k in s for k in ('语文', '古诗', '默写', '生字', '词语', '阅读', '作文', '拼音', '错字', '形近字', '病句', '偏旁')):
        return '语文'
    if re.search(r'\d+\s*[+\-−×÷*/=]\s*\d+', s) or any(k in s for k in ('数学', '退位', '进位', '除法', '余数', '分数', '周长', '面积', '小数', '负数', '数轴', '应用题', '口算', '竖式')):
        return '数学'
    return hint_subject if hint_subject and hint_subject != '科目待定' else '综合'


def _local_single_mistake(raw_text, subject, seen_prompts=(), difficulty_policy='first_attempt'):
    subj = _detect_local_subject(raw_text, subject)
    if subj == '英语':
        items = _local_english_practice(raw_text)
    elif subj == '语文':
        items = _local_chinese_practice(raw_text)
    elif subj == '数学':
        items = _local_math_practice(raw_text, seen_prompts=seen_prompts, difficulty_policy=difficulty_policy)
    else:
        items = _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': f'对照刚才记下的这道题（{_clean_neutral_title(raw_text)[:40] or "试卷错题"}），先圈出最关键的 1 个卡点，用自己的话说说卡在哪里：',
                'hints': ['不用急着重写整道题，找到“哪一步转弯了”就成功了一半！'],
                'parent_reference': '先听孩子说出自己当时的思路，再一起补那一步。',
            },
            {
                'role': 'variant', 'role_label': '独立重练一遍',
                'prompt': '盖住原答案，按刚理顺的思路把这道题（或换个数字的同型题）独立做一遍：',
                'hints': ['做完自己当小检查员核对一遍关键步骤。'],
                'parent_reference': '做对后重点表扬孩子主动找卡点和复查的方法。',
            },
        ])
    items = math_verifier.verify_and_sanitize_items(items)
    cause = infer_error_cause(raw_text, subj)
    clean_short = _clean_neutral_title(raw_text)
    short = clean_short[:38] + ('…' if len(clean_short) > 38 else '') if clean_short else '试卷拍照错题'
    title = short if short.startswith('错题：') else f'错题：{short}'
    return {
        'source': 'local',
        'subject': subj,
        'wrong_title': title,
        'wrong_summary': raw_text or '已附试卷原件，待结合巩固题一起复盘。',
        'error_cause': cause,
        'error_cause_label': ERROR_CAUSES[cause]['label'],
        'bbox': [],
        'encouragement': '卡住的地方刚好是进步最快的地方，先做 1 道超小热身步！',
        'items': items,
    }


def _split_local_multi_text(raw_text):
    """Split explicit multi-mistake parent inputs (`1. ... 2. ...` or semicolon/newline lists) into <= 5 segments."""
    txt = str(raw_text or '').strip()
    if not txt:
        return ['']
    # 1. Numbered list like `1. xxx 2. yyy` or `1、xxx 2、yyy` or `第一题...第二题...`
    numbered = re.split(r'(?:^|\s|；|;|\n)(?:[1-5][\.、\)]|第[一二三四五1-5]题[:：]?)\s*', txt)
    numbered = [p.strip(' ；;，,') for p in numbered if len(p.strip(' ；;，,')) >= 4]
    if len(numbered) >= 2:
        return numbered[:5]
    # 2. Explicit semicolon or multi-line separation where each piece looks like a separate question
    parts = [p.strip() for p in re.split(r'[；;\n]+', txt) if len(p.strip()) >= 5]
    if len(parts) >= 2:
        return parts[:5]
    return [txt]


def generate_multi_mistakes(cfg, child, subject, text, *, image_items=(), seen_prompts=(), recent_context=None):
    """M6/M7 Core: extract 1-5 distinct mistakes + cognitive causes + bboxes + 15-min coached practice."""
    raw_text = str(text or '').strip()
    compact_text = re.sub(r'\s+', ' ', raw_text).strip()
    state = llm.model_state(cfg.data)
    ctx = recent_context if isinstance(recent_context, dict) else {}
    policy = str(ctx.get('difficulty_policy') or 'first_attempt')
    llm_err = ''

    if state.get('configured') and (image_items or compact_text):
        avoid_note = ''
        if seen_prompts:
            avoid_note = '\n请务必换新数字/新情境，避免重复孩子以前做过的这些题：' + '；'.join(str(p)[:60] for p in list(seen_prompts)[:6])
        ctx_note = ''
        if ctx.get('summary'):
            ctx_note = f'\n孩子近期学习上下文（请据此只聚焦 1 个薄弱点）：{ctx["summary"]}'
            if policy == 'hold_same_level':
                ctx_note += '\n策略要求：孩子上次仍有卡点，本次必须【保持当前难度不加难】，换一道同类型例题继续巩固。'
            elif policy == 'swap_numbers_same_type':
                ctx_note += '\n策略要求：孩子上次靠提示做对，暂不视作已会，本次必须【换一组全新数字】再练同类型题。'
        sys_prompt = (
            '你是一位温和、懂儿童心理学（SDT + 成长型思维）与 K12 学科教学法的家庭助教。'
            '家长提供了经核对的错题记录/照片描述。请整理错题（1 到 5 道；若上下文要求单点聚焦则只聚焦 1 个薄弱点）并严格返回 JSON：\n'
            '每道错题包含：\n'
            '1. subject（数学/语文/英语/科学/综合）、wrong_title（以“错题：”开头，中性知识点名，严禁出现“粗心/马虎/笨/已掌握/百分比”）、wrong_summary；\n'
            '2. error_cause（五选一：prereq_gap 前置断层 / concept_mix 概念混淆 / constraint_miss 审题漏条件 / step_skip 步骤跳跃 / recall_slip 提取滑失）；\n'
            '3. bbox：若来自试卷图片，返回该错题在第一张图中的归一化边框 [x1,y1,x2,y2]（0..1000 整数）；无图时返回空数组 []；\n'
            '4. items（2–3 道约 15 分钟三段陪练题）：warmup（第 1 段约 3 分钟·例题带看）→ variant（第 2 段约 6 分钟·引导练习）→ transfer（第 3 段约 6 分钟·独立做并自查）。\n'
            '   - 每道题必须填写 coach_question：1 句给家长直接念给孩子的苏格拉底引导问句（严禁剧透答案，仅家长小抄可见）；\n'
            '   - 学科策略：数学需保证算式精确；英语词汇题必须遮盖拼写并填 audio_text 为朗读词/句；语文古诗/错字题用字理/逐字校验（chinese_exact）；\n'
            '   - hints 严禁剧透答案；parent_reference 仅家长可见；\n'
            '   - answer_type 必填（math / remainder / english_spell / chinese_exact / open），客观题填纯 expected_answer，开放题填 ""；audio_text 无朗读需求填 ""。'
        )
        desc = (
            f'孩子年级：{child.get("grade") or "小学"}；学科线索：{subject}。\n'
            f'家长已核对说明：{compact_text or "（家长拍了试卷照片，请识别图中 1–5 道明显错题并分别出巩固题）"}'
            f'{ctx_note}{avoid_note}'
        )
        user_parts = [{'type': 'text', 'text': desc}]
        for raw_bytes, mime in list(image_items)[:4]:
            user_parts.append({'type': 'image_url', 'image_url': {'url': llm.image_data_url(raw_bytes, mime)}})
        try:
            res = llm.chat_json(
                [
                    {'role': 'system', 'content': sys_prompt},
                    {'role': 'user', 'content': user_parts if image_items else desc},
                ],
                _MULTI_MISTAKES_SCHEMA,
                'family_m6_multi_mistakes',
                data_path=cfg.data,
                db_path=cfg.db_path,
                timeout=55,
                max_tokens=3200,
            )
            parsed_mistakes = []
            all_slips = []
            for idx, m in enumerate(list(res.get('mistakes') or [])[:5], 1):
                items = math_verifier.verify_and_sanitize_items(_norm_items(m.get('items')))
                if not items:
                    continue
                for it in items:
                    all_slips.extend(it.get('verify_slips') or [])
                cause = m.get('error_cause') if m.get('error_cause') in ERROR_CAUSES else infer_error_cause(m.get('wrong_summary'), m.get('subject'))
                title = _clean_neutral_title(m.get('wrong_title') or '')
                if title and not title.startswith('错题：'):
                    title = '错题：' + title
                parsed_mistakes.append({
                    'id': f'm{idx}',
                    'source': 'llm',
                    'subject': str(m.get('subject') or subject or '科目待定')[:24],
                    'wrong_title': (title or f'错题：试卷第 {idx} 处卡点')[:100],
                    'wrong_summary': str(m.get('wrong_summary') or compact_text or '来自试卷照片')[:800],
                    'error_cause': cause,
                    'error_cause_label': ERROR_CAUSES[cause]['label'],
                    'bbox': _sanitize_bbox(m.get('bbox')),
                    'encouragement': str(m.get('encouragement') or '卡住的地方刚好是进步最快的地方，先从热身超小步开始！')[:180],
                    'items': items,
                })
            # DeepTutor 1-shot self-correction if verifier detected any arithmetic slip
            if parsed_mistakes and all_slips:
                try:
                    res2 = llm.chat_json(
                        [
                            {'role': 'system', 'content': sys_prompt},
                            {'role': 'user', 'content': f'{desc}\n\n上次生成的算式经确定性验算器查出误差，请修正后重新输出完整 JSON：{"；".join(all_slips)}'},
                        ],
                        _MULTI_MISTAKES_SCHEMA,
                        'family_m6_multi_mistakes_fix',
                        data_path=cfg.data, db_path=cfg.db_path, use_light=True, timeout=40, max_tokens=3200,
                    )
                    fixed = []
                    for idx, m in enumerate(list(res2.get('mistakes') or [])[:5], 1):
                        items2 = math_verifier.verify_and_sanitize_items(_norm_items(m.get('items')))
                        if not items2:
                            continue
                        cause = m.get('error_cause') if m.get('error_cause') in ERROR_CAUSES else infer_error_cause(m.get('wrong_summary'), m.get('subject'))
                        title = _clean_neutral_title(m.get('wrong_title') or '')
                        if title and not title.startswith('错题：'):
                            title = '错题：' + title
                        fixed.append({
                            'id': f'm{idx}', 'source': 'llm',
                            'subject': str(m.get('subject') or subject or '科目待定')[:24],
                            'wrong_title': (title or f'错题：试卷第 {idx} 处卡点')[:100],
                            'wrong_summary': str(m.get('wrong_summary') or compact_text or '来自试卷照片')[:800],
                            'error_cause': cause, 'error_cause_label': ERROR_CAUSES[cause]['label'],
                            'bbox': _sanitize_bbox(m.get('bbox')),
                            'encouragement': str(m.get('encouragement') or '先从热身超小步开始！')[:180],
                            'items': items2,
                        })
                    if fixed and all(it.get('verified', True) for fm in fixed for it in fm['items']):
                        parsed_mistakes = fixed
                except (llm.LLMUnavailable, llm.LLMError):
                    pass
            if parsed_mistakes:
                return {'source': 'llm', 'mistakes': parsed_mistakes, 'llm_error': ''}
        except (llm.LLMUnavailable, llm.LLMError) as e:
            llm_err = str(e)

    # Deterministic local multi-mistake extraction
    segments = _split_local_multi_text(raw_text)
    local_list = []
    acc_seen = list(seen_prompts or ())
    for idx, seg in enumerate(segments, 1):
        m = _local_single_mistake(seg, subject, seen_prompts=acc_seen, difficulty_policy=policy)
        m['id'] = f'm{idx}'
        local_list.append(m)
        acc_seen.extend(it['prompt'] for it in m['items'])
    return {'source': 'local', 'mistakes': local_list, 'llm_error': llm_err}


def generate_practice(cfg, child, subject, text, *, image_items=(), seen_prompts=(), recent_context=None):
    """Backward-compatible single-mistake practice helper (returns first mistake of `generate_multi_mistakes`)."""
    res = generate_multi_mistakes(cfg, child, subject, text, image_items=image_items, seen_prompts=seen_prompts, recent_context=recent_context)
    first = dict(res['mistakes'][0])
    first['source'] = res['source']
    first['llm_error'] = res.get('llm_error', '')
    return first


def grade_paper_photo(cfg, child, practice_set, image_items, note=''):
    """Paper-screen round-trip: evaluate a photographed handwritten/graded worksheet against an existing practice set.

    NEVER creates a duplicate new wrong question and NEVER preselects `independent_pass` when photo reading
    failed or all items are unclear (per Issue #366).
    """
    items = practice_set.get('items') or []
    state = llm.model_state(cfg.data)
    llm_err = ''
    if state.get('configured') and image_items and items:
        q_lines = []
        for idx, it in enumerate(items, 1):
            q_lines.append(
                f'{idx}. [{it.get("id")}] 题面：{it.get("prompt")}\n'
                f'   家长参考答案：{it.get("parent_reference") or it.get("expected_answer") or "结合思路核对"}'
            )
        user_parts = [{
            'type': 'text',
            'text': (
                f'孩子年级：{child.get("grade") or "小学"}；练习标题：{practice_set.get("title")}\n'
                f'家长补充说明：{note or "无"}\n\n'
                '下方是这份纸质巩固卷的原题与参考答案，请对照图片里孩子的手写答案/批改痕迹逐题核对，并给出整体建议 verdict：\n'
                + '\n'.join(q_lines)
            ),
        }]
        for raw_bytes, mime in list(image_items)[:3]:
            user_parts.append({'type': 'image_url', 'image_url': {'url': llm.image_data_url(raw_bytes, mime)}})
        try:
            res = llm.chat_json(
                [
                    {
                        'role': 'system',
                        'content': (
                            '你是温和、严谨的家庭作业核对助手。只对照给定练习题清单核对照片中孩子的手写作答，严禁编造看不清的笔迹。'
                            '如果全部清晰做对且无改错痕迹，verdict="independent_pass"；'
                            '如果有修改订正后做对或有提示痕迹，verdict="helped_pass"；'
                            '如果仍有错题或空题未完成，verdict="still_wrong"。'
                            '严禁使用“粗心/马虎/笨/已掌握/百分比”。严格返回 JSON。'
                        ),
                    },
                    {'role': 'user', 'content': user_parts},
                ],
                _PAPER_GRADE_SCHEMA,
                'family_m6_grade_paper_photo',
                data_path=cfg.data,
                db_path=cfg.db_path,
                timeout=45,
                max_tokens=1600,
            )
            item_results = list(res.get('item_results') or [])[:len(items)]
            all_unclear = bool(item_results) and all(ir.get('status') == 'unclear' for ir in item_results)
            verdict = '' if all_unclear else str(res.get('verdict') or '')
            if verdict not in ('', 'independent_pass', 'helped_pass', 'still_wrong'):
                verdict = ''
            summary = (
                '照片字迹不够清晰，未能可靠识别各题作答（不预选结果），请对照原图手动选择本次核定结果。'
                if all_unclear
                else str(res.get('summary') or '已对照照片完成初步核对，请家长快速确认。')[:300]
            )
            return {
                'source': 'llm',
                'llm_error': '',
                'verdict': verdict,
                'summary': summary,
                'item_results': item_results,
            }
        except (llm.LLMUnavailable, llm.LLMError) as e:
            llm_err = str(e)

    # Honest offline / failed-LLM fallback: NEVER preselect a verdict when the photo was not read!
    summary = (
        f'照片视觉核对失败（{llm_err}），未自动判题、未预选结果。请先去「营地与设置」更新密钥，或对照原图与参考答案手动选择本次真实结果：'
        if llm_err
        else '已附批改卷原图（本地模式未自动识字，不预选结果），请对照原图与下方参考答案手动选择本次真实结果：'
    )
    return {
        'source': 'local',
        'llm_error': llm_err,
        'verdict': '',
        'summary': summary,
        'item_results': [
            {'item_id': it.get('id', f'q{i}'), 'observed_answer': '', 'status': 'unclear', 'note': '请对照原图核对'}
            for i, it in enumerate(items, 1)
        ],
    }

"""M4 Progressive Practice Generator (LLM vision/text + instant deterministic local fallback).

Produces 2-3 scaffolded improvement questions from a parent's photo + voice/text mistake:
  1. `warmup`   — ultra-small confidence-building step
  2. `variant`  — fresh problem targeting the exact same skill/pitfall
  3. `transfer` — gentle "be the little teacher" or context transfer check

SECURITY & PEDAGOGY INVARIANT:
- `parent_reference` is STRICTLY parent-only and stripped before sending to the Child Growth Camp.
- `hints` are Socratic micro-hints (never give away copyable final answers).
"""
import re

from ...core import llm
from . import math_verifier, scaffolds


_PRACTICE_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['subject', 'wrong_title', 'wrong_summary', 'encouragement', 'items'],
    'properties': {
        'subject': {'type': 'string'},
        'wrong_title': {'type': 'string'},
        'wrong_summary': {'type': 'string'},
        'encouragement': {'type': 'string'},
        'items': {
            'type': 'array',
            'minItems': 2,
            'maxItems': 3,
            'items': {
                'type': 'object',
                'additionalProperties': False,
                'required': ['role', 'role_label', 'prompt', 'hints', 'parent_reference', 'answer_type', 'expected_answer'],
                'properties': {
                    'role': {'type': 'string', 'enum': ['warmup', 'variant', 'transfer']},
                    'role_label': {'type': 'string'},
                    'prompt': {'type': 'string'},
                    'hints': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 1, 'maxItems': 2},
                    'parent_reference': {'type': 'string'},
                    'answer_type': {'type': 'string', 'enum': ['math', 'remainder', 'english_spell', 'open']},
                    'expected_answer': {'type': 'string'},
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


def _norm_items(raw_items):
    out = []
    role_defaults = {'warmup': '热身超小步', 'variant': '变式巩固', 'transfer': '小老师讲一讲'}
    valid_types = ('math', 'remainder', 'english_spell', 'open')
    for idx, it in enumerate((raw_items or [])[:3], 1):
        role = it.get('role') if it.get('role') in role_defaults else ('warmup' if idx == 1 else 'variant')
        hints = [str(h).strip()[:160] for h in (it.get('hints') or []) if str(h).strip()][:2]
        if not hints:
            hints = ['先放慢一点，把题目里的关键数字或关键词圈出来看看。']
        atype = str(it.get('answer_type') or 'open').strip().lower()
        if atype not in valid_types:
            atype = 'open'
        exp = str(it.get('expected_answer') or '').strip()[:80]
        if not exp:
            atype = 'open'
        out.append({
            'id': f'q{idx}',
            'role': role,
            'role_label': str(it.get('role_label') or role_defaults[role])[:24],
            'prompt': str(it.get('prompt') or '').strip()[:500],
            'hints': hints,
            'parent_reference': str(it.get('parent_reference') or '').strip()[:400],
            'answer_type': atype,
            'expected_answer': exp,
        })
    return [x for x in out if x['prompt']]


def _local_math_practice(text, seen_prompts=()):
    """Deterministic tailored math practice when offline or LLM is unconfigured.

    Honors `seen_prompts` (DeepTutor unseen-exposure principle) so regenerating practice
    for the same mistake rotates fresh numbers instead of repeating memorized items.
    """
    seen_blob = ' '.join(str(p) for p in (seen_prompts or ()))
    # Detect subtraction with borrowing like 42-15
    m_sub = re.search(r'(\d{2,3})\s*[-−]\s*(\d{1,3})', text)
    if m_sub or any(k in text for k in ('退位', '借位', '减法')):
        candidates = [(52, 17, 43, 18), (61, 26, 54, 19), (73, 28, 62, 27), (84, 39, 71, 25)]
        v1, v2, t1, t2 = candidates[0]
        for pair in candidates:
            if f'{pair[0]} - {pair[1]}' not in seen_blob:
                v1, v2, t1, t2 = pair
                break
        ans = v1 - v2
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': f'先把 {v1} 想成捆好的铅笔：拆开 1 捆十变成 10 支散的，{v1} 可以写成「{(v1 // 10 - 1) * 10} + ？」（填问号里的数）',
                'hints': [
                    f'原来有 {v1 // 10} 捆十和 {v1 % 10} 支散的，拆开 1 捆后，散的铅笔多了 10 支。',
                    f'算一算 10 + {v1 % 10} 等于多少？',
                ],
                'parent_reference': f'拆成 {(v1 // 10 - 1) * 10} + {10 + v1 % 10}，帮孩子看见十位少了 1、个位多了 10。',
                'answer_type': 'math', 'expected_answer': str(10 + v1 % 10),
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': f'用刚才拆捆的办法算一算新题：{v1} - {v2} = ？（写下你的计算过程和结果）',
                'hints': [
                    f'个位 {v1 % 10} 不够减 {v2 % 10}，先向十位退 1 当 10，用 {10 + v1 % 10} 减 {v2 % 10}。',
                    f'十位被退走 1 之后还剩 {v1 // 10 - 1}，再减 {v2 // 10}。',
                ],
                'parent_reference': f'参考结果：{v1} - {v2} = {ans}（十位退 1 后是 {v1 // 10 - 1} - {v2 // 10} = {ans // 10}）。',
                'answer_type': 'math', 'expected_answer': str(ans),
            },
            {
                'role': 'transfer', 'role_label': '小老师讲一讲',
                'prompt': f'生活小场景：书架上有 {t1} 本绘本，借走了 {t2} 本，还剩多少本？顺便用一句话说说“十位为什么要少 1”。',
                'hints': ['先判断是求“一共”还是求“还剩”，再注意个位不够减时的退位。'],
                'parent_reference': f'参考结果：{t1} - {t2} = {t1 - t2}；能说清“拆了 1 个十给个位，所以十位少 1”就是真懂了。',
                'answer_type': 'open', 'expected_answer': '',
            },
        ])

    # Carry addition
    m_add = re.search(r'(\d{2,3})\s*[+＋]\s*(\d{1,3})', text)
    if m_add or any(k in text for k in ('进位', '加法')):
        v1, v2 = 38, 25
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '个位 8 + 5 = 13，这 13 里面可以捆成几个十、剩下几个一？',
                'hints': ['满 10 就能捆成 1 个十，看看还多出几。'],
                'parent_reference': '1 个十和 3 个一，用来建立“满十进一”的直觉。',
                'answer_type': 'open', 'expected_answer': '',
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': f'试做这道新题：{v1} + {v2} = ？（记得给进上来的 1 做个小记号哦）',
                'hints': ['先算个位 8 + 5，满十往十位写一个小 1，再把十位全部加起来。'],
                'parent_reference': f'参考结果：{v1} + {v2} = {v1 + v2}。',
                'answer_type': 'math', 'expected_answer': str(v1 + v2),
            },
        ])

    # Division / remainder
    if any(k in text for k in ('余数', '除法', '÷')):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '把 11 颗草莓每盘放 3 颗，能装满几盘？盘外还多几颗？（可写如：3余2）',
                'hints': ['想 3 的乘法口诀：三几最接近 11 且不超过 11？'],
                'parent_reference': '3 盘余 2 颗（11 ÷ 3 = 3 …… 2）。',
                'answer_type': 'remainder', 'expected_answer': '3余2',
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '23 块积木每 4 块搭一座小塔，最多能搭几座完整小塔？还剩几块？',
                'hints': ['先算四几二十，剩下的积木一定比 4 块少哦！'],
                'parent_reference': '23 ÷ 4 = 5 …… 3，确认孩子知道余数必须小于除数 4。',
                'answer_type': 'remainder', 'expected_answer': '5余3',
            },
        ])

    # Fractions
    if any(k in text for k in ('分数', '通分', '几分之几')):
        return _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': '把一张披萨平均切 4 块，先吃 1 块，又吃 2 块，一共吃了这张披萨的几分之几？（如 3/4）',
                'hints': ['每一块的大小没变（还是 4 份里的 1 份），只需要数吃了几块。'],
                'parent_reference': '1/4 + 2/4 = 3/4（分母不变，只加分子）。',
                'answer_type': 'math', 'expected_answer': '3/4',
            },
            {
                'role': 'variant', 'role_label': '变式巩固',
                'prompt': '想一想：1/2 和 1/4 块大小不一样，怎么把 1/2 变成同样大小的 4 等份，再算 1/2 + 1/4 = ？',
                'hints': ['把 1/2 那一大块再从中间切一刀，就变成了几个 1/4？'],
                'parent_reference': '1/2 = 2/4，所以 2/4 + 1/4 = 3/4。',
                'answer_type': 'math', 'expected_answer': '3/4',
            },
        ])

    # General math fallback
    sc = scaffolds.math_concept_card(text)
    return _norm_items([
        {
            'role': 'warmup', 'role_label': '热身超小步',
            'prompt': f'先热身一小步：{sc["micro_step"]}',
            'hints': [sc['life_analogy'][:120]],
            'parent_reference': f'前置概念：{sc["prereq_name"]}。',
        },
        {
            'role': 'variant', 'role_label': '变式巩固',
            'prompt': f'回到今天卡住的这道题型（{sc["concept"]}）：把步骤写成 1、2、3 三步，再独立重算一遍！',
            'hints': ['每写完一步都回看一眼数字有没有抄错或漏步骤。'],
            'parent_reference': sc['check_prompt'],
        },
    ])


def _local_english_practice(text):
    words = scaffolds.extract_english_words(text)
    w = words[0] if words else 'library'
    card = scaffolds.english_word_card(w)
    blank_sent = re.sub(re.escape(w), '______', card['sentence'], flags=re.IGNORECASE)
    if '______' not in blank_sent:
        blank_sent = 'I practice the word ______ today.'
    return _norm_items([
        {
            'role': 'warmup', 'role_label': '热身听读拼写',
            'prompt': f'按自然拼读节奏读两遍（{card["meaning"] or "目标单词"}，共 {len(w)} 个字母），遮住提示默写出来：',
            'hints': [f'音节拆解：{card["syllables"]}', f'记忆小口诀：{card["memory_tip"]}'],
            'parent_reference': f'正确拼写：{w}（音节 {card["syllables"]}）',
            'answer_type': 'english_spell', 'expected_answer': w,
        },
        {
            'role': 'variant', 'role_label': '语境填空',
            'prompt': f'把刚记住的词填进句子里：{blank_sent}',
            'hints': ['读一遍整句话，想想横线上需要刚才练的那个单词。'],
            'parent_reference': f'参考例句：{card["sentence"]}',
            'answer_type': 'english_spell', 'expected_answer': w,
        },
        {
            'role': 'transfer', 'role_label': '自己造一小句',
            'prompt': f'用 {w} 写一句属于你自己的超短英文小句（3–6 个词就行）！',
            'hints': ['可以从 "I like ..." 或 "This is my ..." 开头。'],
            'parent_reference': '只要用词表意正确即可过程表扬，不必纠结高级语法。',
            'answer_type': 'open', 'expected_answer': '',
        },
    ])


def _local_chinese_practice(text):
    clean = re.sub(r'\s+', ' ', str(text or '')).strip()[:40]
    return _norm_items([
        {
            'role': 'warmup', 'role_label': '热身看清易错处',
            'prompt': f'针对这次的「{clean or "语文卡点"}」：先说出或写出最容易写错的那 1 个字/词，再想个好记的小画面！',
            'hints': ['看看偏旁部首和意思有什么关系，编个小故事最不容易忘。'],
            'parent_reference': '引导孩子自己发现字形和字义的联系，胜过机械抄写 10 遍。',
        },
        {
            'role': 'variant', 'role_label': '换个语境用一用',
            'prompt': '遮住原题，用刚才记住的词/诗句造一个新句子，或默写一遍关键句：',
            'hints': ['写完后自己当小检查员，逐字核对一遍偏旁和标点。'],
            'parent_reference': '核对字形无误后重点表扬“自己检查出来/用对偏旁”的过程。',
        },
    ])


def generate_practice(cfg, child, subject, text, *, image_items=(), seen_prompts=()):
    """Generate wrong summary + 2-3 progressive improvement questions.

    Tries configured multimodal LLM first (especially powerful when test-paper photos are attached);
    applies deterministic math verification (`math_verifier`) and DeepTutor-style unseen-item
    deduplication (`seen_prompts`); gracefully falls back locally when LLM is unconfigured.
    """
    raw_text = re.sub(r'\s+', ' ', str(text or '')).strip()
    state = llm.model_state(cfg.data)

    if state.get('configured') and (image_items or raw_text):
        user_parts = []
        avoid_note = ''
        if seen_prompts:
            avoid_note = '\n请务必换新数字/新情境，避免重复孩子以前已经做过的这些题：' + '；'.join(str(p)[:60] for p in list(seen_prompts)[:6])
        sys_prompt = (
            '你是一位温和、懂儿童心理学（成长型思维与自决理论）的小学/初中家庭学习助教。'
            '家长刚刚上传了错题照片和/或语音文字描述。请完成两件事并严格返回 JSON：\n'
            '1. 提炼错题标题（wrong_title，以“错题：”开头，使用客观中性知识点名称，绝不照抄家长吐槽原话，严禁出现“粗心/马虎/笨/已掌握/百分比”）与错因要点（wrong_summary）。\n'
            '2. 设计 2 到 3 道循序渐进的「改进巩固新题」（items）：\n'
            '   - 第 1 题 role="warmup"（热身超小步，降低畏难情绪，帮孩子建立胜任感）；\n'
            '   - 第 2 题 role="variant"（针对同一卡点的变式新题，换数字或换语境）；\n'
            '   - 第 3 题可选 role="transfer"（生活应用或思路复盘迁移步）。\n'
            '   - hints 必须是苏格拉底式一小步提示，绝对不能直接泄露可抄写的最终答案；\n'
            '   - parent_reference 写给家长看核对用（含参考答案与讲解要点），系统会严格隔离不给孩子看；\n'
            '   - answer_type 必填：纯数值/分数/小数算术题填 "math"（expected_answer 填纯结果如 "35" 或 "3/4"），'
            '有余数除法填 "remainder"（expected_answer 填如 "5余3"），英语单词拼写填空填 "english_spell"（expected_answer 填正确单词），'
            '开放题/说理/造句填 "open"（expected_answer 填 ""）。'
        )
        desc = (
            f'孩子年级：{child.get("grade") or "小学"}；学科线索：{subject}。\n'
            f'家长语音/文字说明：{raw_text or "（家长只拍了试卷照片，请直接看图识别最明显的一道错题并出巩固题）"}'
            f'{avoid_note}'
        )
        user_parts.append({'type': 'text', 'text': desc})
        for raw_bytes, mime in list(image_items)[:4]:
            user_parts.append({'type': 'image_url', 'image_url': {'url': llm.image_data_url(raw_bytes, mime)}})
        try:
            msgs = [
                {'role': 'system', 'content': sys_prompt},
                {'role': 'user', 'content': user_parts if image_items else desc},
            ]
            res = llm.chat_json(
                msgs,
                _PRACTICE_SCHEMA,
                'family_m4_wrong_practice',
                data_path=cfg.data,
                db_path=cfg.db_path,
                timeout=45,
                max_tokens=2000,
            )
            items = math_verifier.verify_and_sanitize_items(_norm_items(res.get('items')))
            # DeepTutor-style 1-shot self-correction if deterministic verifier catches any arithmetic slip
            slips_all = [s for it in items for s in (it.get('verify_slips') or [])]
            if slips_all:
                try:
                    fix_msgs = [
                        {'role': 'system', 'content': sys_prompt},
                        {'role': 'user', 'content': (
                            f'{desc}\n\n上次生成的算式经确定性验算器发现以下计算误差，请修正所有相关算式、parent_reference 和 expected_answer 后重新输出完整 JSON：\n'
                            + '；'.join(slips_all)
                        )},
                    ]
                    res2 = llm.chat_json(
                        fix_msgs, _PRACTICE_SCHEMA, 'family_m4_wrong_practice_fix',
                        data_path=cfg.data, db_path=cfg.db_path, use_light=True, timeout=35, max_tokens=2000,
                    )
                    items2 = math_verifier.verify_and_sanitize_items(_norm_items(res2.get('items')))
                    if items2 and all(it.get('verified', True) for it in items2):
                        res, items = res2, items2
                except (llm.LLMUnavailable, llm.LLMError):
                    pass
            if items:
                title = _clean_neutral_title(res.get('wrong_title') or '')
                if title and not title.startswith('错题：'):
                    title = '错题：' + title
                return {
                    'source': 'llm',
                    'subject': str(res.get('subject') or subject or '科目待定')[:24],
                    'wrong_title': (title or f'错题：{_clean_neutral_title(raw_text)[:36] or "试卷拍照错题"}')[:100],
                    'wrong_summary': str(res.get('wrong_summary') or raw_text or '来自试卷照片')[:800],
                    'encouragement': str(res.get('encouragement') or '卡住的地方刚好是进步最快的地方，先从热身超小步开始！')[:180],
                    'items': items,
                }
        except (llm.LLMUnavailable, llm.LLMError):
            pass

    # Deterministic instant local fallback
    if subject == '英语' or scaffolds.extract_english_words(raw_text):
        subj = '英语'
        items = _local_english_practice(raw_text)
    elif subject == '语文' or any(k in raw_text for k in ('语文', '古诗', '默写', '生字', '词语', '阅读', '作文', '拼音', '错字')):
        subj = '语文'
        items = _local_chinese_practice(raw_text)
    elif subject == '数学' or re.search(r'\d+\s*[+\-×÷*/=]\s*\d+', raw_text) or any(k in raw_text for k in ('退位', '进位', '除法', '余数', '分数', '周长', '面积', '小数', '应用题', '口算', '竖式')):
        subj = '数学'
        items = _local_math_practice(raw_text, seen_prompts=seen_prompts)
    else:
        subj = subject if subject and subject != '科目待定' else '综合'
        items = _norm_items([
            {
                'role': 'warmup', 'role_label': '热身超小步',
                'prompt': f'对照刚才拍下/记下的这道题（{raw_text[:40] or "试卷错题"}），先圈出最关键的 1 个卡点，用自己的话说说卡在哪里：',
                'hints': ['不用急着重写整道题，找到“哪一步转弯了”就成功了一半！'],
                'parent_reference': '先听孩子说出自己当时的思路，再一起补那一步。',
            },
            {
                'role': 'variant', 'role_label': '独立重练一遍',
                'prompt': '盖住原答案，按刚理顺的思路把这道题（或换个数字的同型题）独立做一遍：',
                'hints': ['做完自己当小老师检查一遍关键步骤。'],
                'parent_reference': '做对后重点表扬孩子主动找卡点和复查的方法。',
            },
        ])

    items = math_verifier.verify_and_sanitize_items(items)

    clean_short = _clean_neutral_title(raw_text)
    short = clean_short[:38] + ('…' if len(clean_short) > 38 else '') if clean_short else '试卷拍照错题'
    title = short if short.startswith('错题：') else f'错题：{short}'
    return {
        'source': 'local',
        'subject': subj,
        'wrong_title': title,
        'wrong_summary': raw_text or '已附试卷照片原件，待结合巩固题一起复盘。',
        'encouragement': '卡住的地方刚好是成长最快的机会，先做 1 道超小热身步！',
        'items': items,
    }

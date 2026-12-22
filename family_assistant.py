"""M3 Interactive Assistant & Subject Micro-Scaffolds (Zero-Form, Local-First).

Pure Python standard library; zero new services or external frameworks.
Provides:
1. Local deterministic parent utterance parsing -> 1-click confirm actions
   (wrong question, learning progress + process praise, evening load lightening,
   English multisensory word memory card, Math prerequisite step-back card).
2. English multisensory word scaffold (syllables, memory cue, kid sentence,
   Web Speech pronunciation payload) integrated with FSRS review.
3. Math prerequisite step-back scaffold reusing cn-math-taxonomy dependency graph
   when installed, with curated elementary-school life-analogy fallbacks.
4. Child-safe helper endpoint (zero parent data, zero answer keys, zero DB writes).
"""
import re
import family_subject_tags


class AssistantError(ValueError):
    def __init__(self, message, status=400, code='invalid_assistant_request'):
        super().__init__(message)
        self.status = status
        self.code = code


# Curated common primary-school word scaffolds (syllables + memory cue + simple sentence)
_CURATED_WORDS = {
    'apple': ('ap · ple', '两个音节 ap-ple，记“阿婆爱吃苹果”', 'I eat a red apple every afternoon.', '苹果'),
    'library': ('li · brar · y', '三拍节奏 li-brar-y，结尾 -ry 像“书屋里”', 'We read picture books in the school library.', '图书馆'),
    'breakfast': ('break · fast', '拆成 break（打破）+ fast（禁食）= 早餐', 'I have milk and eggs for breakfast.', '早餐'),
    'different': ('dif · fer · ent', '三拍 dif-fer-ent，中间双写 ff 别漏掉', 'These two leaves look different.', '不同的'),
    'favorite': ('fa · vor · ite', '三拍 fa-vor-ite，重音在开头 fa', 'Math puzzles are my favorite game.', '最喜欢的'),
    'favourite': ('fa · vour · ite', '三拍 fa-vour-ite，英式多一个 u', 'Reading is my favourite hobby.', '最喜欢的'),
    'exercise': ('ex · er · cise', '三拍 ex-er-cise，结尾 -cise 读 /saɪz/', 'Morning exercise wakes up my brain.', '锻炼 / 练习'),
    'Wednesday': ('Wed · nes · day', '拼写藏着不发音的 d：Wed-nes-day（周三）', 'We have science class on Wednesday.', '星期三'),
    'wednesday': ('Wed · nes · day', '拼写藏着不发音的 d：Wed-nes-day（周三）', 'We have science class on Wednesday.', '星期三'),
    'because': ('be · cause', '两拍 be-cause，记口诀：be + cause（原因）', 'I like reading because stories are fun.', '因为'),
    'beautiful': ('beau · ti · ful', '开头 beau（读 /bjuː/）+ ti + ful（充满）', 'Look at the beautiful rainbow!', '美丽的'),
    'remember': ('re · mem · ber', '三拍 re-mem-ber，像“再(re)记(mem)一次”', 'I can remember this word step by step.', '记住'),
    'together': ('to · geth · er', '拆成 to + get + her = 大家聚在一起', 'Let us solve this puzzle together.', '一起'),
    'tomorrow': ('to · mor · row', '记住 1 个 m、2 个 r：to-mor-row', 'We will play jump rope tomorrow.', '明天'),
    'weather': ('weath · er', 'ea 组合发 /e/，像“热(heat)冷看天气”', 'The weather is sunny and warm today.', '天气'),
    'kitchen': ('kitch · en', 't 不发音，kitch-en 读两拍', 'Dad is cooking soup in the kitchen.', '厨房'),
    'hospital': ('hos · pi · tal', '三拍 hos-pi-tal，重音在开头 hos', 'The doctor works in a hospital.', '医院'),
    'vegetable': ('veg · e · ta · ble', '按拼写拆四段 veg-e-ta-ble，读时轻读中间 e', 'Carrots are a crunchy vegetable.', '蔬菜'),
    'umbrella': ('um · brel · la', '三拍 um-brel-la，中间双写 ll 像两根伞骨', 'Take an umbrella when it rains.', '雨伞'),
    'elephant': ('el · e · phant', 'ph 组合发 /f/ 音，三拍 el-e-phant', 'The elephant has a long nose.', '大象'),
}

# Curated elementary math prerequisite scaffolds (step back 1 level + concrete life analogy)
_MATH_SCAFFOLDS = [
    {
        'keywords': ('退位减', '借位减', '减法', '不够减'),
        'concept': '两位数/多位数退位减法',
        'prereq_name': '20以内退位减法 & “1个十 = 10个一”的拆分',
        'prereq_why': '算错往往不是粗心，而是“个位不够减向十位借1”时忘了十位已经少了1个十。',
        'life_analogy': '想象手里有 4 捆铅笔（每捆 10 支）加 2 支散的，共 42 支。要拿走 15 支时，散的 2 支不够拿 5 支，就拆开 1 捆变成 10 支散的（现在剩 3 捆 + 12 支），再拿走 1 捆 5 支，就剩 2 捆 7 支 = 27！',
        'micro_step': '先热身 1 个超小步：把 32 拆成「20 + ？」（拆开 1 捆十给个位）',
        'check_prompt': '试着让孩子用自己的话讲一遍：“借走的 1 捆去了哪里？十位还剩几捆？”',
    },
    {
        'keywords': ('进位加', '满十进一', '加法'),
        'concept': '两位数/多位数进位加法',
        'prereq_name': '凑十法 & 满 10 个一打包成 1 个十',
        'prereq_why': '如果没建立“满 10 打包进十位”的画面，竖式很容易只写个位、忘加进上来的 1。',
        'life_analogy': '一盒鸡蛋最多装 10 个。盒子里有 6 个，又拿来 7 个，先装满 1 盒（10 个）放进十位筐里，外面还剩 3 个，所以 46 + 7 就是多了 1 整盒变成 5 盒零 3 个 = 53！',
        'micro_step': '先热身 1 个超小步：8 + 5 先凑满 10，要从 5 里借几个给 8？还剩几个？',
        'check_prompt': '让孩子边指边说：“个位满 10 了，打包成 1 个十放到哪里？”',
    },
    {
        'keywords': ('余数', '有余数', '除法', '竖式除'),
        'concept': '除法与有余数的除法',
        'prereq_name': '平均分的概念 & 乘法口诀求最大商',
        'prereq_why': '余数算错或比除数大，通常是因为还没直观感受到“剩下的如果还能再分一轮，就还没分完”。',
        'life_analogy': '把 17 颗草莓分给 5 个盘子，每个盘子放 3 颗用掉 15 颗，手里还剩 2 颗（不够每个盘子再放 1 颗了）。如果手里还剩 6 颗，就能每个盘子再加 1 颗，所以“余数必须比除数小”！',
        'micro_step': '先热身 1 个超小步：13 颗糖平均分给 4 个人，每人最多分几颗？最后手里剩几颗？',
        'check_prompt': '问孩子一句：“为什么余数不可能和除数一样大？”听他用分糖果的例子讲出来。',
    },
    {
        'keywords': ('乘法', '口诀', '几倍', '竖式乘'),
        'concept': '乘法意义与多位数乘法',
        'prereq_name': '相同加数连加 & 位值拆分（拆成整十 + 个位）',
        'prereq_why': '背口诀容易卡在“不知道 14 × 3 为什么要分别算 10 × 3 和 4 × 3”。',
        'life_analogy': '买 3 盒积木，每盒有 1 排 10 块 + 4 块散的（14 块）。3 盒合起来就是 3 排整十（30 块）加上 3 个 4 块（12 块），合起来 42 块！',
        'micro_step': '先热身 1 个超小步：把 12 × 3 拆成「10 × 3」和「2 × 3」，分别等于多少？',
        'check_prompt': '让孩子画 3 排小方块（每排 10+2），指着图说出两步分别算的是哪一块。',
    },
    {
        'keywords': ('分数', '几分之几', '分子', '分母', '通分', '约分'),
        'concept': '分数的意义与简单加减',
        'prereq_name': '“平均分”与“单位 1 是谁”',
        'prereq_why': '孩子常把 1/2 + 1/3 误算成 2/5，是因为把分数当成了两个普通整数，而不是“同一块披萨切出来的份”。',
        'life_analogy': '把一张披萨平均切 4 块（分母 = 切成几块），吃了 1 块就是 1/4（分子 = 拿了几块）。如果两张披萨切的块大小不一样（1/2 和 1/4），必须先切成一样大的小块才能直接相加！',
        'micro_step': '先热身 1 个超小步：一块巧克力平均掰成 6 小格，吃了 2 格是几分之几？还剩几分之几？',
        'check_prompt': '请孩子用折纸折出 1/2 和 1/4，比一比哪个大、为什么分母越大每份反而越小。',
    },
    {
        'keywords': ('小数', '小数点'),
        'concept': '小数的认识与加减',
        'prereq_name': '元角分换算 & 相同数位对齐',
        'prereq_why': '小数加减对错位，往往是因为习惯把末位对齐，忘了小数点才是“元和角的分界线”。',
        'life_analogy': '把小数想成标价牌：3.5 元是 3 元 5 角，0.25 元是 2 角 5 分。算总价时，元要加元、角要加角，所以必须把“小数点”竖着排成一条直线！',
        'micro_step': '先热身 1 个超小步：2.4 元加上 0.5 元，是几元几角？',
        'check_prompt': '让孩子把 1.2 + 0.35 翻译成“几元几角几分”，再动手对齐小数点算。',
    },
    {
        'keywords': ('周长', '面积', '长方形', '正方形'),
        'concept': '周长与面积的区别',
        'prereq_name': '线（绕一圈的长度）vs 面（铺满需要几个小方格）',
        'prereq_why': '周长和面积混用公式，根源是把“围篱笆”和“铺草坪”想成了一件事。',
        'life_analogy': '周长是给花坛**围一圈木栅栏**（小蚂蚁沿着边走一圈的总路程）；面积是给花坛里面**铺满 1×1 的草皮块**（一共要铺多少块）。',
        'micro_step': '先热身 1 个超小步：长 4 格、宽 2 格的长方形，绕边走一圈有几格？里面一共铺了几块小方格？',
        'check_prompt': '让孩子用手在桌面画一画：哪一个是“绕一圈”，哪一个是“摸满整个面”。',
    },
    {
        'keywords': ('应用题', '线段图', '和差', '倍数', '两步', '一共', '还剩'),
        'concept': '应用题数量关系与画图分析',
        'prereq_name': '从文字里找出“已知条件 → 谁比谁多/少 → 先求什么”',
        'prereq_why': '应用题看不懂不是不会算，而是文字太长超出了工作记忆，需要把文字翻译成一条简单的线段图。',
        'life_analogy': '把题目当成拍小电影：先把第一句话画成一条长条（比如小明有 12 颗），再把“比他多 5 颗”画成更长的一条，一眼就能看出该用加还是减！',
        'micro_step': '先热身 1 个超小步：先把题目里的数字圈出来，说说最后问的是“合起来一共”还是“相差多少”？',
        'check_prompt': '不急着列算式，先让孩子只画 2 条长短线表示题目里的两个数。',
    },
]

_SUBJECT_PATTERNS = [
    ('数学', ('数学', '算成', '计算', '进位', '退位', '竖式', '应用题', '口算', '分数', '小数', '乘法', '除法', '余数', '周长', '面积', '方程', '几何')),
    ('英语', ('英语', '单词', '拼写', '听写单词', '复数', '过去式', '三单', '时态', '语法', '跟读', 'unit', 'english')),
    ('语文', ('语文', '古诗', '默写', '生字', '错别字', '形近字', '多音字', '组词', '造句', '阅读理解', '作文', '课文', '朗读', '背诵')),
    ('科学', ('科学', '实验', '观察', '电路', '植物', '动物', '天文')),
    ('阅读', ('绘本', '科普书', '课外书', '故事书', '读书')),
]

_EN_WORD_RE = re.compile(r'\b[A-Za-z][A-Za-z\'-]{2,24}\b')


def _split_syllables(word):
    """Lightweight, kid-friendly English syllable splitter."""
    w = word.strip()
    low = w.lower()
    if low in _CURATED_WORDS:
        return _CURATED_WORDS[low][0]
    if len(low) <= 4:
        return w
    vowels = set('aeiouy')
    # Split cleanly around vowel-consonant-vowel or double-consonant boundaries
    parts = []
    cur = w[0]
    for i in range(1, len(w)):
        ch = w[i]
        prev = w[i - 1]
        nxt = w[i + 1] if i + 1 < len(w) else ''
        # Double consonant split (e.g. ap-ple, um-brel-la)
        if prev.lower() == ch.lower() and ch.lower() not in vowels and len(cur) >= 2 and i < len(w) - 1:
            parts.append(cur)
            cur = ch
            continue
        # V-C-V boundary where current chunk already has a vowel and remaining has a vowel
        if (
            prev.lower() in vowels
            and ch.lower() not in vowels
            and nxt.lower() in vowels
            and len(cur) >= 2
            and any(c in vowels for c in low[i:])
            and not (low[i:i + 2] in ('th', 'ch', 'sh', 'ph', 'wh', 'ck', 'ng'))
        ):
            parts.append(cur)
            cur = ch
            continue
        cur += ch
    if cur:
        if parts and len(cur) == 1 and cur.lower() not in ('y',):
            parts[-1] += cur
        else:
            parts.append(cur)
    return ' · '.join(parts)


def english_word_card(word, context=''):
    """Build a multisensory English word memory card (syllables + cue + sentence + TTS data)."""
    clean = re.sub(r'[^A-Za-z\'-]', '', str(word or '').strip())
    if not clean or len(clean) < 2:
        raise AssistantError('请告诉我一个想记的英语单词（例如 library 或 because）')
    low = clean.lower()
    if low in _CURATED_WORDS:
        syllables, tip, sentence, meaning = _CURATED_WORDS[low]
    else:
        syllables = _split_syllables(clean)
        beat_n = syllables.count('·') + 1
        tip = f'按 {beat_n} 拍节奏拼读「{syllables}」，边拍手边读 2 遍，再闭眼在桌上写一遍。'
        sentence = f'I can read and spell "{clean}" clearly.'
        meaning = ''
    return {
        'kind': 'english_word',
        'word': clean,
        'meaning': meaning,
        'syllables': syllables,
        'memory_tip': tip,
        'sentence': sentence,
        'context': str(context or '').strip()[:120],
        'tts_lang': 'en-US',
        'schedule_hint': '建议按 FSRS 遗忘曲线：明天(+1天) → 3天后 → 7天后各抽查 30 秒，比今天抄 20 遍记得牢得多。',
    }


def math_concept_card(query, grade=''):
    """Build a prerequisite step-back concept scaffold, using cn-math-taxonomy if installed."""
    text = str(query or '').strip()
    if not text:
        raise AssistantError('请说说卡在哪个数学概念（例如“退位减法”“有余数除法”“分数”）')

    # 1. Check real cn-math-taxonomy pack for verified prerequisite topic names (strictly read-only!)
    pack_topic = None
    pack_prereqs = []
    try:
        import family_taxonomy
        status = family_taxonomy.pack_status()
        if status.get('installed'):
            pack = family_taxonomy.load_pack()
            matches = family_taxonomy.search(text, grade or '', limit=3)
            if matches:
                top = matches[0]
                pack_topic = top.get('name') or ''
                tid = top.get('id') or ''
                for pid in (pack.get('prereqs') or {}).get(tid, [])[:3]:
                    pt = (pack.get('by_id') or {}).get(pid)
                    if pt and pt.get('name'):
                        pack_prereqs.append(pt['name'])
    except Exception:
        pass

    # 2. Match curated elementary life-analogy scaffold
    matched = None
    for sc in _MATH_SCAFFOLDS:
        if any(kw in text for kw in sc['keywords']):
            matched = sc
            break

    if matched:
        prereq_name = matched['prereq_name']
        if pack_prereqs:
            prereq_name = f'{prereq_name}（知识图前置：{" / ".join(pack_prereqs[:2])}）'
        return {
            'kind': 'math_concept',
            'concept': pack_topic or matched['concept'],
            'prereq_name': prereq_name,
            'prereq_why': matched['prereq_why'],
            'life_analogy': matched['life_analogy'],
            'micro_step': matched['micro_step'],
            'check_prompt': matched['check_prompt'],
            'from_taxonomy': bool(pack_prereqs),
        }

    # Generic constructive prerequisite step-back when topic is outside the 8 curated ones
    prereq_label = ' / '.join(pack_prereqs) if pack_prereqs else '先把数字缩小成 10 以内的小例子，或画成实物图'
    return {
        'kind': 'math_concept',
        'concept': pack_topic or text[:32],
        'prereq_name': prereq_label,
        'prereq_why': '孩子听不懂往往不是不认真，而是中间跳了一步前置概念，先把这一小步补稳再回原题。',
        'life_analogy': f'讲「{pack_topic or text[:24]}」时，先别急着套公式：找手边的小物件（积木/水果/折纸）演一遍最简单的小数例子，让孩子亲眼看到变化。',
        'micro_step': '先热身 1 个超小步：把原题里的数字换成 10 以内的小数，一起试做 1 道。',
        'check_prompt': '做完小例子后请孩子当“小老师”讲一遍为什么，再回到原题。',
        'from_taxonomy': bool(pack_prereqs),
    }


def _detect_subject(text):
    low = text.lower()
    for subj, kws in _SUBJECT_PATTERNS:
        if any(kw in low for kw in kws):
            return subj
    if _EN_WORD_RE.search(text):
        return '英语'
    if re.search(r'\d+\s*[+\-×÷*/=]\s*\d+', text):
        return '数学'
    return '科目待定'


def _clean_short_title(text, prefix=''):
    s = re.sub(r'\s+', ' ', text).strip(' 。，！？,.!?')
    if len(s) > 42:
        s = s[:42] + '…'
    return f'{prefix}{s}' if prefix and not s.startswith(prefix) else s


def parent_reply(child, text, today, records, due_reviews=None, overdue_count=0, mot_snap=None):
    """Parse one short parent utterance into a friendly reply + optional 1-click confirm action.

    Strictly read-only: NEVER writes to DB until parent clicks confirm.
    """
    raw = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not raw:
        raise AssistantError('跟我说一句就行，比如“数学 42-15 算成 37 了”或“今晚有点累帮我减点量”')
    if len(raw) > 500:
        raise AssistantError('单句请控制在 500 字以内')

    due_reviews = list(due_reviews or [])
    low = raw.lower()
    en_words = [w for w in _EN_WORD_RE.findall(raw) if w.lower() not in ('unit', 'page', 'book', 'test')]

    # 1. Evening load lightening / tired / stuck support
    if any(k in raw for k in (
        '太累', '累了', '有点累', '很累', '好累', '困了', '太晚',
        '减量', '减点量', '减负', '减压', '少写点', '少做点', '压力大',
        '写不完', '顺延', '推迟', '延到明天', '不想写', '发脾气', '崩溃', '抗拒', '烦躁', '歇一歇',
    )):
        pending_ids = [r['id'] for r in due_reviews if r.get('id')]
        keep_tip = '今晚先保睡眠和亲子关系：只挑 1 件学校最要紧的小事（先试 5 分钟），其余到期复习顺延到明天。'
        confirm = None
        if pending_ids:
            confirm = {
                'action': 'defer_due_reviews',
                'label': f'一键把今日 {len(pending_ids)} 项家庭复习顺延到明天',
                'payload': {'child_id': child['id'], 'event_ids': pending_ids},
            }
        return {
            'ok': True,
            'intent': 'lighten_load',
            'reply': f'明白，累了或情绪上来时硬扛最伤内驱力。{keep_tip}',
            'card': {
                'kind': 'lighten_plan',
                'overdue_count': int(overdue_count or 0),
                'due_review_count': len(due_reviews),
                'say_to_child': '“我看你今天挺辛苦的，今晚我们不贪多，你挑最顺手的一件先试 5 分钟，复习明天再看。”',
            },
            'confirm_action': confirm,
        }

    # 2. English multisensory word memory helper
    en_intent = any(k in raw for k in ('记不住', '背不住', '背不下', '单词', '怎么记', '拼不', '拼错'))
    if en_words and (en_intent or len(raw.split()) <= 3):
        cards = [english_word_card(w, context=raw) for w in en_words[:3]]
        primary = cards[0]
        title = f'错题：英语单词 {", ".join(c["word"] for c in cards)}'
        note = '\n'.join([
            f'题面：拼读与记忆单词 {", ".join(c["word"] for c in cards)}',
            f'音节拆解：{"；".join(c["word"] + " -> " + c["syllables"] for c in cards)}',
            f'原话：{raw}',
        ])
        return {
            'ok': True,
            'intent': 'english_memory',
            'reply': f'帮你把「{", ".join(c["word"] for c in cards)}」拆成了音节和例句！点下面喇叭带孩子听读 2 遍，也可以一键存进错题本按明天(+1天)间隔抽查：',
            'card': {'kind': 'english_words', 'words': cards, 'schedule_hint': primary['schedule_hint']},
            'confirm_action': {
                'action': 'save_wrong',
                'label': '存进错题本（加入明天 +1天 复习）',
                'payload': {
                    'child_id': child['id'],
                    'subject': '英语',
                    'title': title,
                    'note': note,
                    'day': today,
                },
            },
        }

    # 3. Math prerequisite step-back concept helper
    math_help = any(k in raw for k in ('听不懂', '不明白', '不会讲', '怎么讲', '概念', '原理', '卡壳', '理解不了'))
    has_math_kw = any(any(kw in raw for kw in sc['keywords']) for sc in _MATH_SCAFFOLDS)
    if math_help and (has_math_kw or '数学' in raw):
        card = math_concept_card(raw, grade=child.get('grade', ''))
        return {
            'ok': True,
            'intent': 'math_concept',
            'reply': f'「{card["concept"]}」卡住时别急着多刷题，先退回一步把前置概念用生活例子讲通：',
            'card': card,
            'confirm_action': {
                'action': 'save_progress',
                'label': '记一条概念观察到学习进展',
                'payload': {
                    'child_id': child['id'],
                    'subject': '数学',
                    'title': f'概念小步：{card["concept"]}',
                    'note': f'卡点：{raw}\n前置铺垫：{card["prereq_name"]}',
                    'day': today,
                    'category': '学习进展',
                },
            },
        }

    # 4. Positive progress / praise / autonomy record
    prog_kws = ('全对', '背完', '背会', '做对了', '独立完成', '进步', '主动', '表扬', '夸', '很专注', '搭了', '画了', '读了', '自己发现', '订正好')
    wrong_kws = ('错题', '错了', '算成', '写成', '错字', '漏写', '漏加', '写反', '不会做', '答错', '忘进位', '忘退位', '没写对')
    is_wrong = any(k in raw for k in wrong_kws)
    is_progress = any(k in raw for k in prog_kws) and not is_wrong
    subj = _detect_subject(raw)

    if is_progress:
        is_interest = any(k in raw for k in ('绘本', '科普', '画了', '搭了', '手工', '实验', '运动', '探索', '兴趣'))
        cat = '兴趣' if is_interest else '学习进展'
        title = _clean_short_title(raw)
        praise_script = (
            f'“我注意到你刚才在【{subj}】上「{title}」，你愿意自己动脑坚持下来，这份踏实劲儿特别棒！”'
            if subj != '科目待定'
            else f'“我看到你刚才「{title}」，把每一步稳稳做好比考多少分都更可贵！”'
        )
        return {
            'ok': True,
            'intent': 'record_progress',
            'reply': f'太好了！已帮你整理成【{subj}】的{"自主探索" if is_interest else "学习进展"}记录，同时送你一句可以直接对孩子说的过程型肯定：',
            'card': {
                'kind': 'draft_progress',
                'subject': subj,
                'category': cat,
                'title': title,
                'praise_script': praise_script,
            },
            'confirm_action': {
                'action': 'save_progress',
                'label': '确认记入学习进展（同步点亮孩子成长墙）',
                'payload': {
                    'child_id': child['id'],
                    'subject': subj,
                    'title': title,
                    'note': raw,
                    'day': today,
                    'category': cat,
                },
            },
        }

    # 5. Quick wrong-question capture (default when mistake cues or equation/subject present)
    if is_wrong or re.search(r'\d+\s*[+\-×÷*/=]\s*\d+', raw) or subj != '科目待定':
        title = _clean_short_title(raw, prefix='错题：')
        tags = family_subject_tags.extract_tags(subj, title, raw, [])
        tag_names = [t['name'] for t in tags[:2]]
        return {
            'ok': True,
            'intent': 'record_wrong',
            'reply': f'听懂了！已帮你整理成【{subj}】错题草稿，按遗忘曲线建议明天(+1天)轻复测，点一下确认就能保存：',
            'card': {
                'kind': 'draft_wrong',
                'subject': subj,
                'title': title,
                'tags': tag_names,
                'fsrs_hint': '保存后自动纳入优先巩固队列（建议 +1天 轻复测，不加重今晚负担）',
            },
            'confirm_action': {
                'action': 'save_wrong',
                'label': '确认记入错题本',
                'payload': {
                    'child_id': child['id'],
                    'subject': subj,
                    'title': title,
                    'note': f'题面与情况：{raw}',
                    'day': today,
                },
            },
        }

    # Gentle fallback when utterance is very short / ambiguous
    return {
        'ok': True,
        'intent': 'clarify',
        'reply': '我记下来了，你可以直接点下面最接近的一类，或补一句具体内容（例如“数学 42-15 算成 37 了”或“单词 library 记不住”）：',
        'card': {
            'kind': 'quick_hints',
            'examples': [
                '数学 42-15 算成 37 了',
                '英语单词 library 记不住',
                '数学退位减法听不懂怎么讲',
                '今天自己独立背完了古诗',
                '今晚孩子有点累，帮我减点量',
            ],
        },
        'confirm_action': None,
    }


def child_helper_reply(text, grade=''):
    """Child-safe interactive micro-helper: English multisensory word card or Math life-analogy step-back.

    Strictly read-only, zero parent data, zero teacher answer keys.
    """
    raw = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not raw:
        raise AssistantError('写一个记不住的英语单词，或者一个有点糊涂的数学概念，我来陪你想！')
    if len(raw) > 120:
        raise AssistantError('每次发一个词或一句简短问题就好啦')

    en_words = _EN_WORD_RE.findall(raw)
    if en_words:
        card = english_word_card(en_words[0])
        return {
            'ok': True,
            'intent': 'english_word',
            'reply': f'把「{card["word"]}」切成小块来记会轻松很多，点一下喇叭跟着读两遍吧！',
            'card': card,
        }

    card = math_concept_card(raw, grade=grade)
    return {
        'ok': True,
        'intent': 'math_concept',
        'reply': f'没关系，遇到「{card["concept"]}」卡壳很正常！我们先退回一小步，用生活里的小例子热热身：',
        'card': card,
    }

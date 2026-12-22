"""Subject study scaffolds: English multisensory word cards & Math prerequisite step-back cards."""
import re


_EN_WORD_RE = re.compile(r'\b[A-Za-z]{3,24}\b')

_ENGLISH_CARDS = {
    'library': {
        'syllables': 'li · brar · y', 'meaning': '图书馆',
        'memory_tip': '三拍节奏 li-brar-y，结尾 -ry 像“书屋里”',
        'sentence': 'We read picture books in the school library.',
    },
    'because': {
        'syllables': 'be · cause', 'meaning': '因为',
        'memory_tip': '拆成 be + cause（原因），注意中间是 au 不是 o',
        'sentence': 'I like science because we can do fun experiments.',
    },
    'different': {
        'syllables': 'dif · fer · ent', 'meaning': '不同的',
        'memory_tip': '双 f 记作“两个不一样的 f”，读三拍 dif-fer-ent',
        'sentence': 'Every child learns in a different way.',
    },
    'favorite': {
        'syllables': 'fa · vor · ite', 'meaning': '最喜欢的',
        'memory_tip': '三拍 fa-vor-ite，记中间的 vor（像“我最爱”）',
        'sentence': 'Drawing is my favorite weekend activity.',
    },
    'tomorrow': {
        'syllables': 'to · mor · row', 'meaning': '明天',
        'memory_tip': '口诀：一个 m 两个 r（to-mor-row），明天要跑快一点',
        'sentence': 'We will try this math puzzle again tomorrow.',
    },
    'beautiful': {
        'syllables': 'beau · ti · ful', 'meaning': '美丽的',
        'memory_tip': '开头 b-e-a-u 读“比优”，后面接 ti-ful',
        'sentence': 'Look at the beautiful rainbow after the rain.',
    },
    'vegetable': {
        'syllables': 'veg · e · ta · ble', 'meaning': '蔬菜',
        'memory_tip': '把后面看成 table（餐桌）：把 veg 端上 table 就是蔬菜',
        'sentence': 'Carrots are a crunchy orange vegetable.',
    },
    'Wednesday': {
        'syllables': 'Wed · nes · day', 'meaning': '星期三',
        'memory_tip': '拼写藏着不发音的 d：拆成 Wed + nes + day 默写最稳',
        'sentence': 'We have music class every Wednesday morning.',
    },
    'together': {
        'syllables': 'to · geth · er', 'meaning': '一起',
        'memory_tip': '拆成 to + get + her：去把伙伴聚在一起',
        'sentence': 'Let us solve the first small step together.',
    },
    'remember': {
        'syllables': 're · mem · ber', 'meaning': '记住',
        'memory_tip': '三拍 re-mem-ber，像“一次次（re）放进记忆（mem）里”',
        'sentence': 'Clapping syllables helps me remember long words.',
    },
}

_MATH_SCAFFOLDS = (
    {
        'id': 'borrow_sub',
        'keywords': ('退位减', '借位减', '两位数减', '竖式减', '退1当10'),
        'concept': '退位减法（个位不够减）',
        'prereq_name': '20以内退位减法 & “1个十 = 10个一”的拆分',
        'prereq_why': '直接背竖式口诀容易忘掉“十位已经少了 1”，必须先看见拆捆过程。',
        'life_analogy': '想象手里有 4 捆铅笔（每捆 10 支）和 2 支散铅笔（42）。要拿走 15 支时，散的 2 支不够拿 5 支，就拆开 1 捆变成 10 支，现在有 3 捆和 12 支散的，再拿走 1 捆 5 支，剩下 2 捆 7 支（27）。',
        'micro_step': '把 32 拆成「20 + ？」（拆开 1 捆十变成 10 个一）',
        'check_prompt': '请孩子当小老师：用自己的话讲一遍“为什么要从十位退 1 当 10”。',
    },
    {
        'id': 'carry_add',
        'keywords': ('进位加', '满十进一', '竖式加', '忘进位'),
        'concept': '进位加法（满十进一）',
        'prereq_name': '凑十法 & 满 10 捆成 1 个十',
        'prereq_why': '容易只算个位忘了把多出来的 1 捆放进十位。',
        'life_analogy': '买贴纸：左手 28 张，右手 15 张。散的 8 张和 5 张凑在一起有 13 张，满 10 张就装进 1 个新袋子（十位 +1），袋外剩 3 张。',
        'micro_step': '先算 8 + 5 = ？这 13 里面藏着几个十、几个一？',
        'check_prompt': '请孩子边指着十位边说：十位原本相加后，为什么还要多加 1？',
    },
    {
        'id': 'div_remainder',
        'keywords': ('余数', '有余数', '除法'),
        'concept': '有余数的除法',
        'prereq_name': '乘法口诀试商 & 平均分',
        'prereq_why': '孩子常忘掉“剩下的必须比每份/份数小”，否则还能再分一轮。',
        'life_analogy': '把 14 颗草莓每盘放 4 颗：装满 3 盘用掉 12 颗，盘外剩 2 颗不够再装 1 盘——这 2 颗就是余数。如果剩 5 颗，还能再装 1 盘！',
        'micro_step': '把 10 块饼干每袋装 3 块，能装满几袋？还多几块？',
        'check_prompt': '问孩子：除数是 4 时，余数最大只能是几？为什么不能是 4？',
    },
    {
        'id': 'fraction',
        'keywords': ('分数', '几分之几', '通分', '约分', '同分母', '异分母'),
        'concept': '分数的意义与加减',
        'prereq_name': '平均分 & 相同“切块大小”才能直接相加',
        'prereq_why': '容易把分子分母直接相加，因为没把分母看成“每份切多大”。',
        'life_analogy': '一张披萨平均切 4 块，吃 1 块是 1/4；另一张平均切 2 块，吃 1 块是 1/2。块大小不一样没法直接数块数，先把 1/2 再切一刀变成 2/4，就能合起来数出 3 块（3/4）。',
        'micro_step': '折一张长方形纸，先对折成 2 份，再对折成 4 份，看看 1/2 和几分之几一样大？',
        'check_prompt': '让孩子解释：为什么 1/4 + 1/4 = 2/4 而不是 2/8？',
    },
    {
        'id': 'perimeter_area',
        'keywords': ('周长', '面积', '长方形', '正方形'),
        'concept': '周长与面积的区分',
        'prereq_name': '线的长度（一圈）vs 面的大小（铺满格子）',
        'prereq_why': '周长和面积都用长和宽计算，死记公式特别容易串。',
        'life_analogy': '给菜地围一圈木栅栏用多长木条是「周长」；往菜地里铺满正方形草坪砖需要几块是「面积」。',
        'micro_step': '用手指沿数学书封面摸一圈（周长），再用手掌平贴抚平整个封面（面积）。',
        'check_prompt': '让孩子判断：给相框镶金边算周长还是面积？给相框配玻璃呢？',
    },
    {
        'id': 'decimal',
        'keywords': ('小数', '小数点', '单位换算'),
        'concept': '小数的意义与小数点对齐',
        'prereq_name': '元角分换算 & 相同数位对齐',
        'prereq_why': '容易把末位对齐而不是小数点对齐，忘了小数点决定元/角/分位置。',
        'life_analogy': '3.5 元就是 3 元 5 角，0.25 元是 2 角 5 分。算账时元对元、角对角、分对分——把小数点竖着对齐就永远不会算错钱。',
        'micro_step': '把 2.5 元和 1.3 元都说成“几元几角”，口算合起来是多少？',
        'check_prompt': '问孩子：2.5 和 2.50 买东西时价钱一样吗？',
    },
    {
        'id': 'word_problem',
        'keywords': ('应用题', '线段图', '相差', '倍数', '一共', '还剩'),
        'concept': '应用题数量关系拆解',
        'prereq_name': '圈出已知条件与问题 + 画简易线段图',
        'prereq_why': '字一多大脑工作记忆超载，直接蒙加减乘除。',
        'life_analogy': '把应用题当成画连环画：只画两条长短不同的小横线代表谁多谁少，标上数字，一眼就能看出求整条（加）还是求多出来的一段（减）。',
        'micro_step': '先不列算式，只用 1 句话复述题目讲了一件什么事，并画出两条短线段。',
        'check_prompt': '让孩子指着线段图说出：哪一段是题目最后要问的？',
    },
)


def split_syllables(word):
    w = re.sub(r'[^A-Za-z]', '', str(word or ''))
    if not w:
        return ''
    for key, info in _ENGLISH_CARDS.items():
        if key.lower() == w.lower():
            return info['syllables']
    if len(w) <= 4:
        return w
    parts = re.findall(r'[^aeiouy]*[aeiouy]+(?:[^aeiouy](?=[^aeiouy]))?|[^aeiouy]+$', w, re.IGNORECASE)
    parts = [p for p in parts if p]
    return ' · '.join(parts) if len(parts) > 1 else w


def english_word_card(word, context=''):
    raw = re.sub(r'[^A-Za-z]', '', str(word or '')).strip()
    if not raw:
        return None
    curated = next((v for k, v in _ENGLISH_CARDS.items() if k.lower() == raw.lower()), None)
    if curated:
        return {
            'word': raw,
            'syllables': curated['syllables'],
            'meaning': curated['meaning'],
            'memory_tip': curated['memory_tip'],
            'sentence': curated['sentence'],
            'tts_lang': 'en-US',
            'schedule_hint': '建议间隔听读拼写：明天(+1天) → 3天后 → 7天后 → 14天后',
        }
    syl = split_syllables(raw)
    return {
        'word': raw,
        'syllables': syl,
        'meaning': '',
        'memory_tip': f'按节奏拆成「{syl}」边拍手边读 2 遍，遮住后试着按音节拼出来。',
        'sentence': f'I can spell the word "{raw}" step by step.',
        'tts_lang': 'en-US',
        'schedule_hint': '建议间隔听读拼写：明天(+1天) → 3天后 → 7天后 → 14天后',
    }


def math_concept_card(text):
    raw = str(text or '').strip()
    for sc in _MATH_SCAFFOLDS:
        if any(kw in raw for kw in sc['keywords']):
            return {
                'kind': 'math_concept',
                'concept': sc['concept'],
                'prereq_name': sc['prereq_name'],
                'prereq_why': sc['prereq_why'],
                'life_analogy': sc['life_analogy'],
                'micro_step': sc['micro_step'],
                'check_prompt': sc['check_prompt'],
            }
    return {
        'kind': 'math_concept',
        'concept': raw[:28] or '数学概念',
        'prereq_name': '先把数字缩小成 10 以内的小例子，或画成实物图',
        'prereq_why': '孩子听不懂往往是中间跳了一步前置概念，先把这一小步补稳再回原题。',
        'life_analogy': f'讲「{raw[:20] or "这个概念"}」时先别套公式：拿手边积木或纸片演一遍小数字例子，让孩子亲眼看见变化。',
        'micro_step': '把原题里的数字缩小到 10 以内，先一起试做 1 道超简单热身题。',
        'check_prompt': '做完小例子后请孩子当“小老师”讲一遍为什么，再回到原题。',
    }


def extract_english_words(text):
    ignore = {'unit', 'page', 'book', 'test', 'pdf', 'jpg', 'png'}
    seen = []
    for w in _EN_WORD_RE.findall(str(text or '')):
        if w.lower() not in ignore and w.lower() not in [x.lower() for x in seen]:
            seen.append(w)
    return seen

"""Subject study scaffolds: English multisensory word cards & Math prerequisite step-back cards."""
import re


_EN_WORD_RE = re.compile(r'\b[A-Za-z]{3,24}\b')
_URL_RE = re.compile(r'(?:https?://|www\.)[^\s<>"\'，。；！？、）】》]+', re.IGNORECASE)
_EN_IGNORE_WORDS = frozenset((
    'unit', 'page', 'book', 'test', 'pdf', 'jpg', 'jpeg', 'png', 'webp', 'heic', 'gif', 'mp3', 'mp4',
    'http', 'https', 'www', 'com', 'org', 'net', 'edu', 'gov', 'html', 'htm', 'php', 'jsp', 'aspx',
    'weixin', 'url', 'link', 'app', 'share', 'index', 'php', 'api', 'child', 'invite', 'family',
))

_ENGLISH_CARDS = {
    'library': {
        'syllables': 'li · brar · y', 'ipa': '/ˈlaɪbrəri/', 'meaning': '图书馆',
        'memory_tip': '三拍节奏 li-brar-y，注意中间是 brar（有 r），结尾 -ry',
        'sentence': 'We read picture books in the school library.',
    },
    'because': {
        'syllables': 'be · cause', 'ipa': '/bɪˈkɔːz/', 'meaning': '因为',
        'memory_tip': '拆成 be + cause（原因），组合 au 发 /ɔː/ 音',
        'sentence': 'I like science because we can do fun experiments.',
    },
    'different': {
        'syllables': 'dif · fer · ent', 'ipa': '/ˈdɪfrənt/', 'meaning': '不同的',
        'memory_tip': '双 f 记作“两个不一样的 f”，读三拍 dif-fer-ent',
        'sentence': 'Every child learns in a different way.',
    },
    'favorite': {
        'syllables': 'fa · vor · ite', 'ipa': '/ˈfeɪvərɪt/', 'meaning': '最喜欢的',
        'memory_tip': '三拍 fa-vor-ite，结尾 -ite 对应不发音的 e',
        'sentence': 'Drawing is my favorite weekend activity.',
    },
    'tomorrow': {
        'syllables': 'to · mor · row', 'ipa': '/təˈmɔːroʊ/', 'meaning': '明天',
        'memory_tip': '一个 m 两个 r（to-mor-row），组合 ow 发 /oʊ/',
        'sentence': 'We will try this math puzzle again tomorrow.',
    },
    'beautiful': {
        'syllables': 'beau · ti · ful', 'ipa': '/ˈbjuːtɪfl/', 'meaning': '美丽的',
        'memory_tip': '开头 beau 发 /bjuː/，后面接 ti-ful（单 l）',
        'sentence': 'Look at the beautiful rainbow after the rain.',
    },
    'vegetable': {
        'syllables': 'veg · e · ta · ble', 'ipa': '/ˈvedʒtəbl/', 'meaning': '蔬菜',
        'memory_tip': '把后面看成 table（餐桌）：把 veg 端上 table 就是蔬菜',
        'sentence': 'Carrots are a crunchy orange vegetable.',
    },
    'Wednesday': {
        'syllables': 'Wed · nes · day', 'ipa': '/ˈwenzdeɪ/', 'meaning': '星期三',
        'memory_tip': '拼写藏着不发音的 d：拆成 Wed + nes + day 默写最稳',
        'sentence': 'We have music class every Wednesday morning.',
    },
    'together': {
        'syllables': 'to · geth · er', 'ipa': '/təˈɡeðər/', 'meaning': '一起',
        'memory_tip': '拆成 to + get + her，组合 th 发 /ð/，er 发 /ər/',
        'sentence': 'Let us solve the first small step together.',
    },
    'remember': {
        'syllables': 're · mem · ber', 'ipa': '/rɪˈmembər/', 'meaning': '记住',
        'memory_tip': '前缀 re-（再次）+ mem（记忆）+ ber',
        'sentence': 'Breaking words into syllables helps me remember them.',
    },
    'February': {
        'syllables': 'Feb · ru · ar · y', 'ipa': '/ˈfebrueri/', 'meaning': '二月',
        'memory_tip': '注意中间藏着两个 r：Feb + ru + ar + y，别漏掉第一个 r',
        'sentence': 'Spring Festival often comes in January or February.',
    },
    'breakfast': {
        'syllables': 'break · fast', 'ipa': '/ˈbrekfəst/', 'meaning': '早餐',
        'memory_tip': '复合词 break（打破）+ fast（禁食），ea 在这里发短音 /e/',
        'sentence': 'I had warm milk and eggs for breakfast.',
    },
    'weather': {
        'syllables': 'weath · er', 'ipa': '/ˈweðər/', 'meaning': '天气',
        'memory_tip': 'ea 发短音 /e/，th 发 /ð/，注意和 whether 区分',
        'sentence': 'What is the weather like this afternoon?',
    },
    'hospital': {
        'syllables': 'hos · pi · tal', 'ipa': '/ˈhɒspɪtl/', 'meaning': '医院',
        'memory_tip': '三拍 hos-pi-tal，结尾是 -al 而不是 -le',
        'sentence': 'The new hospital is next to the park.',
    },
    'interesting': {
        'syllables': 'in · ter · est · ing', 'ipa': '/ˈɪntrəstɪŋ/', 'meaning': '有趣的',
        'memory_tip': '词根 interest（兴趣）+ ing，默写时别漏中间的 e',
        'sentence': 'That science story is really interesting.',
    },
    'important': {
        'syllables': 'im · por · tant', 'ipa': '/ɪmˈpɔːrtnt/', 'meaning': '重要的',
        'memory_tip': '三拍 im-por-tant，组合 or 发 /ɔːr/，结尾 -ant',
        'sentence': 'Getting enough sleep is important for learning.',
    },
    'restaurant': {
        'syllables': 'res · tau · rant', 'ipa': '/ˈrestrɒnt/', 'meaning': '餐厅',
        'memory_tip': '三拍 res + tau（au 组合）+ rant，中间的 au 最容易漏',
        'sentence': 'Our family had noodles at a quiet restaurant.',
    },
    'dictionary': {
        'syllables': 'dic · tion · ar · y', 'ipa': '/ˈdɪkʃəneri/', 'meaning': '词典',
        'memory_tip': 'dic + tion（发 /ʃən/）+ ary，先记高频后缀 -tion',
        'sentence': 'You can look up the new word in a dictionary.',
    },
    'environment': {
        'syllables': 'en · vi · ron · ment', 'ipa': '/ɪnˈvaɪrənmənt/', 'meaning': '环境',
        'memory_tip': 'en + vi + ron（藏着不显眼的 n）+ ment',
        'sentence': 'Planting trees helps protect our environment.',
    },
    'knowledge': {
        'syllables': 'knowl · edge', 'ipa': '/ˈnɒlɪdʒ/', 'meaning': '知识',
        'memory_tip': 'know（开头 k 不发音）+ ledge，dge 组合发 /dʒ/',
        'sentence': 'Asking good questions builds real knowledge.',
    },
    'science': {
        'syllables': 'sci · ence', 'ipa': '/ˈsaɪəns/', 'meaning': '科学',
        'memory_tip': '开头 sc 一起发 /s/，中间 i-e，结尾 -nce',
        'sentence': 'We made a simple circuit in science class.',
    },
    'question': {
        'syllables': 'ques · tion', 'ipa': '/ˈkwestʃən/', 'meaning': '问题',
        'memory_tip': 'qu 固定搭档发 /kw/ + es + tion',
        'sentence': 'Feel free to ask any question when you get stuck.',
    },
    'friend': {
        'syllables': 'friend', 'ipa': '/frend/', 'meaning': '朋友',
        'memory_tip': '口诀 fri + end（朋友陪到最后 end），别把 ie 写反成 ei',
        'sentence': 'My best friend likes playing basketball.',
    },
    'believe': {
        'syllables': 'be · lieve', 'ipa': '/bɪˈliːv/', 'meaning': '相信',
        'memory_tip': '规则 i before e：be + lie + ve（组合 ie 发 /iː/）',
        'sentence': 'I believe practice makes tricky steps easier.',
    },
    'exercise': {
        'syllables': 'ex · er · cise', 'ipa': '/ˈeksərsaɪz/', 'meaning': '练习；锻炼',
        'memory_tip': 'ex + er + cise（ci 发 /saɪ/，结尾 silent-e）',
        'sentence': 'Morning exercise wakes up my brain.',
    },
    'calendar': {
        'syllables': 'cal · en · dar', 'ipa': '/ˈkælɪndər/', 'meaning': '日历',
        'memory_tip': '三拍 cal-en-dar，注意结尾是 -dar（a）不是 -der',
        'sentence': 'We marked the school trip on the calendar.',
    },
    'chocolate': {
        'syllables': 'choc · o · late', 'ipa': '/ˈtʃɒklət/', 'meaning': '巧克力',
        'memory_tip': 'ch 发 /tʃ/，中间别漏 o，结尾 -late',
        'sentence': 'We shared a small piece of dark chocolate.',
    },
    'country': {
        'syllables': 'coun · try', 'ipa': '/ˈkʌntri/', 'meaning': '国家；乡村',
        'memory_tip': 'ou 在这里发短音 /ʌ/，复数是去 y 变 ies（countries）',
        'sentence': 'Pandas are a famous treasure of our country.',
    },
    'through': {
        'syllables': 'through', 'ipa': '/θruː/', 'meaning': '穿过；通过',
        'memory_tip': 'th + r + ough（gh 不发音），注意区分 though（虽然）少一个 r',
        'sentence': 'Sunlight came through the classroom window.',
    },
    'enough': {
        'syllables': 'e · nough', 'ipa': '/ɪˈnʌf/', 'meaning': '足够的',
        'memory_tip': 'e + n + ough（这里 gh 发 /f/ 音）',
        'sentence': 'We have enough time to check every step.',
    },
    'language': {
        'syllables': 'lan · guage', 'ipa': '/ˈlæŋɡwɪdʒ/', 'meaning': '语言',
        'memory_tip': 'lan + gu + age，注意中间的 u 发 /w/ 音别漏写',
        'sentence': 'Reading stories is a fun way to learn a language.',
    },
    'mountain': {
        'syllables': 'moun · tain', 'ipa': '/ˈmaʊntən/', 'meaning': '山；山脉',
        'memory_tip': 'moun（ou 发 /aʊ/）+ tain（ai 组合）',
        'sentence': 'We climbed a green mountain last Sunday.',
    },
    'surprise': {
        'syllables': 'sur · prise', 'ipa': '/sərˈpraɪz/', 'meaning': '惊喜；使惊讶',
        'memory_tip': '前缀 sur-（别漏第一个 r）+ prise',
        'sentence': 'The clean solution was a nice surprise.',
    },
    'usually': {
        'syllables': 'u · su · al · ly', 'ipa': '/ˈjuːʒuəli/', 'meaning': '通常',
        'memory_tip': 'usual（平常的）+ ly，所以结尾有两个 l',
        'sentence': 'I usually finish my warm-up question in five minutes.',
    },
    'before': {
        'syllables': 'be · fore', 'ipa': '/bɪˈfɔːr/', 'meaning': '在……之前',
        'memory_tip': 'be + fore（ore 组合发 /ɔːr/，结尾 e 不发音）',
        'sentence': 'Check the units before writing the final answer.',
    },
}

_PHONICS_PATTERNS = (
    ('tion', '/ʃən/'), ('sion', '/ʒən/'), ('igh', '/aɪ/'), ('ough', '特殊组合'),
    ('ea', '/iː/或/e/'), ('ee', '/iː/'), ('ai', '/eɪ/'), ('ay', '/eɪ/'),
    ('oa', '/oʊ/'), ('ou', '/aʊ/'), ('ow', '/aʊ/或/oʊ/'), ('oo', '/uː/或/ʊ/'),
    ('ar', '/ɑːr/'), ('or', '/ɔːr/'), ('ir', '/ɜːr/'), ('er', '/ər/'), ('ur', '/ɜːr/'),
    ('sh', '/ʃ/'), ('ch', '/tʃ/'), ('th', '/θ/或/ð/'), ('ph', '/f/'), ('ck', '/k/'), ('ng', '/ŋ/'),
)


def extract_phonics_chunks(word):
    """Identify high-frequency K12 Phonics letter combinations inside an English word."""
    low = re.sub(r'[^a-z]', '', str(word or '').lower())
    found = []
    seen = set()
    for pat, sound in _PHONICS_PATTERNS:
        if pat in low and pat not in seen:
            seen.add(pat)
            found.append({'chunk': pat, 'sound': sound})
            if len(found) >= 3:
                break
    return found


def detect_english_kind(text):
    """Distinguish English grammar/morphology mistakes from vocabulary spelling mistakes."""
    s = str(text or '').lower()
    grammar_cues = ('时态', '过去式', '现在进行', '一般现在', '将来时', '三单', '第三人称', '单复数', '复数',
                    '介词', '冠词', '比较级', '最高级', '代词', '宾格', '所有格', '语法', '句型', '连词成句', '被动', '定语从句')
    return 'grammar' if any(k in s for k in grammar_cues) else 'vocab'


def detect_chinese_kind(text):
    """Classify Chinese mistakes into typo / poetry / reading / writing for targeted scaffolds."""
    s = str(text or '')
    if any(k in s for k in ('古诗', '诗', '背诵', '默写', '文言', '名句', '课文背')):
        return 'poetry'
    if any(k in s for k in ('阅读', '短文', '段意', '中心', '修辞', '比喻', '拟人', '排比', '赏析', '理解')):
        return 'reading'
    if any(k in s for k in ('作文', '习作', '写话', '病句', '造句', '仿写', '标点', '扩句', '缩句')):
        return 'writing'
    return 'typo'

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
    # Avoid splitting trailing silent-e or trailing consonant codas into bogus syllables
    silent_e = len(w) >= 5 and w.lower().endswith('e') and not w.lower().endswith(('le', 'ee', 'ye'))
    core = w[:-1] if silent_e else w
    parts = re.findall(r'[^aeiouy]*[aeiouy]+(?:[^aeiouy](?=[^aeiouy]))?|[^aeiouy]+$', core, re.IGNORECASE)
    parts = [p for p in parts if p]
    if len(parts) > 1 and not re.search(r'[aeiouy]', parts[-1], re.IGNORECASE):
        tail = parts.pop()
        parts[-1] += tail
    if silent_e and parts:
        parts[-1] = parts[-1] + w[-1]
    return ' · '.join(parts) if len(parts) > 1 else w


def english_word_card(word, context=''):
    raw = re.sub(r'[^A-Za-z]', '', str(word or '')).strip()
    if not raw:
        return None
    phonics = extract_phonics_chunks(raw)
    curated = next((v for k, v in _ENGLISH_CARDS.items() if k.lower() == raw.lower()), None)
    if curated:
        return {
            'word': raw,
            'syllables': curated['syllables'],
            'ipa': curated.get('ipa', ''),
            'meaning': curated['meaning'],
            'phonics': phonics,
            'memory_tip': curated['memory_tip'],
            'sentence': curated['sentence'],
            'tts_lang': 'en-US',
            'schedule_hint': '建议间隔听读拼写：明天(+1天) → 3天后 → 7天后 → 14天后',
        }
    syl = split_syllables(raw)
    ph_hint = ('；重点字母组合：' + '、'.join(f'{p["chunk"]}({p["sound"]})' for p in phonics)) if phonics else ''
    return {
        'word': raw,
        'syllables': syl,
        'ipa': '',
        'meaning': '',
        'phonics': phonics,
        'memory_tip': f'按自然拼读拆成「{syl}」读两遍{ph_hint}，再遮住默写一次。',
        'sentence': f'I can spell the word "{raw}" step by step.',
        'tts_lang': 'en-US',
        'schedule_hint': '建议间隔听读拼写：明天(+1天) → 3天后 → 7天后 → 14天后',
    }


def math_concept_card(text):
    raw = str(text or '').strip()
    by_id = {sc['id']: sc for sc in _MATH_SCAFFOLDS}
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
    # Infer math concept directly from concrete arithmetic expressions (e.g. 52 - 17 -> borrowing subtraction)
    m_sub = re.search(r'(\d{2,3})\s*[-−]\s*(\d{1,3})', raw)
    if m_sub:
        a, b = int(m_sub.group(1)), int(m_sub.group(2))
        if a > b and (a % 10) < (b % 10):
            sc = by_id['borrow_sub']
            return {'kind': 'math_concept', **{k: sc[k] for k in ('concept', 'prereq_name', 'prereq_why', 'life_analogy', 'micro_step', 'check_prompt')}}
    m_add = re.search(r'(\d{2,3})\s*[+＋]\s*(\d{1,3})', raw)
    if m_add:
        a, b = int(m_add.group(1)), int(m_add.group(2))
        if (a % 10) + (b % 10) >= 10:
            sc = by_id['carry_add']
            return {'kind': 'math_concept', **{k: sc[k] for k in ('concept', 'prereq_name', 'prereq_why', 'life_analogy', 'micro_step', 'check_prompt')}}
    if re.search(r'\d+\s*/\s*\d+', raw):
        sc = by_id['fraction']
        return {'kind': 'math_concept', **{k: sc[k] for k in ('concept', 'prereq_name', 'prereq_why', 'life_analogy', 'micro_step', 'check_prompt')}}
    if re.search(r'\d+\.\d+', raw):
        sc = by_id['decimal']
        return {'kind': 'math_concept', **{k: sc[k] for k in ('concept', 'prereq_name', 'prereq_why', 'life_analogy', 'micro_step', 'check_prompt')}}
    if '÷' in raw:
        sc = by_id['div_remainder']
        return {'kind': 'math_concept', **{k: sc[k] for k in ('concept', 'prereq_name', 'prereq_why', 'life_analogy', 'micro_step', 'check_prompt')}}
    return {
        'kind': 'math_concept',
        'concept': raw[:28] or '数学概念',
        'prereq_name': '先把数字缩小成 10 以内的小例子，或画成实物图',
        'prereq_why': '孩子听不懂往往是中间跳了一步前置概念，先把这一小步补稳再回原题。',
        'life_analogy': f'讲「{raw[:20] or "这个概念"}」时先别套公式：拿手边积木或纸片演一遍小数字例子，让孩子亲眼看见变化。',
        'micro_step': '把原题里的数字缩小到 10 以内，先一起试做 1 道超简单热身题。',
        'check_prompt': '做完小例子后请孩子当“小老师”讲一遍为什么，再回到原题。',
    }


def chinese_scaffold_card(text):
    """Chinese subject scaffold (distinguishes char/radical, poetry, reading, and writing)."""
    raw = str(text or '').strip()
    if any(k in raw for k in ('古诗', '诗', '背诵', '默写', '文言', '名句')):
        return {
            'kind': 'chinese_scaffold',
            'concept': '古诗文与课文背默',
            'prereq_name': '先想画面意思，再记易错字偏旁',
            'life_analogy': '把诗句想象成一部 4 格连环画，先讲清每一句画了什么景、什么人，再专门圈出最容易写错的 1–2 个字看偏旁。',
            'micro_step': '先闭眼用自己的白话说一遍这句诗的画面，再把最容易写错的那 1 个字单独写两遍并说出偏旁含义。',
            'check_prompt': '盖住课本把整句默出来，然后自己当小老师逐字核对偏旁和标点。',
        }
    if any(k in raw for k in ('阅读', '短文', '段意', '中心', '修辞', '比喻', '拟人', '赏析', '理解')):
        return {
            'kind': 'chinese_scaffold',
            'concept': '阅读理解三步拆解',
            'prereq_name': '先回原文找定位句，再按点组织回答',
            'life_analogy': '阅读题像找线索：第 1 步去文章里画下对应原句；第 2 步看它用了什么手法或描写；第 3 步说出写出了什么特点或情感。',
            'micro_step': '先不急着写完整答案，只把题目关键词在原文里圈出来，并写下对应的 1 个小词。',
            'check_prompt': '对照三步检查：有没有答出“写了什么 + 表达了什么感受”？',
        }
    if any(k in raw for k in ('作文', '习作', '写话', '病句', '造句', '仿写', '标点')):
        return {
            'kind': 'chinese_scaffold',
            'concept': '句式表达与片段写作',
            'prereq_name': '先抓主干（谁干什么），再加画面细节',
            'life_analogy': '写句子像搭积木：先放稳“谁 + 干什么”的底座，再添上 1 个“看到的样子”或“听到的声音”，句子立刻就生动了。',
            'micro_step': '先用不到 10 个字写出最核心的一句话（谁在干什么），再给它加一个动作或表情词。',
            'check_prompt': '轻声读一遍自己写的句子，听听顺不顺口、有没有漏掉主语或标点。',
        }
    return {
        'kind': 'chinese_scaffold',
        'concept': '形近字 / 易错字词辨析',
        'prereq_name': '形旁表意 + 语境组词对比',
        'life_analogy': f'区分「{raw[:18] or "易错字词"}」时，不用死抄 10 遍：看偏旁猜意思（比如提手旁和手有关、三点水和水有关），再放进两个不一样的短语里一对比就记牢了。',
        'micro_step': '找出这两个字/词长得不一样的那一半（偏旁），分别组一个你最熟悉的词。',
        'check_prompt': '自己出 1 个生活里的小短句把刚分清的字用进去。',
    }


def extract_urls(text):
    """Extract clean http(s) / www URLs from free-form parent or child text."""
    seen = []
    for raw in _URL_RE.findall(str(text or '')):
        u = raw.rstrip('.,;:!?)]}，。；！？、）】》')
        if not u:
            continue
        if u.lower().startswith('www.'):
            u = 'https://' + u
        if u not in seen:
            seen.append(u)
    return seen


def strip_urls(text):
    """Remove URLs before running subject/English-word heuristics so links never become spelling words."""
    return re.sub(r'\s+', ' ', _URL_RE.sub(' ', str(text or ''))).strip()


def extract_english_words(text):
    cleaned = strip_urls(text)
    seen = []
    for w in _EN_WORD_RE.findall(cleaned):
        lw = w.lower()
        if lw not in _EN_IGNORE_WORDS and lw not in [x.lower() for x in seen]:
            seen.append(w)
    return seen


def knowledge_card_for_record(subject, title, note='', root=None):
    """Build read-only knowledge point & prerequisite step-back card directly for any wrong-question card."""
    subj = str(subject or '').strip()
    hay = f'{title or ""} {note or ""}'.strip()

    if subj == '数学' or any(k in hay for k in ('退位', '进位', '余数', '分数', '周长', '面积', '小数', '应用题', '负数', '数轴', '除法', '乘法')):
        card = math_concept_card(hay)
        if root is not None:
            from . import math_verifier
            tax = math_verifier.lookup_local_taxonomy_prereqs(root, hay)
            if tax and tax.get('prereqs'):
                card['taxonomy_prereqs'] = tax['prereqs']
                card['prereq_name'] = ' / '.join(tax['prereqs']) + '（本地知识依赖图） · ' + card['prereq_name']
        card['subject'] = '数学'
        return card

    if subj == '语文':
        card = chinese_scaffold_card(hay)
        card['subject'] = '语文'
        card.setdefault('prereq_why', '语文卡点重在先理解字理/语境/定位，再动手默写或作答，比机械重复更稳。')
        return card

    if subj == '英语':
        words = extract_english_words(hay)
        if detect_english_kind(hay) == 'grammar' or not words:
            return {
                'kind': 'english_scaffold',
                'subject': '英语',
                'concept': '英语语法信号词与句型结构',
                'prereq_name': '先圈主语与时间信号词，再定动词/名词变形',
                'prereq_why': '直接凭语感蒙词形容易反复出错，先找信号词就能稳住判断依据。',
                'life_analogy': '像看交通信号灯：先看主语（单/复数）和时间词（现在/过去/经常），再决定动词穿什么“衣服”。',
                'micro_step': '先不填空，只用手指指出句中决定变形的 1 个信号词。',
                'check_prompt': '请孩子说出为什么选这个变形（依据哪个主语或时间词）。',
            }
        wc = english_word_card(words[0])
        return {
            'kind': 'english_scaffold',
            'subject': '英语',
            'concept': f'单词拼读与记忆：{wc["word"]}',
            'prereq_name': f'自然拼读分节：{wc["syllables"]}' + (f' {wc["ipa"]}' if wc.get('ipa') else ''),
            'prereq_why': '按音节和字母组合拆拍，比逐字母死记减少一半工作记忆负担。',
            'life_analogy': wc['memory_tip'],
            'micro_step': f'跟着读两遍音节「{wc["syllables"]}」，再遮住拼写一遍。',
            'check_prompt': f'例句复现：{wc["sentence"]}',
        }

    return {
        'kind': 'general_scaffold',
        'subject': subj or '综合',
        'concept': str(title or '错题知识点').removeprefix('错题：')[:36],
        'prereq_name': '先退回课本/笔记原定义，再用一个小例子复述关键步骤',
        'prereq_why': '当前学科暂未配置专用知识依赖图，先用原题与课本概念把卡住的那 1 步讲透。',
        'life_analogy': '先让孩子指着原题说出“从哪一步开始不太确定”，再针对那一步做 1 道同难度例题。',
        'micro_step': '不急着重做整题，先把已知条件和最终要问的内容各自圈出来。',
        'check_prompt': '做完后请孩子用自己的话讲一遍解题关键步。',
    }

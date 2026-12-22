"""Lightweight controlled error/skill tag catalog for Chinese, English, and Math.

Absorbs the controlled-vocabulary pattern of structured educational taxonomies in a compact,
zero-dependency Python module so cross-week wrong questions aggregate cleanly across all core
subjects without shipping heavy question banks or requiring extra database tables.

Strictly read-only clues: never claims mastery ('已掌握') and never emits percentages ('%').
"""
import re

CATALOG = {
    '语文': (
        dict(id='cn_vocab', name='字词与同音形近字', focus='听写默写易错字、同音形近字、多音字与词语搭配',
             cues=('字词', '听写', '默写', '生字', '错别字', '同音字', '形近字', '多音字', '拼音', '组词', '成语', '词语', '笔顺', '部首')),
        dict(id='cn_recite', name='古诗文与课文背默', focus='古诗文背诵漏字、默写错字与理解性默写',
             cues=('古诗', '古文', '文言文', '背诵', '背默', '诗词', '名句', '课文默写', '日积月累')),
        dict(id='cn_reading', name='阅读理解审题与定位', focus='概括段意、抓关键词句、修辞作用与按点作答',
             cues=('阅读', '短文', '理解', '中心思想', '段意', '修辞', '比喻', '拟人', '排比', '赏析', '人物形象', '概括', '文段')),
        dict(id='cn_sentence', name='病句与句式表达', focus='修改病句、关联词、扩缩句与转述句',
             cues=('病句', '句式', '关联词', '把字句', '被字句', '反问句', '转述句', '缩句', '扩句', '仿写', '语序', '搭配不当')),
        dict(id='cn_writing', name='标点与习作结构', focus='标点规范、审题立意、段落层次与细节描写',
             cues=('标点', '逗号', '句号', '引号', '作文', '习作', '写话', '看图写话', '小练笔', '日记', '立意', '偏题')),
    ),
    '英语': (
        dict(id='en_spelling', name='单词拼写与自然拼读', focus='核心词拼写、字母组合发音与词义辨析',
             cues=('单词', '拼写', '默写', '词汇', '自然拼读', '音标', '发音', '漏字母', '拼错', '词义', 'vocab', 'spell')),
        dict(id='en_morphology', name='词形变化与单复数', focus='名词单复数、代词格、三单、比较级与词性转换',
             cues=('单复数', '复数', '三单', '第三人称', '代词', '宾格', '所有格', '比较级', '最高级', '词形', '过去分词', '现在分词', '介词', '冠词')),
        dict(id='en_grammar', name='时态与核心句型', focus='一般现在/过去/进行/将来时、疑问否定句与固定搭配',
             cues=('时态', '过去式', '现在进行', '一般现在', '将来时', '句型', '语法', '疑问句', '否定句', '固定搭配', '连词成句', '语序', 'tense')),
        dict(id='en_listening', name='听力辨音与信息抓取', focus='听前审题、时间数字人物定位与连读辨音',
             cues=('听力', '听写', '辨音', '听音', '录音', 'listening')),
        dict(id='en_reading', name='阅读细节定位与理解', focus='关键词定位、上下文猜词、完形填空与回答完整性',
             cues=('阅读', '完形', '短文', '对话', '选词填空', '补全对话', 'reading', 'comprehension')),
    ),
    '数学': (
        dict(id='math_calc', name='计算与符号法则', focus='进退位、分数小数四则、正负号与运算顺序',
             cues=('计算', '口算', '竖式', '脱式', '进位', '退位', '符号', '正负', '有理数', '分数', '小数', '乘法口诀', '简便运算', '约分', '通分')),
        dict(id='math_read', name='审题与隐含条件', focus='漏看单位/问法/否定词与多步条件提取',
             cues=('审题', '看错', '漏看', '单位', '换算', '抄错', '题意', '隐含条件', '没看清')),
        dict(id='math_concept', name='概念与公式理解', focus='定义混淆、性质定理与公式逆用',
             cues=('概念', '公式', '定义', '性质', '因数', '倍数', '质数', '合数', '比例', '百分', '方程意义')),
        dict(id='math_geo', name='几何图形与推理', focus='图形性质、周长面积体积、角度与推理步骤',
             cues=('几何', '图形', '三角形', '长方形', '正方形', '圆', '周长', '面积', '体积', '表面积', '角度', '平行', '垂直', '对称', '全等', '相似')),
        dict(id='math_model', name='应用题建模与步骤', focus='数量关系转化、列式列方程与检验作答',
             cues=('应用题', '解决问题', '行程', '工程', '方程', '列式', '数量关系', '画图', '线段图', '方案', '盈亏', '鸡兔')),
    ),
}

_PAREN_CLEAN = re.compile(r'[%％]+')


def _clean(text):
    return _PAREN_CLEAN.sub('', str(text or '').replace('已掌握', '近期表现稳定')).strip()


def normalize_subject(subject):
    text = str(subject or '').strip()
    if text in CATALOG:
        return text
    for key in CATALOG:
        if key in text:
            return key
    return ''


def catalog_for(subject):
    """Return lightweight read-only tag definitions for a subject (empty list if unknown)."""
    key = normalize_subject(subject)
    if not key:
        return []
    return [dict(id=item['id'], name=item['name'], focus=item['focus']) for item in CATALOG[key]]


def prompt_tags(subject):
    """Concise controlled tag names passed to diagnosis prompts for cross-week consistency."""
    return [item['name'] for item in catalog_for(subject)]


def extract_tags(subject, title='', note='', topic_names=()):
    """Extract structured weak-point clue tags for one wrong question, read-only.

    Priority:
    1. Parent-verified lines in note (`知识点（家长核对）：` / `错误类型（家长核对）：`).
    2. Current confirmed topic names (`topic_names`).
    3. Controlled subject-catalog keyword clues matched from title + note (max 2).
    """
    tags = []
    seen = set()

    def add(name, source):
        cleaned = _clean(name)[:36]
        if not cleaned or cleaned in seen:
            return
        seen.add(cleaned)
        tags.append(dict(name=cleaned, source=source))

    for line in str(note or '').splitlines():
        s = line.strip()
        for prefix in ('知识点（家长核对）：', '错误类型（家长核对）：'):
            if s.startswith(prefix):
                val = s[len(prefix):].strip()
                if val:
                    add(val, 'parent')

    for tname in topic_names or ():
        if tname:
            add(tname, 'topic')

    if not tags:
        key = normalize_subject(subject)
        hay = (str(title or '') + ' ' + str(note or '')).lower()
        for item in CATALOG.get(key, ()):
            if any(cue in hay for cue in item['cues']):
                add(item['name'], 'clue')
                if len(tags) >= 2:
                    break
    return tags


def summarize_by_subject(wrong_entries):
    """Group wrong-question tag clues per subject for quick parent focus (read-only)."""
    by_subject = {}
    for entry in wrong_entries or ():
        if entry.get('state') in ('待核题面或原答', '不算错'):
            continue
        subj = str(entry.get('subject') or '').strip()
        if not subj:
            continue
        plan = entry.get('review_plan') or {}
        due = bool(plan.get('due_now')) or entry.get('state') == '待订正'
        for tag in entry.get('tags') or ():
            name = _clean(tag.get('name'))
            if not name:
                continue
            bucket = by_subject.setdefault(subj, {})
            slot = bucket.get(name)
            if slot is None:
                slot = dict(name=name, count=0, due_count=0, source=tag.get('source') or 'clue',
                            sample_record_id=entry.get('record_id') or 0)
                bucket[name] = slot
            slot['count'] += 1
            if due:
                slot['due_count'] += 1
            if tag.get('source') == 'parent' and slot['source'] != 'parent':
                slot['source'] = 'parent'
    out = {}
    for subj, bucket in by_subject.items():
        ranked = sorted(bucket.values(), key=lambda x: (-x['due_count'], -x['count'], x['name']))[:5]
        if ranked:
            out[subj] = ranked
    return out

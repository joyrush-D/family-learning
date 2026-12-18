"""Pure display-only text splitting and deduplication for daily checklist cards.

Zero database, filesystem, or model side effects: every saved task or notice
stays verbatim in storage, and callers receive cleaned display lines only.
"""
import collections
import datetime as dt
import functools
import re
import unicodedata


def exact_day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) or value.startswith('0000'):
        return ''
    try:
        return value if dt.date.fromisoformat(value).isoformat() == value else ''
    except ValueError:
        return ''


_TITLE_LABEL = re.compile(r'[^：:\s，,。；;、《》()（）]{1,8}[：:]\s*')
_LINE_END = '。.；;！!？? '
_PAIRS = {'《': '》', '“': '”', '‘': '’', '「': '」', '『': '』', '（': '）', '(': ')', '【': '】', '[': ']'}
_SENTENCE_END = '。！？'
_STEP_END = '；'


def _sentences(line, ends=_SENTENCE_END):
    """A saved line as its own sentences, each ending after a full-width 。！？ (a run of them stays together) outside
    《》, quotes and brackets. A line with an unbalanced pair or an ASCII double quote stays whole; no word is changed."""
    if '"' in line:
        return [line]
    parts, closing, start = [], [], 0
    for i, ch in enumerate(line):
        if ch in _PAIRS:
            closing.append(_PAIRS[ch])
        elif ch in _PAIRS.values():
            if not closing or closing.pop() != ch:
                return [line]
        elif ch in ends and not closing and (i + 1 == len(line) or line[i + 1] not in ends):
            parts.append(line[start:i + 1].strip())
            start = i + 1
    if closing:
        return [line]
    return [x for x in parts + [line[start:].strip()] if x]


def _steps(line):
    """A shown line as the parts its own top-level full-width ； joins, in order, each keeping its ；: the same guard as
    _sentences (never inside 《》, quotes or brackets; an unbalanced pair or an ASCII double quote keeps the line whole), and
    marks alone never make a line. Commas and an ASCII ; never cut. Lines of the same card, never items of their own."""
    steps = []
    for part in _sentences(line, _STEP_END):
        if steps and not (re.search(r'\w', part) and re.search(r'\w', steps[-1])):
            steps[-1] += part
        else:
            steps.append(part)
    return steps


_THIS_PAGE = r'这一页|这页|本页|该页|此页'
_BACK_TO_SAME_WORK = r'\s*(?:请|让|由)?\s*(?:家长|学生|孩子|同学们?)?\s*(?:[听读看做写]完(?:后|以后|之后)?|完成后)?\s*(?:在|于)?\s*'


def _stated_clauses(text):
    """A line's own clauses as the card reads them; a leading 请 asks nothing more.

    这一页/本页 is the line's one 第N页 only when it stands in the very next clause after nothing but its asker and a word
    back to the same work (…课本第20页的对话朗读三遍；请家长听完后在这一页签字). Another material named before it
    (听写本本页) or taken out in between (取出听写本；…本页) leaves its page unknown, so no clause is read as the same."""
    clauses = [c.strip() for c in re.split(r'[，,；;。！!？?]', text) if c.strip()]
    pages = [(n, m[0]) for n, c in enumerate(clauses) for m in re.finditer(r'第\s*\d+\s*页', c)]
    if len(pages) == 1 and pages[0][0] + 1 < len(clauses):
        n, page = pages[0]
        back = re.match(_BACK_TO_SAME_WORK + '(' + _THIS_PAGE + ')', clauses[n + 1])
        if back:
            clauses[n + 1] = clauses[n + 1][:back.start(1)] + page + clauses[n + 1][back.end(1):]
    return {re.sub(r'^请', '', c) for c in clauses}


_CLAUSE_MARKS = '，,；;。！!？?'
_LABEL_LINE = re.compile(r'^(提交要求|补充要求|补充说明|正文)[：:]\s*')

# Helpers that only fill a gap in wording, never carry a fact of their own (C2 fold equivalence).
_FOLD_CHARS = '的了着里吧呢啊呀哦嘛和与及而'
_NUM = re.compile(r'第?\d+(?:[至到\-—~]\d+)?\s*[页题课节遍张本号点分个次行段字天周月]?')
_NEG = ('不', '没', '别', '勿', '禁止', '取消', '免')
_NEG_RE = re.compile('|'.join(_NEG))
_OBJ = re.compile(r'《[^》]*》')
_TIME = re.compile(r'(今天|今晚|明天|明早|后天|周[一二三四五六日天]|\d{1,2}月\d{1,2}日|\d{1,2}[点时])')


@functools.lru_cache(maxsize=16384)
def _plain_cached(text):
    text = unicodedata.normalize('NFKC', text).lower()
    return ''.join(ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith('P'))


def _plain(text):
    """The words of a line for comparison only: width, case, blanks and punctuation do not make a repeat; never shown."""
    return _plain_cached(str(text or ''))


def _fold_key(text):
    """A plain line without the particles that change no fact (里/的/了/和…), so only wording differs."""
    return ''.join(ch for ch in str(text or '') if ch not in _FOLD_CHARS)


def _same_content(a, b):
    """Two plain texts say the same thing: equal, one a continuous part of the other, or only particles apart."""
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    ka, kb = _fold_key(a), _fold_key(b)
    return bool(ka) and ka == kb


def _covered_by(whole, part):
    """C2/C3: part adds nothing over whole: same content, or part is a continuous piece of whole (direction matters
    for lines: a longer line carrying new words is never 'covered')."""
    if not whole or not part:
        return False
    if part == whole or part in whole:
        return True
    return _fold_key(part) == _fold_key(whole) and bool(_fold_key(part))


def _tokens(text):
    """Facts a title-cut may not make vanish: numbers/pages/items, 《》 objects, times and negations."""
    text = str(text or '')
    return set(_NUM.findall(text)) | set(_OBJ.findall(text)) | set(_TIME.findall(text)) | {n for n in _NEG if n in text}


def _multiset_le(part, whole):
    """Every character of part is available in whole, counting each one only as often as whole has it."""
    left = collections.Counter(whole)
    for ch in part:
        if not left.get(ch, 0):
            return False
        left[ch] -= 1
    return True


@functools.lru_cache(maxsize=4096)
def _title_prefix_removed(line, title):
    """C4: an opening of a line that only retells the title reads once, in the title.

    A prefix is taken only at a spoken punctuation mark (：，；。) and only when every one of its words is in the title
    (multiset), no number/page/item, 《》 object, time or negation of the prefix is absent from the title, and it is at
    least 60% of the title. Otherwise the whole line stays: a new 题号 (第1、2题 over 第1题) or a swapped page/item
    (第3页第2题 over 第2页第3题) is never cut away. Returns (rest, taken); empty rest means the line only retold the
    title and is left out."""
    tp = _plain(title)
    if not tp:
        return line, False
    label = _TITLE_LABEL.match(title)
    bare = _plain(title[label.end():] if label else title)
    cuts = sorted({n for n, ch in enumerate(line) if ch in '：:，,；;。.'} | {len(line)}, reverse=True)
    for cut in cuts:
        prefix = line[:cut].strip()
        rest = line[cut + 1:].strip() if cut < len(line) else ''
        pp = _plain(prefix)
        if not pp or len(pp) < max(2, int(0.6 * len(tp))):
            continue
        if not _multiset_le(pp, tp):
            continue
        if _NEG_RE.search(title) and _NEG_RE.search(line) and pp != tp:
            continue
        if _tokens(prefix) - _tokens(title):
            continue
        if rest and pp == bare:
            continue
        if rest:
            return rest, True
        return '', True
    return line, False


_SALUTATION_PREFIX = re.compile(r'^(?:请?(?:同学们|孩子们|小朋友们)[，,：:\s]*)')


def _whole_title_repeat(line, title):
    """C3: a whole line that only retells the title is left out; its numbers, objects, times and negations read.

    A title's range (第1—3题) and a line's single item (第13题) both flatten to 第13题 under _plain; the token guard
    keeps them apart, as _title_prefix_removed already does for a line opening."""
    stripped = _SALUTATION_PREFIX.sub('', str(line or '').strip())
    had_salutation = stripped != str(line or '').strip() and not re.search(r'家长|爸爸|妈妈', str(title or '') + '\n' + str(line or '')) and bool(_plain(stripped))
    if had_salutation:
        line = stripped
    a, b = _plain(title), _plain(line)
    if not b:
        return False
    if _tokens(line) - _tokens(title):
        return False
    if _NEG_RE.search(line) and a != b:
        return False
    if _covered_by(a, b):
        return True
    return had_salutation and len(b) >= max(2, int(0.6 * len(a))) and _multiset_le(b, a)


def _clause_parts(line):
    """A line's own clauses with their punctuation (top-level commas and sentence marks)."""
    return [part for part in _sentences(line, _CLAUSE_MARKS) if _plain(part)]


_OWN_CLAUSE = re.compile(
    r'(?:(?:不用|不需要|无需|无须|不必)[抄写列算填做答画读背]|(直接)[写填答算列])'
    r'(?:(?![第一二三四五六七八九十百千两几半前后其余剩另他它这那此该某各每全别同也都还再又就才只仅即并和或及与而但如若除则便'
    r'不没无非未勿免禁在到给进入于向往完好成出起来去回上下了着熟对错会清满齐今明昨早晚写诵])[一-鿿]){1,4}'
)


def _exemption_action_lines(line):
    """Display only (the day view's school rows): a saved line that is exactly an explicit exemption and a direct writing/
    answer action, each with its own object, joined by one top-level comma in either order (不用抄题，直接写得数。 /
    直接写得数，不用抄题。), reads as those two lines, so a view that files a line by its opening negation keeps both roles."""
    text = str(line or '')
    parts = _clause_parts(text)
    if len(parts) != 2 or ''.join(parts) != re.sub(r'\s+', '', text):
        return [line]
    clauses = [part.rstrip(_CLAUSE_MARKS) for part in parts]
    if parts[0][len(clauses[0]):] not in ('，', ',') or parts[1][len(clauses[1]):] not in ('', '。', '！', '!', '；', ';'):
        return [line]
    own = [_OWN_CLAUSE.fullmatch(clause) for clause in clauses]
    if not all(own) or bool(own[0][1]) == bool(own[1][1]):
        return [line]
    return [clauses[0] + '。', parts[1]]


def _clause_covered(part, shown_clauses):
    """C2: this clause adds nothing over one already shown."""
    return any(_covered_by(whole, part) for whole in shown_clauses)


def _without_repeats(line, shown):
    """C2: every clause reads once in this card; C6 keeps every word that is not a repeat."""
    shown_clauses = [x for whole in shown for x in (_plain(part) for part in _clause_parts(whole)) if x]
    kept, local, changed, last_marks = [], [], False, ''
    for chunk in _clause_parts(line):
        part = _plain(chunk)
        if part in local or _clause_covered(part, shown_clauses + local):
            changed = True
            last_marks = chunk[len(chunk.rstrip(_CLAUSE_MARKS)):]
            continue
        local.append(part)
        kept.append(chunk)
        last_marks = ''
    if not changed:
        return line, False
    if last_marks and kept:
        kept[-1] = kept[-1].rstrip(_CLAUSE_MARKS) + last_marks
    return ''.join(kept).strip(), True


def _label_line(content, shown):
    """C1/C6: a labelled line (提交要求：…) without its label."""
    if not content:
        return '', set()
    if shown and _stated_clauses(content) <= set().union(*map(_stated_clauses, shown)):
        return '', set()
    if shown:
        previous = shown[-1].rstrip(_LINE_END)
        clause = re.split(r'[，,；;]', previous)[-1].strip()
        core = content.rstrip(_LINE_END).strip()
        if clause and core.startswith(clause):
            at = shown[-1].rfind(clause)
            if at >= 0:
                shown[-1] = shown[-1][:at] + core + shown[-1][at + len(clause):]
                return '', {len(shown) - 1}
    return content, set()


_COMPOUND_SPLIT = re.compile(r'[后，,；;]')


def _compound_parts(line):
    """The pieces a combined restatement joins with 后/，/；, compared as plain words (display only)."""
    return [part for part in (_plain(x) for x in _COMPOUND_SPLIT.split(str(line or ''))) if part]


def _compound_covered(line, shown_text):
    """True when every piece of this line already reads earlier, with its digits and negations also present there."""
    parts = _compound_parts(line)
    if len(parts) < 2 or not all(part in shown_text for part in parts):
        return False
    if any(ch in line and ch not in shown_text for ch in '不没别勿禁'):
        return False
    return not (set(re.findall(r'\d+', str(line))) - set(re.findall(r'\d+', shown_text)))


def _compound_drops(shown):
    """Indices of combined restatement lines that add nothing over the lines already shown before them."""
    if len(shown) < 3:
        return set()
    drops, kept = set(), []
    for i, line in enumerate(shown):
        before = ''.join(_plain(whole) for whole in kept)
        if len(shown) - len(drops) - 1 >= 2 and _compound_covered(line, before):
            drops.add(i)
        else:
            kept.append(line)
    return drops


_COUNT_NUMS = {'一': '1', '二': '2', '两': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9', '十': '10'}
_COUNT_CLASSIFIER_RE = re.compile(r'(?<![第\d一二三四五六七八九十百千])([一二两三四五六七八九十])(?=(?:遍|次)(?![一-鿿]))')


def _normalize_step_counts(text):
    return _COUNT_CLASSIFIER_RE.sub(lambda m: _COUNT_NUMS[m.group(1)], str(text or ''))


_SAME_STEP = (
    (re.compile(r'完成后|做完后'), '做完'),
    (re.compile(r'(夹|袋|盒)里'), r'\1'),
    (re.compile(r'^(?:请|(?:需要|需|要|由)(?=家长签(?:名|字)))'), ''),
    (re.compile(r'后$'), ''),
    (re.compile(r'(?:语文|数学|英语|科学)老师'), '老师'),
    (re.compile(r'明早'), '明天'),
    (re.compile(r'放(?:进|入|到)'), '放'),
    (re.compile(r'^(.*[^需请要由])(?:需要|需|要|请|由)家长签(名|字)$'), r'家长在\1签\2'),
)
_SPECIFIC = re.compile(r'明早|(?:语文|数学|英语|科学)老师')
_DISPLAY_NEG = re.compile(r'不|没|无|免|别|勿|未|禁')
_DISPLAY_CLAUSE = re.compile(r'[，,；;。！!？?]')
_GENERIC_DONE = re.compile(r'(?:今天|今晚)?(?:完成|做完)(今天|今晚)?的?(语文|数学|英语|科学)?(《[^》]+》)[。！!]?')


def _step_key(clause):
    clause = _normalize_step_counts(clause.strip())
    for pattern, repl in _SAME_STEP:
        clause = pattern.sub(repl, clause)
    return _plain(clause)


def _step(clause):
    """A clause as (step, qualifiers)."""
    text = _SAME_STEP[0][0].sub(_SAME_STEP[0][1], clause.strip())
    quals = {m.group() for m in _SPECIFIC.finditer(text)}
    done = re.match(r'做完后?', text)
    if done and _plain(text[done.end():]):
        quals.add('做完')
        text = text[done.end():]
    return _step_key(text), frozenset(quals)


def _clause_texts(line):
    return [c for c in _DISPLAY_CLAUSE.split(line) if _plain(c)]


def _with_clause(line, n, text):
    """line with its n-th clause (as _clause_texts counts) worded as text; every other word and mark stays."""
    span = [m for m in re.finditer(r'[^，,；;。！!？?]+', line) if _plain(m.group())][n]
    seg = span.group()
    start = span.start() + len(seg) - len(seg.lstrip())
    end = span.start() + len(seg.rstrip())
    return line[:start] + text.strip() + line[end:]


def _restated_in(short, long):
    """Display only: each clause of short is the same step as one clause of long, in the same or a more specific wording."""
    if _DISPLAY_NEG.search(short) or _DISPLAY_NEG.search(long):
        return False
    if set(re.findall(r'\d+', _normalize_step_counts(short))) - set(re.findall(r'\d+', _normalize_step_counts(long))):
        return False
    steps = [_step(c) for c in _DISPLAY_CLAUSE.split(long)]
    own = [s for s in (_step(c) for c in _DISPLAY_CLAUSE.split(short)) if s[0]]
    return bool(own) and all(len(k) >= 2 and any(k == key and q <= quals for key, quals in steps) for k, q in own)


def _specific_repeats(lines, heading, complete_on=''):
    """Deduplicate lines whose every step is stated at least as specifically by other shown lines."""
    steps = [[_step(c) for c in _clause_texts(line)] for line in lines]
    drops, keys = set(), []
    held = collections.Counter()
    for own in steps:
        ks = {k for k, _ in own if k}
        keys.append(ks)
        for k in ks:
            held[k] += 1
    told = []
    for own in keys:
        ok = True
        for k in own:
            if held[k] < 2:
                ok = False
                break
        told.append(ok)
    free = [not _DISPLAY_NEG.search(line) for line in lines]
    by_step = {}
    for j, own in enumerate(steps):
        if told[j] and free[j]:
            for key, qs in own:
                if len(key) >= 2:
                    by_step.setdefault(key, []).append((j, qs))

    def stated(i, k, q, more=False):
        for j, qs in by_step.get(k, ()):
            if j != i and j not in drops and q <= qs and (not more or q < qs):
                return True
        return False

    for i in reversed(range(len(lines))):
        own = [(k, q) for k, q in steps[i] if k]
        if not (free[i] and own and len(lines) - len(drops) > 1):
            continue
        all_ok, more_ok = True, False
        for k, q in own:
            if len(k) < 2 or not stated(i, k, q):
                all_ok = False
                break
            if not more_ok and stated(i, k, q, True):
                more_ok = True
        if all_ok and more_ok:
            drops.add(i)
    for i, line in enumerate(lines):
        if i in drops:
            continue
        done = _GENERIC_DONE.fullmatch(line.strip())
        if (done and done.group(3) in heading and re.search(r'完成|做完', heading)
                and (not done.group(2) or done.group(2) in heading)
                and (not re.search(r'今天|今晚', line) or exact_day(complete_on))
                and len(lines) - len(drops) > 1):
            drops.add(i)
            continue
        for j, other in enumerate(lines):
            if (j != i and j not in drops and _restated_in(line, other)
                    and (not _restated_in(other, line) or j < i) and told[j]):
                drops.add(i)
                break
    lines = list(lines)
    for j in range(len(lines)):
        if j in drops or not told[j] or not free[j]:
            continue
        moves = []
        for n, (k, q) in enumerate(steps[j]):
            if not k or stated(j, k, q):
                continue
            at = [(i, m) for i in range(len(lines)) if i != j and i not in drops and free[i]
                  for m, (key, qs) in enumerate(steps[i]) if key == k and qs < q]
            if len(k) < 2 or len(at) != 1:
                moves = []
                break
            moves.append((at[0], n))
        if not moves:
            continue
        for (i, m), n in moves:
            lines[i] = _with_clause(lines[i], m, _clause_texts(lines[j])[n])
            steps[i][m] = steps[j][n]
        drops.add(j)
    return [line for i, line in enumerate(lines) if i not in drops]


def action_lines(title, action, words=None, complete_on=''):
    """The saved action's lines as a card under this title shows them; display only, nothing is saved or rewritten."""
    saved = [x.strip() for x in str(action or '').splitlines()]
    if words:
        saved = [words['lead'] + x if x.startswith(words['work']) else x for x in saved]
    lines = [x for line in saved if line for x in _sentences(line)]
    heading = str(title or '').strip().rstrip(_LINE_END)
    label = _TITLE_LABEL.match(heading)
    if lines and heading and lines[0].rstrip(_LINE_END) and lines[0].rstrip(_LINE_END) in (heading, heading[label.end():] if label else heading):
        lines = lines[1:]
    elif lines and label:
        own = heading[:label.end()].rstrip()
        if lines[0].startswith(own) and lines[0][len(own):].strip():
            lines[0] = lines[0][len(own):].strip()
    shown, edited = [], set()
    heading_plain = _plain(heading)
    for line in lines:
        labelled = _LABEL_LINE.match(line)
        if labelled:
            content = line[labelled.end():].strip()
            if not _plain(content):
                continue
            content, taken = _title_prefix_removed(content, heading)
            if taken and not _plain(content):
                continue
            cp = _plain(content)
            if _covered_by(heading_plain, cp):
                continue
            if any(_covered_by(_plain(whole), cp) for whole in shown):
                continue
            content, touched = _label_line(content, shown)
            if not _plain(content):
                continue
            edited.update(touched)
            edited.add(len(shown))
            shown.append(content)
            continue
        line, taken = _title_prefix_removed(line, heading)
        if taken and not _plain(line):
            continue
        if _whole_title_repeat(line, heading):
            continue
        if any(_covered_by(_plain(whole), _plain(line)) for whole in shown):
            continue
        parts = _compound_parts(line)
        if len(parts) >= 2:
            before = ''.join(_plain(whole) for whole in shown)
            if any(part in before for part in parts):
                if taken:
                    edited.add(len(shown))
                shown.append(line)
                continue
        line, repeated = _without_repeats(line, shown)
        if not _plain(line):
            continue
        if taken or repeated:
            edited.add(len(shown))
        shown.append(line)
    drops = _compound_drops(shown)
    out = []
    for i, line in enumerate(shown):
        if i in drops:
            continue
        parts = _steps(line)
        if i in edited:
            parts = [part.strip().strip('；;，,') for part in parts]
        out.extend(part for part in parts if _plain(part))
    return _specific_repeats(out, heading, complete_on)

"""Deterministic K12 math verifier & optional local `cn-math-taxonomy` prerequisite reader.

Inspired by:
- `illwy/k12-ai-tutor` & `taleemsquare/k12-learning-tools`: never trust raw LLM arithmetic;
  verify calculations deterministically using Python AST + exact Fractions.
- `xiaoyang111222/cn-math-taxonomy` (CC BY-NC 4.0): read optional user-installed local
  `knowledge/topics.json` & `knowledge/dependencies.json` without bundling CC BY-NC data.
"""
import ast
from fractions import Fraction
import json
import operator
from pathlib import Path
import re


_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def eval_exact(expr):
    """Safely evaluate a pure arithmetic/fraction expression using exact Fraction math.

    Returns a Fraction or None if expression is unsupported/invalid. Never uses eval().
    """
    s = str(expr or '').strip()
    if not s or len(s) > 80:
        return None
    s = s.replace('×', '*').replace('÷', '/').replace('−', '-').replace('＋', '+').replace('（', '(').replace('）', ')')
    if not re.fullmatch(r'[0-9+\-*/().\s]+', s):
        return None
    try:
        tree = ast.parse(s, mode='eval')
    except SyntaxError:
        return None

    def _walk(node):
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return Fraction(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = _walk(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            left = _walk(node.left)
            right = _walk(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError()
            return _SAFE_OPS[type(node.op)](left, right)
        raise ValueError('unsupported node')

    try:
        return _walk(tree)
    except Exception:
        return None


def _format_fraction(val, prefer_decimal=False):
    if val.denominator == 1:
        return str(val.numerator)
    if prefer_decimal:
        d = val.denominator
        while d % 2 == 0:
            d //= 2
        while d % 5 == 0:
            d //= 5
        if d == 1:
            txt = f'{float(val):.10f}'.rstrip('0').rstrip('.')
            return txt
    return f'{val.numerator}/{val.denominator}'


_REMAINDER_EQ_RE = re.compile(
    r'(?<![0-9A-Za-z_./])(\d+)\s*[÷/]\s*(\d+)\s*=\s*(\d+)\s*(?:……|\.\.\.|…+|余)\s*(\d+)(?![0-9A-Za-z_./])'
)
_TERM = r'(?:[+\-−]?\d+(?:\.\d+)?|\([^()]{1,48}\))'
_FULL_EQ_RE = re.compile(
    rf'(?<![0-9A-Za-z_./])({_TERM}(?:\s*[+\-−×*÷/]\s*{_TERM})+)\s*=\s*([+\-−]?\d+(?:\.\d+)?(?:/\d+)?)(?![0-9A-Za-z_./]|\s*[+\-−×*÷/])'
)


def verify_equation_claim(text):
    """Deterministically verify arithmetic & remainder equations in generated text.

    Handles:
    - Division with remainder (`11 ÷ 3 = 3 …… 2`, `23 ÷ 4 = 5 余 3`)
    - Decimals (`3.5 + 1.2 = 4.7`), negative numbers (`-3 + 5 = 2`), fractions (`1/4 + 2/4 = 3/4`)
    - Multi-step & parenthesized expressions (`(12 + 8) × 3 = 60`, `10 - 3 + 2 = 9`)
    Never slices decimals/remainders/multi-step expressions into false positives.
    """
    raw = str(text or '')
    mismatches = []

    # 1. Verify division-with-remainder equations first and mask them before general matching
    def _check_rem(m):
        a, b, q, r = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        if b <= 0:
            mismatches.append(f'{a} ÷ {b} 除数不能为 0')
        elif q * b + r != a or not (0 <= r < b):
            eq_q, eq_r = divmod(a, b)
            mismatches.append(f'{a} ÷ {b} 应等于 {eq_q} 余 {eq_r}（原写 {q} 余 {r}）')
        return ' ' * len(m.group(0))

    masked = _REMAINDER_EQ_RE.sub(_check_rem, raw)

    # 2. Verify full arithmetic equations (decimals, negatives, fractions, multi-step, parentheses)
    for m in _FULL_EQ_RE.finditer(masked):
        lhs, rhs = m.group(1), m.group(2)
        lv, rv = eval_exact(lhs), eval_exact(rhs)
        if lv is not None and rv is not None and lv != rv:
            prefer_dec = ('.' in lhs) or ('.' in rhs)
            expected = _format_fraction(lv, prefer_decimal=prefer_dec)
            mismatches.append(f'{lhs.strip()} 应等于 {expected}（原写 {rhs.strip()}）')
    return mismatches


def verify_and_sanitize_items(items):
    """Run deterministic arithmetic verification across generated practice items (prompt, hints & parent_reference)."""
    checked = []
    for it in items or []:
        copy = dict(it)
        ref = str(copy.get('parent_reference') or '')
        slips = verify_equation_claim(ref)
        for field_text in (copy.get('prompt') or '', *(copy.get('hints') or [])):
            for slip in verify_equation_claim(field_text):
                if slip not in slips:
                    slips.append(slip)
        if slips:
            copy['verified'] = False
            copy['verify_slips'] = slips
            copy['parent_reference'] = ref + ' 【自动验算提醒：' + '；'.join(slips) + '】'
        else:
            copy['verified'] = True
            copy.pop('verify_slips', None)
        checked.append(copy)
    return checked


def _parse_remainder_pair(text):
    s = str(text or '').strip()
    m = re.search(r'(\d+)\s*(?:盘|座|组|袋|个|次|天|人|份)?\s*(?:……|\.\.\.|…+|余|剩|还剩|多)\s*(\d+)', s)
    if m:
        return int(m.group(1)), int(m.group(2))
    nums = re.findall(r'\d+', s)
    if len(nums) == 2 and any(k in s for k in ('余', '剩', '多', '...', '…', ',', '，', ' ')):
        return int(nums[0]), int(nums[1])
    return None


def check_child_answer(child_ans, expected_answer, answer_type='open'):
    """Deterministically verify a child's submitted answer for objective practice items.

    Returns:
      - {'checked': False} for open-ended / Feynman / sentence items (needs parent quick check)
      - {'checked': True, 'correct': bool, 'feedback': str} for objective math/remainder/spelling items
    Never uses harsh language or red-X shaming; feedback is always warm and actionable.
    """
    exp = str(expected_answer or '').strip()
    atype = str(answer_type or 'open').strip().lower()
    ans = str(child_ans or '').strip()
    if not exp or atype in ('open', ''):
        return {'checked': False}

    if atype == 'english_spell':
        norm_exp = re.sub(r'[^a-z]', '', exp.lower())
        norm_ans = re.sub(r'[^a-z]', '', ans.lower())
        if not norm_exp:
            return {'checked': False}
        if norm_ans == norm_exp:
            return {'checked': True, 'correct': True, 'feedback': '拼写完全准确！'}
        # Gentle letter-level diff clue without spoiling the missing letters
        masked = []
        wrong_pos = 0
        for i, ch in enumerate(norm_exp):
            if i < len(norm_ans) and norm_ans[i] == ch:
                masked.append(ch)
            else:
                masked.append('_')
                wrong_pos += 1
        pattern = ' '.join(masked)
        if len(norm_ans) != len(norm_exp):
            hint = f'字母个数差了一点点（共 {len(norm_exp)} 个字母，当前对上的位置：{pattern}），再慢速听一遍按音节拼！'
        else:
            hint = f'有 {wrong_pos} 处字母位置不太一样（已对上：{pattern}），看看提示或慢速听一遍再改！'
        return {'checked': True, 'correct': False, 'feedback': hint, 'diff_pattern': pattern}

    if atype == 'chinese_exact':
        norm_exp = re.sub(r'[\s，,。\.！!？?；;：:、“”""‘’\'\(\)（）《》]', '', exp)
        norm_ans = re.sub(r'[\s，,。\.！!？?；;：:、“”""‘’\'\(\)（）《》]', '', ans)
        if not norm_exp:
            return {'checked': False}
        if norm_ans == norm_exp:
            return {'checked': True, 'correct': True, 'feedback': '字形和顺序完全准确！'}
        # Highlight matching characters vs blanks without spoiling target chars
        masked = []
        diff_n = 0
        for i, ch in enumerate(norm_exp):
            if i < len(norm_ans) and norm_ans[i] == ch:
                masked.append(ch)
            else:
                masked.append('□')
                diff_n += 1
        pattern = ''.join(masked)
        if len(norm_ans) != len(norm_exp):
            hint = f'字数差了一点点（应有 {len(norm_exp)} 字，已写对：{pattern}），检查一下有没有漏字或多字！'
        else:
            hint = f'有 {diff_n} 个字和原句不一样（已对上：{pattern}），重点看看方框处的偏旁和字形！'
        return {'checked': True, 'correct': False, 'feedback': hint, 'diff_pattern': pattern}

    if atype == 'remainder':
        exp_pair = _parse_remainder_pair(exp)
        if exp_pair is None:
            return {'checked': False}
        got_pair = _parse_remainder_pair(ans)
        if got_pair == exp_pair:
            return {'checked': True, 'correct': True, 'feedback': '商和余数都算得很准！'}
        return {
            'checked': True,
            'correct': False,
            'feedback': '商或余数还差一点点，写清楚「几余几」（比如 3余2），并确认余数比除数小哦！',
        }

    if atype == 'math':
        exp_val = eval_exact(exp)
        if exp_val is None:
            return {'checked': False}
        # 1. Try full answer as expression; 2. Try RHS after '='; 3. Try extracted numeric tokens
        candidates = [ans]
        if '=' in ans:
            candidates.insert(0, ans.rsplit('=', 1)[-1].strip())
        # Extract fractions/decimals/signed numbers in short prose answers like "答案是 35 本" or "12"
        tokens = re.findall(r'[+\-−]?\d+(?:\.\d+)?(?:/\d+)?', ans)
        if tokens:
            candidates.append(tokens[-1])
            if len(tokens) == 1:
                candidates.insert(0, tokens[0])
        for cand in candidates:
            got = eval_exact(cand)
            if got is not None and got == exp_val:
                return {'checked': True, 'correct': True, 'feedback': '算得很稳，这一步答对啦！'}
        return {
            'checked': True,
            'correct': False,
            'feedback': '这一步结果还差一点点，别着急，先看看提示或检查一下进退位/小数点再改一次试试！',
        }

    return {'checked': False}


def lookup_local_taxonomy_prereqs(root_path, text):
    """Optional read-only lookup into user-installed `knowledge/` cn-math-taxonomy pack.

    Never crashes if absent; strictly read-only.
    """
    kdir = Path(root_path) / 'knowledge'
    topics_p = kdir / 'topics.json'
    deps_p = kdir / 'dependencies.json'
    if not (topics_p.is_file() and deps_p.is_file()):
        return None
    try:
        topics = json.loads(topics_p.read_text(encoding='utf-8'))
        deps = json.loads(deps_p.read_text(encoding='utf-8'))
    except Exception:
        return None
    if isinstance(topics, dict):
        topics = topics.get('topics', [])
    if isinstance(deps, dict):
        deps = deps.get('dependencies', deps.get('edges', []))

    by_id = {t.get('id'): t for t in topics if isinstance(t, dict) and t.get('id')}
    q = str(text or '').strip()
    matched = None
    for t in by_id.values():
        name = str(t.get('name') or '')
        if name and len(name) >= 2 and name in q:
            matched = t
            break
    if not matched:
        return None

    prereqs = []
    for edge in deps:
        if not isinstance(edge, dict):
            continue
        tgt = edge.get('target') or edge.get('to') or edge.get('topic_id')
        src = edge.get('source') or edge.get('from') or edge.get('prereq_id')
        if tgt == matched['id'] and src in by_id:
            prereqs.append(str(by_id[src].get('name') or ''))
    prereqs = [p for p in dict.fromkeys(prereqs) if p][:3]
    return {'topic_id': matched['id'], 'topic_name': matched.get('name', ''), 'prereqs': prereqs}

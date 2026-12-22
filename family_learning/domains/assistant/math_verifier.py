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


def verify_equation_claim(text):
    """Check simple `A op B = C` equations embedded in generated parent_reference text.

    Returns list of mismatch strings (empty list means all detected equations are exact).
    """
    mismatches = []
    # Match clean standalone equations like `52 - 17 = 35` or `1/4 + 2/4 = 3/4`
    pattern = re.compile(r'(?<![0-9/])(\d+(?:/\d+)?\s*[+\-−×*÷/]\s*\d+(?:/\d+)?)\s*=\s*(\d+(?:/\d+)?)(?!\s*[+\-−×*÷/])')
    for m in pattern.finditer(str(text or '')):
        lhs, rhs = m.group(1), m.group(2)
        lv, rv = eval_exact(lhs), eval_exact(rhs)
        if lv is not None and rv is not None and lv != rv:
            expected = str(lv.numerator) if lv.denominator == 1 else f'{lv.numerator}/{lv.denominator}'
            mismatches.append(f'{lhs.strip()} 应等于 {expected}（原写 {rhs.strip()}）')
    return mismatches


def verify_and_sanitize_items(items):
    """Run deterministic arithmetic verification across generated practice items.

    Any item whose parent_reference contains a verifiable arithmetic slip gets auto-annotated
    so a parent never receives a silently wrong LLM answer key.
    """
    checked = []
    for it in items or []:
        copy = dict(it)
        ref = str(copy.get('parent_reference') or '')
        slips = verify_equation_claim(ref)
        if slips:
            copy['verified'] = False
            copy['parent_reference'] = ref + ' 【自动验算提醒：' + '；'.join(slips) + '】'
        else:
            copy['verified'] = True
        checked.append(copy)
    return checked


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

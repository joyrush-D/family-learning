"""Fictional regressions: one projection call reads each legacy fold target, each task's named objects and each card's
step coverage once, with the 50b4e4e per-row / per-notice / per-pair scans (copied below) as the oracle and frozen hand
truths; a read-only app read reuses its own day projection, and a second read after a fictional correction proves again.
All children, teachers and messages are fictional; no model, collection, print, subprocess or network is used."""
import contextlib
import json
import socket
import sqlite3
import subprocess
import sys
import unittest
from unittest import mock

import family_agenda
import family_agent
import test_daily_list_whole_day as whole_day

A = family_agenda


def old_specific_repeats(lines, heading, complete_on=''):  # 50b4e4e's scan, verbatim but for the module prefix
    drops=set();keys=[{A._step_key(c) for c in A._DISPLAY_CLAUSE.split(line)}-{''} for line in lines]
    for i,line in enumerate(lines):
        done=A._GENERIC_DONE.fullmatch(line.strip())
        if (done and done.group(3) in heading and A.re.search(r'完成|做完',heading) and (not done.group(2) or done.group(2) in heading)
                and (not A.re.search(r'今天|今晚',line) or A.exact_day(complete_on)) and len(lines)-len(drops)>1):
            drops.add(i);continue
        for j,other in enumerate(lines):
            if (j!=i and j not in drops and A._restated_in(line,other) and (not A._restated_in(other,line) or j<i)
                    and keys[j]<=set().union(*(keys[k] for k in range(len(lines)) if k!=j))):
                drops.add(i);break
    return [line for i,line in enumerate(lines) if i not in drops]


def old_legacy_lines(c, item_id, plan):  # 50b4e4e
    target=c.execute('SELECT plan FROM agent_items WHERE id=?',(str(plan.get('school_duplicate_of') or ''),)).fetchone()
    entries=[e for e in (json.loads(target['plan'] or '{}').get('school_folded') or []) if isinstance(e,dict) and e.get('item_id')==item_id] if target else []
    return [l.strip() for l in family_agent._school_folded_lines({'school_folded':[dict(change=e.get('change'),originals=[
        dict(ref=o.get('ref'),text=o.get('text'),time=o.get('time')) for o in e.get('originals') or [] if isinstance(o,dict)]) for e in entries]}) if l.strip()]


def old_holders(tasks, task, named, a):  # 50b4e4e's holder scan inside _older_restatement
    return [t for t in tasks.values() if t.get('child_ids')==task['child_ids'] and (t is task or not t.get('closed')) and A.subject_key(t.get('agenda'))==A.subject_key(a)
            and named<=family_agent._school_named_objects(str(t.get('title') or '')+'\n'+str(t.get('body') or ''))]


def resumes_under(fn, *args):
    """(result, generator resumes driven directly by fn's own frame): the per-pair union's generator in the old scan."""
    code, n = fn.__code__, [0]
    def prof(frame, event, arg):
        if event == 'call' and frame.f_code.co_name == '<genexpr>' and frame.f_back is not None and frame.f_back.f_code is code: n[0] += 1
    sys.setprofile(prof)
    try: out = fn(*args)
    finally: sys.setprofile(None)
    return out, n[0]


STEMS = '甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥'


def adversarial(k):
    """k//2 lines with a shared step and their own unique step, then k-k//2 copies of the shared step alone."""
    big = ['带跳绳，圈出' + STEMS[i % 22] + STEMS[i // 22 % 22] + '格' for i in range(k // 2)]
    return big + ['带跳绳'] * (k - k // 2), big


class SpecificRepeatsTests(unittest.TestCase):
    def test_documented_truths(self):
        self.assertEqual(A._specific_repeats(['带跳绳', '带跳绳'], '体育'), ['带跳绳'])  # of two equal ones the first stays
        self.assertEqual(A._specific_repeats(['带跳绳', '带跳绳，穿运动鞋'], '体育'), ['带跳绳', '带跳绳，穿运动鞋'])

    def test_adversarial_card_same_lines_and_no_cubic_union(self):
        for k in (20, 60):
            lines, big = adversarial(k)
            new, new_resumes = resumes_under(A._specific_repeats, lines, '体育')
            old, old_resumes = resumes_under(old_specific_repeats, lines, '体育')
            self.assertEqual(new, big + ['带跳绳'])  # frozen: every unique line and the first shared line stay
            self.assertEqual(new, old)
            self.assertLessEqual(new_resumes, 2 * k)  # no per-pair union generator any more
            self.assertGreater(old_resumes, k * k)  # the 50b4e4e scan rebuilt a union of the other lines per pair

    def test_generated_cards_match_the_old_scan(self):
        pool = ['带跳绳', '穿运动鞋', '请家长签字', '周五交给数学老师', '不用家长签字', '做完放进英语夹里，明天带来', '完成后放进英语夹，明早带来',
                '带跳绳，穿运动鞋', '第3页第1—4题', '第3页第1—3题', '家长签字后，周五交给数学老师', '完成今天英语《每日练习》']
        for seed in range(300):
            lines = [pool[(seed * 7 + i * (seed % 5 + 1)) % len(pool)] for i in range(seed % 9 + 1)]
            for complete_on in ('', '2026-11-04'):
                self.assertEqual(A._specific_repeats(lines, '英语：完成《每日练习》', complete_on), old_specific_repeats(lines, '英语：完成《每日练习》', complete_on), lines)


def legacy_db(n):
    c = sqlite3.connect(':memory:'); c.row_factory = sqlite3.Row
    c.execute('CREATE TABLE agent_items(id TEXT PRIMARY KEY, plan TEXT)')
    folded = [dict(item_id='AGENT-L%d' % i, change='same', originals=[dict(ref='message:fiction:%d' % i, text='虚构提醒%d：带《星河练习》到校。' % i,
                                                                            time='2026-11-04T16:00:00+08:00')]) for i in range(n)]
    folded += [dict(item_id='AGENT-L3', change='same', originals=[dict(ref='message:fiction:x', text='虚构补充：周五交给数学老师。', time='2026-11-04T17:00:00+08:00')]),
               'not-a-dict', dict(item_id=['unhashable'], change='same')]
    c.execute('INSERT INTO agent_items VALUES (?,?)', ('AGENT-T', json.dumps({'school_folded': folded}, ensure_ascii=False)))
    return c


class LegacyFoldTests(unittest.TestCase):
    def test_one_target_read_per_call_same_lines_and_fresh_next_call(self):
        n = 300; c = legacy_db(n); sql = []; c.set_trace_callback(sql.append)
        rows = ['AGENT-L%d' % i for i in range(n)] + ['AGENT-NONE']
        plan = dict(school_duplicate_of='AGENT-T'); targets = {}
        new = [A._legacy_folded_lines(c, r, plan, targets) for r in rows]
        self.assertEqual(sum('SELECT plan FROM agent_items' in s for s in sql), 1)
        sql.clear(); old = [old_legacy_lines(c, r, plan) for r in rows]
        self.assertEqual(sum('SELECT plan FROM agent_items' in s for s in sql), len(rows))
        self.assertEqual(new, old)
        self.assertTrue(any('虚构提醒3' in l for l in new[3]) and any('周五交给数学老师' in l for l in new[3]))  # both entries, saved order
        self.assertLess(min(i for i, l in enumerate(new[3]) if '虚构提醒3' in l), min(i for i, l in enumerate(new[3]) if '周五交给数学老师' in l))
        self.assertFalse(any('虚构提醒3' in l for l in new[9])); self.assertEqual(new[-1], [])
        self.assertEqual(A._legacy_folded_lines(c, 'AGENT-L1', dict(school_duplicate_of='AGENT-MISSING'), {}), [])
        # A correction after this read: the next call (its own new targets) reads it at once.
        saved = json.loads(c.execute("SELECT plan FROM agent_items WHERE id='AGENT-T'").fetchone()['plan'])
        saved['school_folded'][7]['originals'][0]['text'] = '虚构更正：周五交给英语老师。'
        c.execute("UPDATE agent_items SET plan=? WHERE id='AGENT-T'", (json.dumps(saved, ensure_ascii=False),))
        fresh = A._legacy_folded_lines(c, 'AGENT-L7', plan, {})
        self.assertTrue(any('英语老师' in l for l in fresh)); self.assertEqual(fresh, old_legacy_lines(c, 'AGENT-L7', plan))


def holder_tasks(t):
    names = ['星河练习', '晨读单', '纸鹤体能卡', '溪边']
    tasks = {}
    for i in range(t):
        word = names[i % 4] if i % 5 else '独有%s%s' % (STEMS[i % 22], STEMS[i // 22 % 22])
        tasks['T%d' % i] = dict(task_id='T%d' % i, kind='task', child_ids=['child-1' if i % 3 else 'child-2'], closed=(i % 7 == 0),
                                agenda=dict(subject_state='known', subjects=['数学' if i % 2 else '语文']), title='完成《%s》' % word, body='今晚完成，周五交。')
    return tasks


class HolderIndexTests(unittest.TestCase):
    def test_same_holders_and_ambiguity_with_each_task_read_once(self):
        tasks = holder_tasks(240); seen = []; real = family_agent._school_named_objects
        def count(text): seen.append(1); return real(text)
        verdicts = []
        with mock.patch.object(family_agent, '_school_named_objects', count):
            index = A._Holders(tasks)
            for task in tasks.values():
                named = real(task['title'])
                got = index.of(task, named, task['agenda']); verdicts.append(len(got) == 1 and got[0] is task)
            new_reads = len(seen); seen.clear()
            for task, verdict in zip(tasks.values(), verdicts):
                old = old_holders(tasks, task, real(task['title']), task['agenda'])
                self.assertEqual(verdict, len(old) == 1 and old[0] is task)
                self.assertEqual(index.of(task, real(task['title']), task['agenda']), old[:2])
            old_reads = len(seen)
        self.assertLessEqual(new_reads, len(tasks))
        # The old scan read every same-child, same-subject open task (or itself) again for every notice.
        self.assertEqual(old_reads, sum(1 for q in tasks.values() for t in tasks.values()
                                        if t['child_ids'] == q['child_ids'] and (t is q or not t['closed']) and t['agenda'] == q['agenda']))
        self.assertGreater(old_reads, 20 * new_reads)
        unique = [v for t, v in zip(tasks.values(), verdicts) if t['title'].startswith('完成《独有')]
        shared = [v for t, v in zip(tasks.values(), verdicts) if not t['title'].startswith('完成《独有')]
        self.assertTrue(all(unique)); self.assertFalse(any(shared))  # frozen: a shared object is ambiguous and refused

    def test_empty_named_and_closed_competitor(self):
        a = dict(subject_state='known', subjects=['数学'])
        own = dict(child_ids=['child-1'], closed=True, agenda=a, title='完成《星河练习》', body='')
        done = dict(child_ids=['child-1'], closed=True, agenda=a, title='完成《星河练习》', body='')
        tasks = dict(own=own, done=done)
        self.assertEqual(A._Holders(tasks).of(own, frozenset(), a), [own])
        self.assertEqual(old_holders(tasks, own, frozenset(), a), [own])
        tasks['open'] = dict(child_ids=['child-1'], closed=False, agenda=a, title='完成《星河练习》', body='')
        self.assertEqual(len(A._Holders(tasks).of(own, family_agent._school_named_objects('《星河练习》'), a)), 2)


@contextlib.contextmanager
def no_side_effects(app):
    def fail(*a, **k): raise AssertionError('model, collection, print or network path was called')
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(subprocess, 'Popen', fail))
        stack.enter_context(mock.patch.object(socket.socket, 'connect', fail))
        # The read-only print projection is not under test: its fictional boundary is an empty config and job list.
        stack.enter_context(mock.patch.object(app, 'printer_config', lambda: {}))
        stack.enter_context(mock.patch.object(app, 'print_store', lambda: mock.Mock(list_jobs=lambda: [])))
        yield


class AppReadReuseTests(unittest.TestCase):
    pass


for _name, _value in vars(whole_day.Phase8WholeDayStoreTests).items():
    if not _name.startswith(('test', '__')): setattr(AppReadReuseTests, _name, _value)


def _app_read_projects_once(self):
    r = self._f01(); f = r['f']; calls = []; real = A.snapshot
    def spy(*a, **k): calls.append(1); return real(*a, **k)
    with no_side_effects(f.app), mock.patch.object(A, 'snapshot', spy):
        data = f.app.snapshot()
    self.assertEqual(len(calls), 1)  # the day list's projection, reused by the agent cards of this same read
    card = next(x for x in data['agent']['items'] if x['id'] == r['pending'])
    self.assertIn('historical', card)
    fresh = next(x for x in self._app_store(f).snapshot()['items'] if x['id'] == r['pending'])
    self.assertEqual(card.get('historical'), fresh.get('historical'))


def _second_read_proves_again(self, change):
    r = self._f01(); f = r['f']
    with no_side_effects(f.app):
        self.assertIn('historical', next(x for x in f.app.snapshot()['agent']['items'] if x['id'] == r['pending']))
    with f.store._db() as c:
        row = c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (f.source['id'], 'h-m04')).fetchone()
        payload = json.loads(row['payload']); change(payload)
        c.execute('UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?', (json.dumps(payload), f.source['id'], 'h-m04'))
    with no_side_effects(f.app):
        data = f.app.snapshot()
    self.assertNotIn('historical', next(x for x in data['agent']['items'] if x['id'] == r['pending']))
    self.assertNotIn(r['pending'], (data['today_calendar'].get('historical') or {}))


AppReadReuseTests.test_app_read_projects_once = _app_read_projects_once
AppReadReuseTests.test_second_read_after_time_lost_proves_again = lambda self: _second_read_proves_again(self, lambda p: p.update(time=''))
AppReadReuseTests.test_second_read_after_recipient_changed_proves_again = lambda self: _second_read_proves_again(
    self, lambda p: p.update(text=whole_day.Phase8WholeDayStoreTests.RECIPIENT_NOTICE.format('英语老师')))


def old_restatement_covered(said, basis, facts=''):  # e62f674's _restatement_covered, verbatim but for the module prefix
    F=family_agent;re=A.re;flat=re.sub(r'\s+','',basis)
    own=re.sub(r'\s+','',F._school_relation_body(said)[0])
    if not flat or not F._school_named_objects(said)<=F._school_named_objects(basis):return False
    if not set(F._school_counts(own))<=set(F._school_counts(basis)):return False
    if any(n.group().lstrip('第') not in flat for n in re.finditer(A._RESTATE_COUNT,own)):return False
    if re.search(F._SCHOOL_SIGN,said) and not re.search(F._SCHOOL_SIGN,basis):return False
    if not A._signers_covered(A._sign_actors(said),A._sign_actors(basis)):return False
    if not A._recipients_covered(A._handover_recipients(said),A._handover_recipients(basis)):return False
    required,excused,_=F._school_polarity_parts(basis)
    deferred=bool(re.search(F._SCHOOL_SCOPE_DEFERRED,basis))
    def scoped(value):return re.sub(F._SCHOOL_SCOPE_DEFERRED,'范围待定',value) if deferred else value
    kept=A._RESTATE_STRIP.sub('',''.join(scoped(x) for x in required));spared=[A._RESTATE_STRIP.sub('',x) for x in excused]
    body=F._school_relation_body(said)[0];text=F._school_literal_excuses_dropped(body,facts) if facts else body
    if F._school_polarity_flipped(text,facts or basis):return False
    if F._school_units_differ(text,facts or basis):return False
    own=re.sub(r'\s+','',text)
    def rest(clause):
        if facts:
            clause=re.sub('各(?=('+A._RESTATE_COUNT+'))',lambda m:'' if re.search('各[^，,。；;！!？?\n]{0,2}?'+re.escape(m[1]),flat) else m[0],clause)
        words=A._RESTATE_STRIP.sub('',scoped(clause))
        return A._RESTATE_STILL.sub('',words) if facts else words
    def covered(clause):
        words=rest(clause)
        if not words or deferred and not re.sub(F._SCHOOL_LATER_WORD,'',words):return True
        return any(words in x for x in spared) if F._school_polarity_parts(clause)[1] else words in kept
    return all(covered(clause) for clause in re.split(r'[，,。；;！!？?\n：:、]',own))


VERBS = ['朗读课文', '背诵古诗', '听写生字', '口算练习', '抄写词语', '预习新课', '复习旧课', '订正错题', '阅读短文', '练习书写', '整理笔记', '完成小练笔']
MANNERS = ['认真完成', '字迹工整', '不会的圈出来', '做完自己检查', '注意坐姿', '先读后写', '边读边想', '不懂的问家长']


def restate_items(n):  # n object-less open items of one fictional child and subject: 854edd8's competitor pool
    return ['语文：%s\n今晚%s，%s，明早检查。' % (VERBS[i % 12], VERBS[i % 12], MANNERS[i // 12 % 8]) for i in range(n)]


NOTICES = ['提醒：今晚朗读课文，认真完成，明早检查。', '再提醒一次：今晚背诵古诗，字迹工整，明早检查。', '提醒：今晚朗读课文，请家长签字，明早检查。',
           '提醒：今晚朗读课文两遍，明早检查。', '提醒：今晚不用朗读课文，明早检查。', '提醒：家长今晚朗读课文，明早检查。', '提醒：后天朗读课文。',
           '提醒：今晚朗读课文，明早交给数学老师。', '提醒：今晚完成，明早检查。', '不用背诵。今晚听写生字，明早检查。']


class RestatementReadTests(unittest.TestCase):
    """One projection call reads each notice's and each item's own words once for the object-less competitor proofs
    (854edd8's restates); every pair is still proven in full, with e62f674's proof (copied above) as the oracle."""

    def counted(self):
        counts = dict(units=0, body=0, parts=0); stack = contextlib.ExitStack()
        for key, name in (('units', '_school_units'), ('body', '_school_relation_body'), ('parts', '_school_polarity_parts')):
            def spy(*a, _real=getattr(family_agent, name), _key=key, **k): counts[_key] += 1; return _real(*a, **k)
            stack.enter_context(mock.patch.object(family_agent, name, spy))
        return counts, stack

    def test_each_words_read_once_per_call_with_the_same_verdicts(self):
        items = restate_items(48); counts, stack = self.counted()
        with stack:
            index = A._Holders({})
            new = [[A._restatement_covered(s, w, w, index.parse) for w in items] for s in NOTICES]
            reused = dict(counts); counts.update(units=0, body=0, parts=0)
            old = [[old_restatement_covered(s, w, w) for w in items] for s in NOTICES]
            fresh = dict(counts)
        self.assertEqual(new, old)
        pairs = len(items) * len(NOTICES)
        self.assertLessEqual(reused['body'], len(NOTICES))  # each notice's relation body once per call, never per pair
        self.assertLessEqual(reused['units'], len(items) + 2 * len(NOTICES))  # each item's and each notice's units once
        self.assertGreaterEqual(fresh['body'], pairs)  # e62f674 read the notice again for every pair
        self.assertGreater(fresh['units'], 4 * reused['units'])
        self.assertGreater(fresh['parts'], 4 * reused['parts'])
        # Frozen truths: the restated item is proven; a signer, a count and a recipient the items never state prove nothing;
        # a generic notice restates several items, so the unique-holder rule still refuses it.
        self.assertTrue(new[0][0])
        for guarded in (2, 3, 7): self.assertFalse(any(new[guarded]), NOTICES[guarded])
        self.assertGreater(sum(new[8]), 1)

    def test_changed_words_are_read_again_and_each_call_reads_its_own(self):
        items = restate_items(2); index = A._Holders({})
        self.assertTrue(A._restatement_covered(NOTICES[0], items[0], items[0], index.parse))
        changed = items[0].replace('认真完成', '请家长签字')  # the same task's words changed within this call
        self.assertFalse(A._restatement_covered(NOTICES[0], changed, changed, index.parse))
        self.assertFalse(old_restatement_covered(NOTICES[0], changed, changed))
        self.assertTrue(A._restatement_covered(NOTICES[0], items[0], items[0], index.parse))
        self.assertIsNot(A._Holders({}).parsed, A._Holders({}).parsed)  # never shared across calls


    def test_retained_readings_are_one_sided_and_grow_with_distinct_words(self):
        # _school_literal_excuses_dropped(body, facts) is one pair's own reading: it still runs for every pair that reaches it,
        # exactly as e62f674 runs it, and is never retained; each retained reading is one side's own words, so the call's
        # readings grow with distinct words (N + K), never with pairs (N x K).
        real = family_agent._school_literal_excuses_dropped; calls = [0]
        def spy(*a, **k): calls[0] += 1; return real(*a, **k)
        items = restate_items(48)
        with mock.patch.object(family_agent, '_school_literal_excuses_dropped', spy):
            index = A._Holders({})
            new = [[A._restatement_covered(s, w, w, index.parse) for w in items] for s in NOTICES]; pair_calls = calls[0]; calls[0] = 0
            old = [[old_restatement_covered(s, w, w) for w in items] for s in NOTICES]; old_calls = calls[0]
            half = A._Holders({}); [A._restatement_covered(s, w, w, half.parse) for s in NOTICES for w in items[:24]]
            doubled = A._Holders({}); [A._restatement_covered(s, w, w, doubled.parse) for s in NOTICES for w in items + items]
        self.assertEqual(new, old)
        self.assertEqual(pair_calls, old_calls)  # every needed pair still reads its own literal excuses, as e62f674 did
        self.assertGreaterEqual(pair_calls, 7 * len(items))  # >= 336 pairs: a pair memo would have kept every one of them
        for key in index.parsed:
            self.assertNotIn(key[0], (spy, real))
            self.assertEqual(sum(isinstance(x, str) for x in key[1:]), 1, key)  # one side's own words, never a (body, facts) pair
        self.assertEqual(set(doubled.parsed), set(index.parsed))  # repeated words keep no further reading
        self.assertLessEqual(len(index.parsed), 6 * len(set(items)) + 20 * len(set(NOTICES)))
        self.assertLessEqual(len(index.parsed) - len(half.parsed), 6 * 24 + 4 * len(NOTICES))  # 24 more items: their own readings
        self.assertLess(len(index.parsed) + pair_calls, len(index.parsed) * 2 + pair_calls)
        self.assertLess(len(index.parsed), len(half.parsed) + pair_calls // 2)  # growth stays below the added pairs


if __name__ == '__main__':
    unittest.main()

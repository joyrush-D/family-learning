"""AC03 日期和跨天 (R12/R15): the teacher's own completion day, its handback and the family's own plan keep separate roles.

Wholly fictional children and records; no family record, collector, device or model. The journey writes only through the
real app HTTP server and Store (/api/study/item, /api/task/focus, /api/task) and reads through GET /api/day, /api/calendar,
/api/state and /api/study, which must write nothing. Moving only the family plan later never hides an explicit teacher
completion day that has come: still open, the row is listed on that day (今天) and after it (已过期限), ahead of work merely
due later, on every day the shared calendar keeps it. No handback is invented; a known handback, a closed, wished,
unpublished or other child's row, an invalid completion day and a pure family plan keep what they had.
Run: python3 test_teacher_completion_day.py
"""
import copy
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import app
import family_agenda as agenda


C1, C2 = 'child-1', 'child-2'
NAMES = {C1: '示例甲', C2: '示例乙'}
RECORD, COMPLETE, NEXT, DUE, PLAN, HANDBACK = '2026-11-03', '2026-11-04', '2026-11-05', '2026-11-06', '2026-11-07', '2026-11-08'
DAYS = (RECORD, COMPLETE, NEXT, DUE, PLAN, HANDBACK)
ARRANGED = '只修改家庭计划。'
UNKNOWN = '日期未写明，不猜'
# key: (title, the words as recorded, their goal, teacher complete_on, teacher handback_on, the family plan moved to)
ORAL = {
    'moved': ('数学：虚构口算单', '老师口头安排：11月4日完成口算单，自查答案后请家长在第2页签字。', '自查答案后，请家长在第2页签字。',
              COMPLETE, '', PLAN),
    'past_only': ('数学：虚构练习卡', '老师口头安排：11月4日完成练习卡第1面。', '完成练习卡第1面。', COMPLETE, '', ''),
    'handback': ('数学：虚构计算单', '老师口头安排：11月4日完成计算单，11月8日交回，请家长签字。', '完成计算单，请家长签字。',
                 COMPLETE, HANDBACK, PLAN),
    'due_later': ('数学：虚构应用题', '老师口头安排：应用题第3题11月6日交回。', '应用题第3题。', '', DUE, ''),
    'family_only': ('数学：虚构估算单', '老师口头安排：估算单做完并签字，没说哪一天。', '估算单做完并签字。', '', '', PLAN),
    'closed': ('数学：虚构抄写单', '老师口头安排：11月4日完成抄写单。', '完成抄写单。', COMPLETE, '', ''),
}


def listed(view, key='groups'):
    return {r['task_id'] or r['id']: r for g in view[key] for r in g['items']}


def facts(row):
    return {f['role']: (f['value'], f['known']) for f in row['facts']}


class TeacherCompletionDayHttpTests(unittest.TestCase):
    """One child's oral items saved, replanned and closed through the real HTTP server, then every day read back."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='synthetic-teacher-completion-'); self.addCleanup(temporary.cleanup)
        root = Path(temporary.name); private = root / 'private'; private.mkdir()
        (root / '家庭运行规则.md').write_text('| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n| child-2 | 示例乙 | 女 | 13岁 | 初一 |\n')
        for scope in (patch.multiple(app, ROOT=root, DATA=private, DB=private / 'family.sqlite3'),
                      patch.dict(app.os.environ, {'FAMILY_HOST': 'family.example.invalid', 'FAMILY_USER': 'parent@example.invalid'})):
            scope.start(); self.addCleanup(scope.stop)
        model = patch.object(app.family_llm, '_chat_json', side_effect=AssertionError('saving or reading a day calls no model'))
        self.model = model.start(); self.addCleanup(model.stop)
        server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(thread.join); self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        self.port = server.server_port

    def call(self, path, body=None):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            if body is None: connection.request('GET', path)
            else: connection.request('POST', path, json.dumps(body), {'X-Family-Token': app.TOKEN, 'Content-Type': 'application/json'})
            reply = connection.getresponse(); result = json.loads(reply.read())
            self.assertEqual(reply.status, 200, (path, result))
            return result
        finally:
            connection.close()

    def dump(self):
        with app.connect() as db: return '\n'.join(db.iterdump())

    def test_a_later_family_plan_keeps_each_teacher_day_listed_in_its_role_and_rank_as_the_calendar_keeps_it(self):
        ids, originals = {}, {}
        for key, (title, words, goal, complete, handback, _plan) in ORAL.items():
            saved = self.call('/api/study/item', dict(child_id=C1, day=RECORD, title=title, subject='数学', request_key='synthetic-tcd-record-' + key,
                                                      report=dict(text=words, goal=goal, attachments=[], complete_on=complete, handback_on=handback)))
            item = next(i for i in saved['items'] if i['title'] == title)
            ids[key], originals[item['id']] = item['id'], item['report']
            self.assertEqual((item['report']['text'], item['report']['complete_on'], item['report']['handback_on']), (words, complete, handback))
        state = self.call('/api/state')
        for key, (*_, plan) in ORAL.items():
            if not plan: continue
            task = next(t for t in state['tasks'] if t['id'] == ids[key])
            moved = self.call('/api/task/focus', dict(id=ids[key], version=task['focus']['version'], request_key='synthetic-tcd-plan-' + key,
                                                      mode='next', scheduled_on=plan, next_action=ARRANGED))
            self.assertEqual(moved['task']['agenda']['scheduled_on'], plan)
        done = self.call('/api/task', dict(id=ids['closed'], status='已完成', note='虚构家长已核对完成。'))
        closed_on = done['task']['update']['updated'][:10]
        self.assertGreater(closed_on, HANDBACK)

        # Only the family plan moved: every teacher day, the words and the unknown handback stay as saved.
        state = self.call('/api/state')
        for key, (_t, _w, _g, complete, handback, plan) in ORAL.items():
            a = next(t for t in state['tasks'] if t['id'] == ids[key])['agenda']
            self.assertEqual((a['complete_on'], a['due_on'], a['scheduled_on']), (complete, handback, plan or RECORD), key)
        self.assertEqual({i['id']: i['report'] for i in self.call(f'/api/study?child_id={C1}&day={RECORD}')['items']}, originals)

        saved_state = self.dump()
        views = {day: self.call(f'/api/day?child_id={C1}&day={day}') for day in DAYS + (closed_on,)}
        calendar = self.call(f'/api/calendar?start={RECORD}&end={HANDBACK}')
        other = self.call(f'/api/day?child_id={C2}&day={NEXT}')
        self.assertEqual(self.dump(), saved_state, 'reading the days writes nothing')
        self.assertEqual(self.model.call_count, 0)
        mine = {ident: key for key, ident in ids.items()}

        def roles(day, key='groups'):
            return {mine[i]: r['when'] for i, r in listed(views[day], key).items() if i in mine}

        # Each day's open list, by role: the reached completion day keeps the moved row (今天, then 已过期限 until the family's
        # own day, 今天 again, then 已过期限); the past-only completion is 已过期限, never 之前安排; the pure family plan waits for
        # its own day and is 之前安排 after it; the closed row never joins the open list.
        self.assertEqual({day: roles(day) for day in DAYS}, {
            RECORD: dict(past_only='today', handback='later', due_later='today'),
            COMPLETE: dict(moved='today', past_only='today', handback='today', due_later='later'),
            NEXT: dict(moved='overdue', past_only='overdue', handback='overdue', due_later='later'),
            DUE: dict(moved='overdue', past_only='overdue', handback='overdue', due_later='today'),
            PLAN: dict(moved='today', past_only='overdue', handback='today', due_later='overdue', family_only='today'),
            HANDBACK: dict(moved='overdue', past_only='overdue', handback='today', due_later='overdue', family_only='earlier')})
        for day in DAYS:
            self.assertEqual(views[day]['undated'], [], day)
            self.assertEqual({key: r['today'] for key, r in ((mine[i], r) for i, r in listed(views[day]).items())},
                             {key: role == 'today' for key, role in roles(day).items()}, day)
        # The same item on the shared calendar: listed on every day the calendar keeps it, from its completion day on.
        for key in ('moved', 'past_only'):
            for day in DAYS:
                shown = any(r.get('task_id') == ids[key] and r['day'] == day for r in calendar['agenda'])
                self.assertEqual(ids[key] in listed(views[day]), shown, (key, day))

        # The school's words and days and the family's arrangement stay separate facts on every listed day; no handback.
        for day in (COMPLETE, NEXT, PLAN, HANDBACK):
            row = listed(views[day])[ids['moved']]
            self.assertEqual(facts(row), dict(complete=(COMPLETE, True), due=(UNKNOWN, False), scheduled=(PLAN, True)), day)
            self.assertEqual((row['origin'], row['lines'], row['plan_lines']), ('oral', [ORAL['moved'][2]], [ARRANGED]), day)
        self.assertEqual(facts(listed(views[NEXT])[ids['handback']]),
                         dict(complete=(COMPLETE, True), due=(HANDBACK, True), scheduled=(PLAN, True)), 'the independent handback keeps its own day')

        # The day group lists open work past its completion day ahead of work merely due later; the counts say the same.
        group, = views[NEXT]['groups']
        self.assertEqual(group['subject'], '数学')
        self.assertEqual([r['when'] for r in group['items']], ['overdue', 'overdue', 'overdue', 'later'])
        self.assertEqual(group['items'][-1]['task_id'], ids['due_later'])
        counts = views[NEXT]['counts']
        self.assertEqual((counts['open'], counts['overdue'], counts['later'], counts['today'], counts['closed']), (4, 3, 1, 0, 0))
        week = {w['day']: w['overdue'] for w in views[NEXT]['week']}
        self.assertEqual({day: week[day] for day in DAYS}, {RECORD: 0, COMPLETE: 0, NEXT: 3, DUE: 3, PLAN: 2, HANDBACK: 3})

        # Closed: only in its own list, on its own days, with the role it always had; another child sees none of these.
        self.assertEqual({day: roles(day, 'closed') for day in DAYS + (closed_on,)},
                         {RECORD: dict(closed='today'), COMPLETE: dict(closed='today'), NEXT: {}, DUE: {}, PLAN: {}, HANDBACK: {},
                          closed_on: dict(closed='earlier')})
        self.assertNotIn(ids['closed'], listed(views[closed_on]))
        seen = {r['task_id'] for key in ('groups', 'closed', 'undated') for g in other[key] for r in g['items']} | {u['task_id'] for u in other['upcoming']}
        self.assertFalse(seen & set(ids.values()))


def school_row(ident, subject, child=C1, **dates):
    a = dict(published_on='2026-11-02', published_at='2026-11-02T18:00:00+08:00', due_on='', due_kind='', scheduled_on='', complete_on='',
             submit_on='', subjects=[subject], subject_state='known', category='homework', box='inbox')
    a.update(dates)
    return dict(id=ident, task_id=ident, kind='task', child_ids=[child], title=subject + '：虚构作业' + ident, agenda=a, status='待跟进',
                closed=False, closed_on='', body='虚构要求' + ident + '。')


def view(inbox, day):
    tasks = [dict(id=x['task_id'], child=NAMES[x['child_ids'][0]], title=x['title'], action=x['body'], school_origin=True) for x in inbox if x['task_id']]
    return agenda.day_view(inbox, tasks, [], dict(id=C1, name=NAMES[C1]), day, day, 'synthetic-wrong')


class TeacherCompletionDayRoleTests(unittest.TestCase):
    """The same shared projection on saved school agendas (read only): only an explicit valid completion day moves a row."""

    def test_a_past_only_school_completion_is_overdue_ahead_of_later_work_in_each_day_group(self):
        inbox = [school_row('CN-LATER', '语文', due_on=DUE, due_kind='handback'),
                 school_row('CN-PAST', '语文', complete_on=COMPLETE),
                 school_row('MA-FAMILY', '数学', scheduled_on=RECORD),
                 school_row('MA-LATER', '数学', due_on=PLAN, due_kind='deadline'),
                 school_row('MA-PAST', '数学', complete_on=COMPLETE, scheduled_on=RECORD)]
        saved = copy.deepcopy(inbox)
        on = view(inbox, NEXT)
        self.assertEqual([(g['subject'], [(r['task_id'], r['when']) for r in g['items']]) for g in on['groups']],
                         [('语文', [('CN-PAST', 'overdue'), ('CN-LATER', 'later')]),
                          ('数学', [('MA-PAST', 'overdue'), ('MA-LATER', 'later'), ('MA-FAMILY', 'earlier')])])
        self.assertEqual({k: on['counts'][k] for k in ('open', 'overdue', 'later', 'earlier', 'today')}, dict(open=5, overdue=2, later=2, earlier=1, today=0))
        rows = listed(on)
        self.assertEqual(facts(rows['CN-PAST']), dict(published=('2026-11-02 18:00', True), complete=(COMPLETE, True), due=(UNKNOWN, False)))
        self.assertEqual(facts(rows['MA-PAST'])['scheduled'], (RECORD, True))
        self.assertEqual([agenda._day_rank(x, NEXT) for x in inbox], [(2, DUE), (1, COMPLETE), (3, RECORD), (2, PLAN), (1, COMPLETE)])
        # On the completion day itself both are that day's work.
        self.assertEqual({i: r['when'] for i, r in listed(view(inbox, COMPLETE)).items()},
                         {'CN-PAST': 'today', 'CN-LATER': 'later', 'MA-FAMILY': 'earlier', 'MA-LATER': 'later', 'MA-PAST': 'today'})
        self.assertEqual(inbox, saved, 'no saved date changes')

    def test_only_a_valid_reached_completion_day_lists_a_later_planned_row_and_every_guard_keeps_its_own(self):
        inbox = [school_row('EN-MOVED', '英语', complete_on=COMPLETE, scheduled_on=PLAN),
                 school_row('EN-FAMILY', '英语', scheduled_on=PLAN),
                 school_row('EN-AHEAD', '英语', complete_on=DUE, scheduled_on=PLAN),
                 school_row('EN-INVALID', '英语', complete_on='2026-02-30', scheduled_on=PLAN),
                 school_row('EN-HANDBACK', '英语', complete_on=COMPLETE, due_on=HANDBACK, due_kind='handback', scheduled_on=PLAN),
                 school_row('EN-WISH', '英语', complete_on=COMPLETE, scheduled_on=PLAN, box='wish'),
                 school_row('EN-UNPUBLISHED', '英语', complete_on=COMPLETE, scheduled_on=PLAN, published_on=DUE, published_at=''),
                 dict(school_row('EN-CLOSED', '英语', complete_on=COMPLETE), closed=True, status='已完成', closed_on=DUE),
                 school_row('EN-OTHER', '英语', child=C2, complete_on=COMPLETE, scheduled_on=PLAN),
                 dict(school_row('EN-EVENT', '英语', complete_on=COMPLETE, scheduled_on=PLAN), kind='event', task_id='')]
        saved = copy.deepcopy(inbox)
        views = {day: view(inbox, day) for day in DAYS}
        self.assertEqual({day: {i: r['when'] for i, r in listed(views[day]).items()} for day in DAYS}, {
            RECORD: {'EN-HANDBACK': 'later'},
            COMPLETE: {'EN-MOVED': 'today', 'EN-HANDBACK': 'today'},
            NEXT: {'EN-MOVED': 'overdue', 'EN-HANDBACK': 'overdue'},
            DUE: {'EN-MOVED': 'overdue', 'EN-AHEAD': 'today', 'EN-HANDBACK': 'overdue', 'EN-UNPUBLISHED': 'overdue'},
            PLAN: dict.fromkeys(('EN-MOVED', 'EN-FAMILY', 'EN-AHEAD', 'EN-INVALID', 'EN-HANDBACK', 'EN-UNPUBLISHED'), 'today'),
            HANDBACK: {'EN-MOVED': 'overdue', 'EN-FAMILY': 'earlier', 'EN-AHEAD': 'overdue', 'EN-INVALID': 'earlier', 'EN-HANDBACK': 'today',
                       'EN-UNPUBLISHED': 'overdue'}})
        self.assertEqual({day: {i: r['when'] for i, r in listed(views[day], 'closed').items()} for day in DAYS},
                         {RECORD: {}, COMPLETE: {'EN-CLOSED': 'today'}, NEXT: {}, DUE: {'EN-CLOSED': 'earlier'}, PLAN: {}, HANDBACK: {}})
        closed = inbox[7]['agenda']
        self.assertEqual((agenda.day_role(closed, DUE, True), agenda.day_role(closed, DUE)), ('earlier', 'overdue'), 'only open work turns overdue')
        moved = listed(views[NEXT])['EN-MOVED']
        self.assertEqual(facts(moved), dict(published=('2026-11-02 18:00', True), complete=(COMPLETE, True), due=(UNKNOWN, False), scheduled=(PLAN, True)))
        self.assertEqual((moved['today'], [r['task_id'] for g in views[NEXT]['groups'] for r in g['items']]), (False, ['EN-MOVED', 'EN-HANDBACK']))
        self.assertEqual((agenda._day_rank(inbox[0], NEXT), agenda._day_rank(inbox[4], NEXT), agenda._day_rank(inbox[0], PLAN)),
                         ((1, COMPLETE), (1, COMPLETE), (0, PLAN)))
        self.assertEqual(agenda.day_role(inbox[3]['agenda'], NEXT), 'later', 'an invalid completion day gives no role')
        self.assertEqual(inbox, saved, 'no saved date changes')


if __name__ == '__main__':
    unittest.main()

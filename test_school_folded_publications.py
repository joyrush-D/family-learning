"""FICTIONAL-CASE through the ordinary Store: both originals arrive by normal ingest under the child's bound source from one
stable teacher, each read by the school reader (controlled reply, no model) as a learning brief. A later notice (202, 20:30)
folded into the still-pending card (201, 17:00) is one of that card's own publications - its own ref, source, sender and
sending time - on the snapshot and the day view, now and after a fresh reload, marked a later notice not adopted; after the
parent accepts the card it stays so on the task, read as its whole original only (never the task's evidence or scope).
The first notice, its 17:00, day and category stay; reads write nothing."""
import contextlib
import datetime as dt
import hashlib
import unittest
from unittest.mock import patch

import family_agent as agent
import family_agenda
import family_review
import test_agent as fixtures
from test_agent import school_proposal

TEACHER = dict(sender='虚构英语老师', sender_id='fic-en-teacher')
FIRST = dict(id='201', time='2026-11-10T17:00:00+08:00', kind='text', text='英语：背诵Unit 3课文，11月12日交录音。', unread=False, **TEACHER)
LATER = dict(id='202', time='2026-11-10T20:30:00+08:00', kind='text', text='提醒：英语Unit 3课文背诵，11月12日交录音。', unread=False, **TEACHER)


def walk(value):
    if isinstance(value, dict):
        yield value
        for v in value.values(): yield from walk(v)
    elif isinstance(value, list):
        for v in value: yield from walk(v)


class FoldedPublicationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AgentTests(methodName='runTest'); self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.app, self.store, self.source = self.fixture.app, self.fixture.store, self.fixture.source
        self.now = dt.datetime(2026, 11, 10, 21, tzinfo=agent.TZ)
        self.ref1, self.ref2 = ('message:%s:%s' % (self.source['id'], n) for n in ('201', '202'))
        self.ingest(FIRST, '10')
        item = self.select(FIRST, self.ref1, '背诵Unit 3课文，11月12日交录音')
        self.store._save('fic-job-201', 'fic-201', [item], self.now, [(self.source['id'], '201')])
        with self.app.connect() as c: self.card = c.execute("SELECT id FROM agent_items WHERE state='pending'").fetchone()['id']
        self.before = self.views(self.app)

    def ingest(self, message, expected):
        # The ordinary collector submission: the source binding row and the saved message are the store's own.
        self.store.ingest(dict(source_id=self.source['id'], expected_cursor=expected, cursor=message['id'], checked_at=self.now.isoformat(),
                               last_message_time=message['time'], error='', messages=[dict(message)]))

    def select(self, message, ref, quote, targets=()):
        evidence = [dict(message, ref=ref, publisher=agent._publisher(self.source['id'], message), content_incomplete=False)]
        raw = dict(proposals=[school_proposal(title_quote=quote, focus='school', due='2026-11-12', evidence=[dict(ref=ref)], learning_subject='英语',
                                              task_title='英语：背诵Unit 3课文', task_goal='背诵Unit 3课文，11月12日交录音。', task_state='ready',
                                              task_reason='虚构原文明确。', task_change='new', task_target_id='', task_purpose='learning')])
        with patch.object(agent.family_llm, '_chat_json', return_value=raw):
            items = agent._select('school', evidence, school_goals=[], school_tasks=list(targets), as_of=self.now.date().isoformat())
        self.assertEqual(len(items), 1); item = items[0]; item.update(child_id='child-1', kind='school')
        self.assertEqual(item['plan']['school_task']['purpose'], 'learning')
        if item['plan'].get('school_learning'): item['plan']['school_messages'] = [dict(source_id=self.source['id'], message_id=message['id'])]
        return item

    def fold(self, ref=None, own=None):
        self.ingest(LATER, '201')
        targets = agent.school_targets(self.app, self.store, 'child-1', evidence=[LATER['text']])
        item = self.select(LATER, self.ref2, 'Unit 3课文背诵，11月12日交录音', targets)
        # The batch's own link to the still-pending card (as _process writes it): shown on that card, never accepted by it.
        item['plan']['school_pending_of'] = dict(item_id=self.card, change='same')
        if item['plan']['school_task'].get('state') == 'ready': item['plan']['school_task']['state'] = 'review'
        if ref: item['evidence'] = [dict(e, ref=ref) for e in item['evidence']]
        with patch.object(agent, '_school_folded_own', return_value=own) if own is not None else contextlib.nullcontext():
            self.store._save('fic-job-202', 'fic-202', [item], self.now, [(self.source['id'], '202')])
        with self.app.connect() as c:
            rows = [dict(r) for r in c.execute("SELECT id,state,evidence FROM agent_items")]
        self.assertEqual([(r['id'], r['state']) for r in rows], [(self.card, 'pending')], 'one card: the later notice folded, no second card')
        self.assertNotIn(ref or self.ref2, rows[0]['evidence'], 'the card cites only its first notice')

    def digest(self, app):
        with app.connect() as c:
            dump = [tuple(r) for r in c.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name")]
            for table in ('agent_items', 'agent_messages', 'agent_sources', 'manual_tasks'):
                dump += [tuple(r) for r in c.execute('SELECT * FROM %s ORDER BY rowid' % table)]
        return hashlib.sha256(repr(dump).encode()).hexdigest()

    def views(self, app):
        snap = family_agenda.snapshot(app, '2026-11-01', '2026-11-30')
        day = app.day_view('child-1', '2026-11-12')
        s = [x for x in walk(snap) if x.get('id') == self.card and isinstance(x.get('agenda'), dict)]
        d = [x for x in walk(day) if x.get('id') == self.card and 'publications' in x and 'follow_ups' in x]
        self.assertTrue(s and d, 'the pending card is on the snapshot and the day view')
        return dict(snapshot=s[0], day=d[0])

    def check(self, want_time, want_follow_time):
        for app, label in ((self.app, 'current'), (family_review.load_app(self.fixture.root, self.fixture.data), 'reopened')):
            before = self.digest(app); seen = self.views(app); self.assertEqual(self.digest(app), before, label + ': reading writes nothing')
            for view, pubs in (('snapshot', seen['snapshot']['agenda']['publications']), ('day', seen['day']['publications'])):
                tag = label + '/' + view
                self.assertEqual(pubs[0]['ref'], self.ref1, tag); self.assertFalse(pubs[0].get('pending'), tag)
                self.assertEqual((pubs[0]['sender'], pubs[0]['time'][:16]), ('虚构英语老师', '2026-11-10T17:00'), tag + ': first notice kept')
                own = [p for p in pubs if p['ref'] == self.ref2]
                if want_time is None:
                    self.assertEqual(own, [], tag + ': an unprovable original adds no source'); continue
                self.assertEqual(len(own), 1, tag)
                self.assertEqual((own[0]['sender'], own[0]['time'][:16], own[0]['source_name']), ('虚构英语老师', want_time, self.source['name']), tag)
                self.assertIs(own[0]['pending'], True, tag); self.assertEqual(own[0]['role'], 'folded_follow_up', tag)
                self.assertIn('未采用', own[0]['label'], tag)
            a, b = seen['snapshot']['agenda'], self.before['snapshot']['agenda']
            for key in ('published_at', 'published_on', 'due_on', 'category'): self.assertEqual(a.get(key), b.get(key), label + ' ' + key)
            self.assertEqual(seen['day']['publisher'], '虚构英语老师', label); self.assertEqual(seen['day']['category'], self.before['day']['category'], label)
            times = [f['time'] for f in seen['day']['follow_ups']]
            self.assertEqual(times, [want_follow_time], label + ': its own time, never 17:00, a banner or midnight')

    def test_new_fold_lists_its_own_publication(self):
        self.fold(); self.check('2026-11-10T20:30', '2026-11-10 20:30')

    def test_old_fold_without_fields_recovers_read_only_and_ignores_its_banner_time(self):
        self.fold(own=dict(time='2026-11-10T21:05:00+08:00', sender=None, publisher=None)); self.check('2026-11-10T20:30', '2026-11-10 20:30')

    def test_old_fold_of_a_missing_original_stays_unknown(self):
        self.fold(ref='message:%s:299' % self.source['id'], own=dict(time='2026-11-10T21:05:00+08:00', sender=None, publisher=None))
        self.check(None, '')

    def test_after_the_parent_accepts_the_reopened_sources_keep_both(self):
        self.fold()
        result = self.store.act(dict(action='accept', id=self.card))
        task = result.get('task_id'); self.assertTrue(task, result)
        with self.app.connect() as c: saved = c.execute('SELECT source FROM manual_tasks WHERE id=?', (task,)).fetchone()['source']
        self.assertIn(self.ref1, saved); self.assertNotIn(self.ref2, saved, 'the later notice is never promoted into the task evidence')
        for app, label in ((self.app, 'current'), (family_review.load_app(self.fixture.root, self.fixture.data), 'reopened')):
            before = self.digest(app)
            snap = family_agenda.snapshot(app, '2026-11-01', '2026-11-30'); day = app.day_view('child-1', '2026-11-12')
            self.assertEqual(self.digest(app), before, label + ': reading writes nothing')
            card = [x for x in walk(snap) if x.get('task_id') == task and isinstance(x.get('agenda'), dict)]
            row = [x for x in walk(day) if x.get('task_id') == task and 'publications' in x]
            self.assertTrue(card and row, label + ': the accepted task is on the snapshot and the day')
            for view, pubs in (('snapshot', card[0]['agenda']['publications']), ('day', row[0]['publications'])):
                tag = label + '/' + view; by = {p['ref']: p for p in pubs}
                self.assertEqual(set(by) >= {self.ref1, self.ref2}, True, (tag, pubs))
                self.assertEqual((by[self.ref1]['time'][:16], by[self.ref2]['sender'], by[self.ref2]['time'][:16], by[self.ref2]['source_name']),
                                 ('2026-11-10T17:00', '虚构英语老师', '2026-11-10T20:30', self.source['name']), tag)
                self.assertFalse(by[self.ref1].get('pending'), tag)
                self.assertIs(by[self.ref2].get('pending'), True, tag + ': still a later notice, not adopted')
                self.assertEqual(by[self.ref2].get('read'), 'source', tag + ': read as its whole original only')
            self.assertEqual({p['ref']: p for p in row[0]['publications']}[self.ref2].get('task_id'), '', label + ': no task scope')
            self.assertEqual(row[0]['publisher'], '虚构英语老师', label)
            self.assertEqual([f['time'] for f in row[0]['follow_ups']], ['2026-11-10 20:30'], label + ': its own time on the accepted card')


if __name__ == '__main__':
    unittest.main()

"""Real AgentStore -> family_agenda.snapshot -> app.day_view (the shared DayView the Mac reads): a real unread placeholder
(hold) waiting for its original is its own child's school material, labelled unread with its valid source ref, even when
its brief already holds a partial goal or a learning purpose. It never becomes the day's work, an open/today count, a
version or a read state; it stays in the school inbox list as material. Fictional data; a model call fails the test."""
import datetime as dt
import json
import unittest
from unittest import mock

import family_agent as agent
import family_agenda
import family_llm

HOLD = dict(state='review', title='', goal='', change='new', target_id='', purpose='unknown', policy=0)


class DayMaterialHoldTests(unittest.TestCase):
    def setUp(self):
        from test_agent import AgentTests  # imported here so its own tests are not collected again
        blocked = mock.patch.object(family_llm, '_chat_json', side_effect=AssertionError('no model call'))
        blocked.start(); self.addCleanup(blocked.stop)
        self.fixture = AgentTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app, self.store, self.source = self.fixture.app, self.fixture.store, self.fixture.source
        self.store.ingest(self.fixture.payload())
        with self.store._db() as c:
            mid = c.execute('SELECT id FROM agent_messages WHERE source_id=? ORDER BY id LIMIT 1', (self.source['id'],)).fetchone()[0]
        self.ref = 'message:%s:%s' % (self.source['id'], mid)

    def item(self, ident, brief, *, child='child-1', title='待整理：学校资料', body=''):
        created = self.fixture.now.isoformat()
        with self.store._db() as c:
            c.execute("""INSERT INTO agent_items(id,job_id,child_id,kind,title,body,evidence,due,care_id,state,
                         created,updated,task_id,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (ident, 'messages:fixture', child, 'school', title, body, json.dumps([dict(ref=self.ref, text='虚构原文')]),
                       '', '', 'pending', created, created, '', json.dumps(dict(school_task=brief))))
        return ident

    def test_unread_holds_are_only_their_own_childs_day_material(self):
        day = dt.date.today().isoformat()
        control = self.item('confirm-card', dict(HOLD, title='数学：完成《每日练习》第26页', goal='完成第26页1—3题。', purpose='learning'),
                            title='数学：完成《每日练习》第26页', body='完成第26页1—3题。')
        before = {c: self.app.day_view(c, day) for c in ('child-1', 'child-2')}
        plain = self.item('hold-plain', HOLD)
        partial = self.item('hold-partial', dict(HOLD, state='ready', title='语文：朗读课文', goal='朗读第3课第1段', purpose='learning',
                                                 policy=agent.SCHOOL_TASK_POLICY,
                                                 material_gap=dict(names=['虚构通知.pdf'], unread=True, reason_code='processing_pending')))
        other = self.item('hold-other', HOLD, child='child-2')
        gaps = self.store.snapshot()['material_gaps_by_child']
        self.assertEqual(({g['id'] for g in gaps.get('child-1', [])}, {g['id'] for g in gaps.get('child-2', [])}),
                         ({plain, partial}, {other}), 'the agent already lists them as each child\'s material gaps')
        snap = family_agenda.snapshot(self.app, day, day)
        listed = {x['id'] for x in snap['inbox']}
        self.assertIn(control, listed, 'a pending confirm card keeps its inbox place')
        self.assertTrue({plain, partial, other} <= listed, 'unread material stays in the school inbox list')
        held = {x['id']: x for x in snap['inbox'] if x.get('school_unread')}
        self.assertEqual([held[i]['child_ids'] for i in (plain, partial, other)], [['child-1'], ['child-1'], ['child-2']])
        self.assertEqual(set(held), {plain, partial, other})
        for x in held.values():
            self.assertTrue(x['school_material'] and x['school_unread'])
            self.assertEqual(x['refs'], [self.ref], 'its own valid original ref is kept')
            self.assertFalse({'relation', 'pending_link'} & set(x), 'an unread hold is no update or version of another card')
        after = {c: self.app.day_view(c, day) for c in ('child-1', 'child-2')}

        def material(v): return {i['id']: i for g in v['materials'] for i in g['items']}

        def lists(v): return ({k: n for k, n in v['counts'].items() if k != 'material'},
                              sorted(r['id'] for key in ('groups', 'undated') for g in v[key] for r in g['items']),
                              sorted(u['id'] for u in v['upcoming']))
        for child, mine, theirs in (('child-1', {plain, partial}, {other}), ('child-2', {other}, {plain, partial})):
            new = material(after[child])
            self.assertEqual(set(new) - set(material(before[child])), mine, child + ' reaches exactly its own unread holds')
            self.assertFalse(set(new) & theirs, 'never the other child\'s')
            self.assertEqual(after[child]['counts']['material'], before[child]['counts']['material'] + len(mine))
            self.assertEqual(lists(after[child]), lists(before[child]), 'no open/today/undated/upcoming count or task row grows')
            for ident in mine:
                self.assertEqual((new[ident]['unread'], new[ident]['refs']), (True, [self.ref]))
                self.assertEqual(new[ident]['title'], '待整理：学校资料', 'its own placeholder title, never rewritten as read work')


if __name__ == '__main__':
    unittest.main()

"""Real AgentStore -> family_agenda.snapshot (the actual _Inbox) -> app.day_view (the shared DayView the Mac reads): a
real unread placeholder (hold) waiting for its original is its own child's school material, explicitly unread with its own
reason, partial known words and only its own child's source refs, even when its brief already holds a partial goal or a
learning purpose and even when a parent kept it. It never becomes the day's work, an open/today/undated count, a version
or a read state, its unknown date stays unknown, and it stays in the school inbox list as material. A source id holding a
colon (qq:10002) stays whole; an unknown or another child's source is never named. Fictional data; a model call fails."""
import datetime as dt
import json
import unittest
from unittest import mock

import family_agent as agent
import family_agenda
import family_llm

HOLD = dict(state='review', title='', goal='', change='new', target_id='', purpose='unknown', policy=0)
REASON = '附件第二页尚未读到，完整题目范围仍未知。'


class DayMaterialHoldTests(unittest.TestCase):
    def setUp(self):
        from test_agent import AgentTests  # imported here so its own tests are not collected again
        blocked = mock.patch.object(family_llm, '_chat_json', side_effect=AssertionError('no model call'))
        blocked.start(); self.addCleanup(blocked.stop)
        self.fixture = AgentTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.app, self.store, self.source = self.fixture.app, self.fixture.store, self.fixture.source
        # child-1 reads its original group and a QQ group whose stable id holds a colon; child-2 has its own group.
        sources = [self.source, dict(self.source, id='qq:10002', platform='qq', name='虚构QQ班群'),
                   dict(self.source, id='synthetic-sibling', name='虚构另一孩子班群', child_id='child-2')]
        (self.fixture.data / 'agent.json').write_text(json.dumps(dict(enabled=True, sources=sources)))
        payload = self.fixture.payload()
        payload['messages'][0]['text'] = '[文件] 虚构通知.pdf'  # no date words: a hold's unknown date must stay unknown
        self.store.ingest(payload)
        with self.store._db() as c:
            mid, raw = c.execute('SELECT id,payload FROM agent_messages WHERE source_id=? ORDER BY id LIMIT 1', (self.source['id'],)).fetchone()
            for sid, ident in (('qq:10002', 'hold-partial'), ('synthetic-sibling', 'hold-other')):
                c.execute('INSERT INTO agent_messages(source_id,id,payload,processed) VALUES(?,?,?,1)',
                          (sid, ident, json.dumps(dict(json.loads(raw), id=ident))))
        self.ref = 'message:%s:%s' % (self.source['id'], mid)
        self.qq, self.sibling, self.ghost = 'message:qq:10002:hold-partial', 'message:synthetic-sibling:hold-other', 'message:ghost:9:x'

    def item(self, ident, brief, *, child='child-1', title='待整理：学校资料', body='', refs=None, keep=False):
        created = self.fixture.now.isoformat()
        plan = dict(school_task=brief, **({'school_keep': True} if keep else {}))
        with self.store._db() as c:
            c.execute("""INSERT INTO agent_items(id,job_id,child_id,kind,title,body,evidence,due,care_id,state,
                         created,updated,task_id,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (ident, 'messages:fixture', child, 'school', title, body,
                       json.dumps([dict(ref=ref, text='虚构原文') for ref in (refs or [self.ref])]),
                       '', '', 'pending', created, created, '', json.dumps(plan)))
        return ident

    def test_unread_holds_are_only_their_own_childs_day_material(self):
        day = dt.date.today().isoformat()
        control = self.item('confirm-card', dict(HOLD, title='数学：完成《每日练习》第26页', goal='完成第26页1—3题。', purpose='learning'),
                            title='数学：完成《每日练习》第26页', body='完成第26页1—3题。')
        before = {c: self.app.day_view(c, day) for c in ('child-1', 'child-2')}
        learning = dict(HOLD, state='ready', title='语文：朗读课文', goal='朗读第3课第1段', purpose='learning', reason=REASON,
                        policy=agent.SCHOOL_TASK_POLICY, material_gap=dict(names=['虚构通知.pdf'], unread=True, reason_code='processing_pending'))
        plain = self.item('hold-plain', HOLD)
        partial = self.item('hold-partial', learning, refs=[self.qq, self.ghost, self.sibling])
        kept = self.item('hold-kept', learning, keep=True)
        other = self.item('hold-other', HOLD, child='child-2', refs=[self.sibling, self.ref, self.ghost])
        own = {plain: [self.ref], partial: [self.qq], kept: [self.ref], other: [self.sibling]}
        gaps = self.store.snapshot()['material_gaps_by_child']
        g1, g2 = ({g['id']: g for g in gaps.get(c, [])} for c in ('child-1', 'child-2'))
        self.assertEqual((set(g1), set(g2)), ({plain, partial}, {other}), 'the agent already lists them as each child\'s material gaps')
        self.assertEqual((g1[partial]['source_ids'], g1[partial]['refs'], g1[partial]['ref_count']), (['qq:10002'], [self.qq], 1),
                         'a colon source id stays whole; unknown and other-child sources are not named')
        self.assertEqual((g2[other]['source_ids'], g2[other]['refs']), (['synthetic-sibling'], [self.sibling]))
        self.assertEqual(g1[plain]['source_ids'], [self.source['id']])
        self.assertEqual((g1[partial]['reason'], g1[partial]['known']), (REASON, '朗读第3课第1段'))
        snap = family_agenda.snapshot(self.app, day, day)
        self.assertEqual(type(snap['inbox']).__name__, '_Inbox', 'the actual inbox object day_view reads')
        listed = {x['id'] for x in snap['inbox']}
        self.assertIn(control, listed, 'a pending confirm card keeps its inbox place')
        self.assertTrue({plain, partial, kept, other} <= listed, 'unread material stays in the school inbox list')
        held = {x['id']: x for x in snap['inbox'] if x.get('school_unread')}
        self.assertEqual(set(held), {plain, partial, kept, other}, 'a parent\'s keep never makes an unread hold read or an action')
        self.assertEqual([held[i]['child_ids'] for i in (plain, partial, kept, other)], [['child-1'], ['child-1'], ['child-1'], ['child-2']])
        for ident, x in held.items():
            self.assertTrue(x['school_material'] and x['school_unread'])
            self.assertEqual(x['refs'], own[ident], 'only its own child\'s configured source refs, each source id whole')
            self.assertFalse({'relation', 'pending_link'} & set(x), 'an unread hold is no update or version of another card')
            self.assertFalse(x['agenda'].get('due_on'), 'its unknown date stays unknown')
        self.assertEqual((held[partial]['reason'], held[partial]['known'], held[kept]['known']), (REASON, '朗读第3课第1段', '朗读第3课第1段'))
        after = {c: self.app.day_view(c, day) for c in ('child-1', 'child-2')}

        def material(v): return {i['id']: i for g in v['materials'] for i in g['items']}

        def lists(v): return ({k: n for k, n in v['counts'].items() if k != 'material'},
                              sorted(r['id'] for key in ('groups', 'undated') for g in v[key] for r in g['items']),
                              sorted(u['id'] for u in v['upcoming']))
        for child, mine, theirs in (('child-1', {plain, partial, kept}, {other}), ('child-2', {other}, {plain, partial, kept})):
            new = material(after[child])
            self.assertEqual(set(new) - set(material(before[child])), mine, child + ' reaches exactly its own unread holds')
            self.assertFalse(set(new) & theirs, 'never the other child\'s')
            self.assertEqual(after[child]['counts']['material'], before[child]['counts']['material'] + len(mine))
            self.assertEqual(lists(after[child]), lists(before[child]), 'no open/today/undated/upcoming count or task row grows')
            for ident in mine:
                self.assertEqual((new[ident]['unread'], new[ident]['refs']), (True, own[ident]))
                self.assertEqual(new[ident]['title'], '待整理：学校资料', 'its own placeholder title, never rewritten as read work')
        mine1 = material(after['child-1'])
        self.assertEqual((mine1[partial]['reason'], mine1[partial]['known'], mine1[kept]['reason']), (REASON, '朗读第3课第1段', REASON),
                         'the material keeps its own reason and partial known words, not a blank unknown')
        self.assertEqual((mine1[plain]['known'], mine1[plain]['reason']), ('', ''), 'nothing is invented for a blank hold')


if __name__ == '__main__':
    unittest.main()

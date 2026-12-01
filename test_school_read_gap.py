"""Fictional regressions: a school-message batch that never got a model answer is retried, visible and never duplicated.

The selection model can fail without finishing its answer (timeout or a truncated reply). The old job table stopped at
three attempts and left the originals unprocessed forever, so the day list silently lacked them. These tests hold the
whole loop: the permanent gap is written to the source the read-gap view already counts (with source, message ids,
attempt count, cause and the next retry), the next retry runs after the schedule and saves once, a cleared gap
disappears, and a content-level refusal keeps the original three-attempt limit and its next_try='' hand-over.
"""
import datetime as dt
import json
import unittest
from unittest.mock import patch

import family_agent as agent

NOW = dt.datetime(2026, 11, 4, 20, 0, tzinfo=agent.TZ)
TEXT = '今晚朗读《风经过小巷》第2、3自然段各两遍，明早抽听。'


def reply(ref):
    return dict(proposals=[dict(title_quote=TEXT, focus='school', due='', evidence=[dict(ref=ref)],
                                learning_subject='语文', learning_goal_id='', task_title='语文：朗读《风经过小巷》第2、3自然段',
                                task_goal='朗读《风经过小巷》第2、3自然段各两遍。', task_advice='', task_state='ready',
                                task_reason='虚构固定回执：老师明确要求今晚朗读。', task_change='new', task_target_id='',
                                task_purpose='learning', task_submission='')])


BRIEF = dict(title='语文：朗读《风经过小巷》第2、3自然段', goal='朗读《风经过小巷》第2、3自然段各两遍。', advice='', state='ready',
             reason='虚构固定回执。', purpose='learning', submission='', change='new', target_id='',
             learning_subject='语文', learning_goal_id='')


class SchoolReadGapTests(unittest.TestCase):
    """A fictional class group with one unprocessed message; no real model, source or private data."""

    def setUp(self):
        from test_agent import AgentTests
        self.fixture = AgentTests(methodName='runTest')
        self.fixture.setUp()
        self.app = self.fixture.app
        self.store = self.fixture.store
        self.source = self.fixture.source
        self.stamp = '2026-11-04T16:00:00+08:00'
        self.ref = 'message:' + self.source['id'] + ':gap-1'
        self.store.ingest(dict(source_id=self.source['id'], expected_cursor='10', cursor='11', checked_at=self.stamp,
                               last_message_time=self.stamp, error='',
                               messages=[dict(id='gap-1', time=self.stamp, kind='text', sender='语文林老师',
                                              sender_id='fiction-chinese', unread=False, message_order='1', text=TEXT)]))

    def tearDown(self):
        self.fixture.doCleanups()

    def round(self, at, model):
        with patch.object(agent.family_llm, '_chat_json', side_effect=lambda messages, schema, name, **kw: model(name)):
            return agent.run_once(self.app, at)

    def fixed(self, name):
        """One fictional model answer for both the selection and the school refresh."""
        if name == 'family_agent_selection': return reply(self.ref)
        return dict(BRIEF)

    def fails(self, name):
        if name == 'family_agent_selection': raise agent.family_llm.LLMDraftError('虚构模型尚未完成草稿')
        return dict(BRIEF)

    def job(self):
        with self.store._db() as c:
            row = c.execute("SELECT * FROM agent_jobs WHERE id LIKE 'messages:%'").fetchone()
            return dict(row) if row else None

    def source_row(self):
        with self.store._db() as c:
            return dict(c.execute('SELECT * FROM agent_sources WHERE id=?', (self.source['id'],)).fetchone())

    def messages(self):
        with self.store._db() as c:
            return [dict(r) for r in c.execute('SELECT id,processed FROM agent_messages ORDER BY id')]

    def tasks(self):
        with self.store._db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM manual_tasks ORDER BY id')]

    def schools(self):
        with self.store._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM agent_items WHERE kind='school'")]

    def exhaust(self):
        """Three immediate attempts, then the round that records the gap: no model call there."""
        for minutes in (0, 6, 17): self.round(NOW + dt.timedelta(minutes=minutes), self.fails)
        self.round(NOW + dt.timedelta(minutes=18), self.fails)

    def test_three_failures_leave_a_visible_gap_with_its_reason_and_retry_time(self):
        self.exhaust()
        job = self.job()
        retry_at = (NOW + dt.timedelta(minutes=17 + agent.SCHOOL_RETRY_MINUTES[0])).isoformat()
        self.assertEqual((job['attempts'], job['done'], job['next_try'], job['retry_at']), (agent.MAX_ATTEMPTS, 0, '', retry_at))
        self.assertIn('已记为读取缺口', job['error']); self.assertIn(retry_at, job['error'])
        gap = self.source_row()['error']
        self.assertTrue(gap.startswith(agent.SCHOOL_READ_GAP_PREFIX), gap)
        for part in (self.source['id'], 'gap-1', '3 次', '虚构模型尚未完成草稿', retry_at, self.source['name']):
            self.assertIn(part, gap)
        coverage = self.app.school_coverage('child-1')
        listed = [item for item in coverage['school_read_gaps'] if item['name'] == self.source['name']]
        self.assertEqual(len(listed), 1, coverage['school_read_gaps'])
        self.assertEqual((listed[0]['status'], listed[0]['reason']), ('最近读取未成功', gap))
        self.assertEqual([m['processed'] for m in self.messages()], [0])

    def test_the_scheduled_retry_saves_once_and_clears_the_gap(self):
        self.exhaust(); self.round(NOW + dt.timedelta(minutes=19), self.fails)
        self.assertTrue(self.source_row()['error'].startswith(agent.SCHOOL_READ_GAP_PREFIX))
        retry_at = dt.datetime.fromisoformat(self.job()['retry_at'])
        # Before its own retry time the batch is not claimed: no call, no save, the gap stays.
        calls = []
        def counted(name):
            calls.append(name); return self.fixed(name)
        self.round(retry_at - dt.timedelta(minutes=1), counted)
        self.assertEqual(calls, []); self.assertEqual(self.tasks(), [])
        result = self.round(retry_at, counted)
        self.assertEqual(calls.count('family_agent_selection'), 1, calls)
        self.assertEqual([m['processed'] for m in self.messages()], [1])
        self.assertEqual(len(self.tasks()), 1, result)
        self.assertEqual(len(self.schools()), 1)
        # The next round clears the gap and proves the saved batch is never written a second time.
        self.round(retry_at + dt.timedelta(minutes=3), counted)
        self.assertEqual(self.source_row()['error'], '')
        self.assertEqual(self.tasks(), self.tasks())
        self.assertEqual((len(self.tasks()), len(self.schools())), (1, 1))

    def test_the_retry_schedule_backs_off_and_stays_daily_after_five_failures(self):
        key = 'messages:' + agent._hash([self.source['id'], ['gap-1']])[:40]
        value = {'school_learning_policy': 8, 'messages': [
            dict(id='gap-1', time=self.stamp, kind='text', sender='语文林老师', sender_id='fiction-chinese',
                 unread=False, message_order='1', text=TEXT)]}
        at = NOW
        fp = self.store._job(key, value, at, model=True)
        self.assertTrue(fp)
        waits = []
        for attempt in range(1, 7):  # attempts 1-2 keep next_try; 3-6 hold the four scheduled retries
            self.store._fail(key, at, fingerprint=fp, reason=agent.family_llm.LLMDraftError('虚构模型尚未完成草稿'))
            job = self.job()
            if attempt < agent.MAX_ATTEMPTS:
                self.assertEqual(job['retry_at'], '', 'the original five/ten-minute waits keep next_try only')
                at = dt.datetime.fromisoformat(job['next_try']) + dt.timedelta(minutes=1)
            else:
                self.assertEqual(job['next_try'], '', 'once the original limit is spent next_try stays empty')
                waits.append((dt.datetime.fromisoformat(job['retry_at']) - at).total_seconds() / 60)
                at = dt.datetime.fromisoformat(job['retry_at'])
            self.assertTrue(self.store._job(key, value, at, model=True), 'the scheduled retry is claimable, attempt %d' % attempt)
        self.assertEqual(waits, [float(agent.SCHOOL_RETRY_MINUTES[0]), float(agent.SCHOOL_RETRY_MINUTES[1]),
                                 float(agent.SCHOOL_RETRY_MINUTES[2]), float(agent.SCHOOL_RETRY_MINUTES[2])], waits)

    def test_a_content_refusal_keeps_the_three_attempt_limit_and_writes_no_retry(self):
        def refuse(name):
            if name == 'family_agent_selection': raise agent.AgentError('虚构：学校补充要求未归到对应作业')
            return dict(BRIEF)
        for minutes in (0, 6, 17): self.round(NOW + dt.timedelta(minutes=minutes), refuse)
        self.round(NOW + dt.timedelta(minutes=18), refuse)
        job = self.job()
        self.assertEqual((job['attempts'], job['next_try'], job['retry_at']), (agent.MAX_ATTEMPTS, '', ''))
        self.assertIn('自动尝试共3次', job['error']); self.assertNotIn('已记为读取缺口', job['error'])
        gap = self.source_row()['error']
        self.assertTrue(gap.startswith(agent.SCHOOL_READ_GAP_PREFIX), gap)
        self.assertIn('虚构：学校补充要求未归到对应作业', gap); self.assertIn('需人工核对', gap)
        self.assertNotIn('下次自动重试', gap)
        self.assertIsNone(self.store._job('messages:' + agent._hash([self.source['id'], ['gap-1']])[:40],
                                          {'school_learning_policy': 8, 'messages': [
                                              dict(id='gap-1', time=self.stamp, kind='text', sender='语文林老师',
                                                   sender_id='fiction-chinese', unread=False, message_order='1', text=TEXT)]},
                                          NOW + dt.timedelta(days=1), model=True))


class SchoolNoiseIntakeTests(unittest.TestCase):
    """Fictional regressions for the deterministic pre-screen: chat never spends a call or mints a card."""

    def setUp(self):
        from test_agent import AgentTests
        self.fixture = AgentTests(methodName='runTest')
        self.fixture.setUp()
        self.app = self.fixture.app
        self.store = self.fixture.store
        self.source = self.fixture.source
        self.cursor = '10'
        self.at = NOW

    def tearDown(self):
        self.fixture.doCleanups()

    def ingest(self, rows):
        stamp = '2026-11-04T16:00:00+08:00'
        self.store.ingest(dict(source_id=self.source['id'], expected_cursor=self.cursor, cursor=str(int(self.cursor) + 1),
                               checked_at=stamp, last_message_time=stamp, error='',
                               messages=[dict(id=mid, time=stamp, kind='text', sender=sender, sender_id=account,
                                              unread=unread, message_order=str(i + 1), text=text)
                                         for i, (mid, sender, account, text, unread) in enumerate(rows)]))
        self.cursor = str(int(self.cursor) + 1)

    def round(self, model, at=None):
        with patch.object(agent.family_llm, '_chat_json', side_effect=model):
            return agent.run_once(self.app, at or self.at)

    def job(self):
        with self.store._db() as c:
            row = c.execute("SELECT * FROM agent_jobs WHERE id LIKE 'messages:%'").fetchone()
            return dict(row) if row else None

    def items(self):
        with self.store._db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM agent_items WHERE kind='school'")]

    def processed(self):
        with self.store._db() as c:
            return [r['processed'] for r in c.execute('SELECT processed FROM agent_messages ORDER BY id')]

    def test_a_chat_only_batch_is_saved_empty_without_a_model_call(self):
        self.ingest([('n1', '虚构家长', 'found-parent', '[强][强][强]', False),
                     ('n2', '虚构家长', 'found-parent', '收到', False),
                     ('n3', '虚构家长', 'found-parent', '👍', False),
                     ('n4', '虚构语文老师', 'found-teacher', '[已撤回，正文未读取]', False)])
        def model(messages, schema, name, **kw): raise AssertionError('a chat-only batch must not call the model')
        result = self.round(model)
        self.assertEqual((result['processed'], result['failed'], result['created']), (4, 0, 0))
        self.assertEqual(self.items(), [])
        self.assertEqual(self.processed(), [1, 1, 1, 1])
        with self.store._db() as c:
            events = [dict(r) for r in c.execute("SELECT * FROM agent_item_events WHERE kind='prescreen' ORDER BY id")]
        self.assertEqual(len(events), 4)
        self.assertTrue(all(row['note'] and row['item_id'].startswith('message:') for row in events))
        job = self.job()
        self.assertEqual((job['done'], job['attempts'], job['retry_at']), (1, 0, ''))
        for minutes in (3, 9):  # later ticks keep the same empty decision and never ask again
            self.round(model, self.at + dt.timedelta(minutes=minutes))
        self.assertEqual(self.job()['attempts'], 0)

    def test_a_mixed_batch_sends_only_the_teacher_message_to_the_model(self):
        import json as _json
        from test_agent import school_proposal
        teacher = '今晚朗读《风经过小巷》第2、3自然段各两遍，明早抽听。'
        self.ingest([('m1', '虚构语文老师', 'found-teacher', teacher, False),
                     ('m2', '虚构家长', 'found-parent', '[强][强][强]', False)])
        seen = {}
        def model(messages, schema, name, **kw):
            if name != 'family_agent_selection': return dict(BRIEF)
            content = _json.loads(messages[-1]['content'])
            seen['refs'] = [e['ref'] for e in content['evidence']]
            seen['calls'] = seen.get('calls', 0) + 1
            return dict(proposals=[school_proposal(title_quote=teacher, task_title='语文：朗读《风经过小巷》第2、3自然段',
                                                   task_goal='朗读《风经过小巷》第2、3自然段各两遍。', task_state='ready',
                                                   task_purpose='learning', evidence=[dict(ref='message:' + self.source['id'] + ':m1')])])
        result = self.round(model)
        self.assertEqual(seen['calls'], 1)
        self.assertEqual(seen['refs'], ['message:' + self.source['id'] + ':m1'])
        self.assertEqual(len(self.items()), 1, result)
        self.assertEqual(self.processed(), [1, 1])

    def test_placeholders_attachments_and_short_parent_orders_are_not_dropped(self):
        import io, json as _json
        from urllib.parse import quote
        self.ingest([('i1', '虚构家长', 'found-parent', '[图片]', True),
                     ('i2', '虚构家长', 'found-parent', '明天带水彩笔', False),
                     ('i3', '虚构语文老师', 'found-teacher', '收到', False)])
        upload = self.app.save_upload(io.BytesIO(b'fictional'), 9, quote('虚构.txt'))
        self.store.message_attachment(dict(child_id='child-1', source_id=self.source['id'], message_id='i3',
                                           attachment_id=upload['id'], action='attach'), self.app.upload_info)
        class Seen(Exception): pass
        seen = {}
        def model(messages, schema, name, **kw):
            if name != 'family_agent_selection': return dict(BRIEF)
            content = _json.loads(messages[-1]['content'])
            seen['refs'] = {e['ref'] for e in content['evidence']}
            raise Seen()
        with self.assertRaises(Seen): self.round(model)
        # the read picture and the short parent order are evidence; the acknowledged file is a hold pointer,
        # never evidence the model may resolve into an assignment.
        self.assertEqual(seen['refs'], {'message:' + self.source['id'] + ':' + mid for mid in ('i1', 'i2')})
        entry = dict(ref='message:' + self.source['id'] + ':i3', text='收到', kind='text', unread=False,
                     time='2026-11-04T16:00:00+08:00')
        self.assertEqual(agent._school_noise(dict(entry, attachments=[{'name': '虚构.txt', 'mime': 'text/plain'}])), '')
        pointer = agent._school_ack_original(dict(entry, attachments=[{'name': '虚构.txt', 'mime': 'text/plain'}]))
        self.assertTrue(pointer and '待整理' in str(pointer.get('title') or pointer.get('body') or pointer), pointer)

    def test_a_reference_reply_without_a_title_builds_no_row(self):
        from test_agent import school_proposal
        quote = '今天秋游的照片已经发到班级相册，供大家查看。'
        self.ingest([('r1', '虚构语文老师', 'found-teacher', quote, False)])
        ref = 'message:' + self.source['id'] + ':r1'
        def model(messages, schema, name, **kw):
            if name != 'family_agent_selection': return dict(BRIEF)
            return dict(proposals=[school_proposal(title_quote='', task_title='', task_goal='', task_state='reference',
                                                   task_purpose='unknown', evidence=[dict(ref=ref)])])
        result = self.round(model)
        self.assertEqual((len(self.items()), result['processed'], result['failed']), (0, 1, 0))
        self.assertEqual(self.processed(), [1])
        self.assertEqual(self.job()['done'], 1)


class SchoolExpiryTests(unittest.TestCase):
    """Plan §2/§4/§5: stale cards park as `expired` with one event, leave the pending list, and can be restored."""

    def setUp(self):
        from test_agent import AgentTests
        self.fixture = AgentTests(methodName='runTest')
        self.fixture.setUp()
        self.app = self.fixture.app
        self.store = self.fixture.store
        self.source = self.fixture.source

    def tearDown(self):
        self.fixture.doCleanups()

    def item(self, ident, *, tier='confirm', created_hours=49, due='', task_id='', keep=False, folded_hours=None, child=None):
        brief = dict(state='review', title='数学：完成《每日练习》第26页', goal='完成第26页1—3题。',
                     change='new', target_id='', purpose='learning', policy=0)
        if tier == 'ref': brief.update(state='reference')
        if tier == 'hold': brief.update(title='', goal='')
        if tier == 'todo': brief.update(state='ready', policy=agent.SCHOOL_TASK_POLICY, change='new', target_id='')
        if tier == 'same': brief.update(change='same', target_id='AGENT-1')
        plan = dict(school_task=brief)
        if keep: plan['school_keep'] = True
        if folded_hours is not None:
            plan['school_folded'] = [dict(change='same', at=(NOW - dt.timedelta(hours=folded_hours)).isoformat())]
        created = (NOW - dt.timedelta(hours=created_hours)).isoformat()
        with self.store._db() as c:
            c.execute("""INSERT INTO agent_items(id,job_id,child_id,kind,title,body,evidence,due,care_id,state,
                         created,updated,task_id,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (ident, 'messages:fixture', child or self.source['child_id'], 'school',
                       '数学：完成《每日练习》第26页', '完成第26页1—3题。',
                       json.dumps([dict(ref='message:' + self.source['id'] + ':' + ident, text='虚构原文')]),
                       due, '', 'pending', created, created, task_id, json.dumps(plan)))
        return ident

    def state(self, ident):
        with self.store._db() as c:
            return dict(c.execute('SELECT * FROM agent_items WHERE id=?', (ident,)).fetchone())

    def events(self, ident):
        with self.store._db() as c:
            return [dict(r) for r in c.execute('SELECT * FROM agent_item_events WHERE item_id=? ORDER BY id', (ident,))]

    def test_stale_cards_park_while_due_or_kept_ones_stay(self):
        # Exact main 30077a6 parked 'stale' (undated mandatory) and 'hold' by age alone; candidate 987ce12 still parked
        # 'stale-past'/'hold-past' once their own date had passed. An overdue obligation is neither completed nor cancelled
        # by its date: only a reference card is parked by age now, and every required card keeps its own date.
        yesterday = (NOW - dt.timedelta(days=1)).date().isoformat()
        stale = self.item('stale', tier='confirm', created_hours=49)
        stale_past = self.item('stale-past', tier='confirm', created_hours=49, due=yesterday)
        hold_past = self.item('hold-past', tier='hold', created_hours=25, due=yesterday)
        hold_future = self.item('hold-future', tier='hold', created_hours=25, due=(NOW + dt.timedelta(days=4)).date().isoformat())
        due = self.item('due', tier='confirm', created_hours=49, due=(NOW + dt.timedelta(days=1)).date().isoformat())
        ref = self.item('ref', tier='ref', created_hours=25)
        hold = self.item('hold', tier='hold', created_hours=25)
        todo = self.item('todo', tier='todo', created_hours=72)
        linked = self.item('linked', tier='confirm', created_hours=49, task_id='AGENT-1')
        kept = self.item('kept', tier='confirm', created_hours=49, keep=True)
        folded = self.item('folded', tier='confirm', created_hours=60, folded_hours=30)
        agent._expire_school_pending(self.store, NOW)
        self.assertEqual(self.state(ref)['state'], 'expired')
        self.assertEqual([e['note'] for e in self.events(ref)], ['ref'])
        for ident in (stale, stale_past, hold_past, hold, hold_future, due, todo, linked, kept, folded):
            self.assertEqual(self.state(ident)['state'], 'pending', ident)
            self.assertEqual(self.events(ident), [], ident)
        self.assertEqual((self.state(stale_past)['due'], self.state(hold_past)['due']), (yesterday, yesterday), 'the overdue date stays')
        view = self.store.snapshot()
        listed = {row['id'] for row in view['items'] if row['state'] == 'pending'}
        self.assertTrue({stale, stale_past, folded} <= listed, 'required cards stay listed, overdue included')
        self.assertEqual(view['hidden_count'], 3, 'unread holds stay pending and counted while their originals are read')
        self.assertEqual(view['expired_count'], 1)
        self.assertEqual({row['id'] for row in view['expired']}, {ref})
        mine = view['expired_by_child'][self.source['child_id']]
        self.assertEqual(([row['id'] for row in mine['items']], mine['count']), ([ref], 1))
        # 860af9e kept these unread holds pending but only counted them; each child now reaches them as material gaps.
        gaps = {g['id']: g for g in view['material_gaps_by_child'][self.source['child_id']]}
        self.assertEqual(set(gaps), {hold, hold_past, hold_future}, 'unread holds are reachable as material gaps, not tasks')
        self.assertEqual((gaps[hold_past]['due'], gaps[hold]['refs']), (yesterday, ['message:%s:%s' % (self.source['id'], hold)]))
        self.assertEqual(set(view['material_gaps_by_child']), {self.source['child_id']})
        self.assertFalse({hold, hold_past, hold_future} & listed, 'they are not listed as tasks to do')

    def test_restore_returns_a_card_and_keeps_it(self):
        ident = self.item('parked', tier='ref', created_hours=25)
        agent._expire_school_pending(self.store, NOW)
        self.assertEqual(self.store.act(dict(id=ident, action='restore')), {'ok': True, 'state': 'pending'})
        row = self.state(ident)
        self.assertEqual(row['state'], 'pending')
        self.assertTrue(json.loads(row['plan'])['school_keep'])
        self.assertEqual([e['kind'] for e in self.events(ident)], ['expire', 'restore'])
        agent._expire_school_pending(self.store, NOW + dt.timedelta(days=3))
        self.assertEqual(self.state(ident)['state'], 'pending')
        view = self.store.snapshot()
        self.assertIn(ident, {row['id'] for row in view['items'] if row['state'] == 'pending'})
        # Exact main and 987ce12 refused a lost reply's replay of this same restore with 409; it now confirms the result.
        before, events = self.state(ident), self.events(ident)
        self.assertEqual(self.store.act(dict(id=ident, action='restore')), {'ok': True, 'state': 'pending', 'replayed': True})
        self.assertEqual((self.state(ident), self.events(ident)), (before, events), 'a replay writes no row, event or time')
        with self.store._db() as c:  # a distinct later parent decision on the same card
            self.store._event(c, ident, 'defer', 'parent', 'pending', 'pending', '')
        with self.assertRaises(agent.AgentError) as caught:
            self.store.act(dict(id=ident, action='restore'))
        self.assertEqual(caught.exception.status, 409)
        never = self.item('never-restored', tier='confirm', created_hours=1)
        with self.assertRaises(agent.AgentError):
            self.store.act(dict(id=never, action='restore'))
        self.assertEqual(self.events(never), [])

    def test_hidden_cards_are_counted_and_can_be_restored_after_they_expire(self):
        # Exact main 30077a6 answered restore with ok/pending and then showed the card in neither the pending list nor the
        # archive. A hold parked by an earlier version (old-expired fixture) and a parked reference are visible again.
        past = (NOW - dt.timedelta(days=1)).date().isoformat()
        hold = self.item('hidden-hold', tier='hold', created_hours=25, due=past)
        with self.store._db() as c:
            c.execute("UPDATE agent_items SET state='expired',updated=? WHERE id=?", ((NOW - dt.timedelta(hours=2)).isoformat(), hold))
            self.store._event(c, hold, 'expire', 'system', 'pending', 'expired', 'hold')
        undated = self.item('hidden-undated', tier='hold', created_hours=25)
        ref = self.item('hidden-ref', tier='ref', created_hours=25)
        fresh = self.item('hidden-fresh', tier='hold', created_hours=1)
        folded_now = self.item('folded-now', tier='confirm', created_hours=72, folded_hours=0.02)
        view = self.store.snapshot()
        self.assertEqual(view['hidden_count'], 3, 'pending hold/ref cards stay counted while hidden')
        self.assertEqual({row['id'] for row in view['items']} & {hold, undated, ref, fresh}, set())
        agent._expire_school_pending(self.store, NOW)
        view = self.store.snapshot()
        self.assertEqual({row['id'] for row in view['expired']}, {hold, ref})
        self.assertEqual(view['hidden_count'], 2, 'the undated and the fresh hold stay pending, hidden and counted')
        self.assertEqual(self.state(folded_now)['state'], 'pending', 'a just-folded card is not expired by age alone')
        for ident in (hold, ref):
            self.assertEqual(self.store.act(dict(id=ident, action='restore'))['state'], 'pending')
        view = self.store.snapshot()
        listed = {row['id']: row for row in view['items']}
        self.assertEqual(set(listed) & {hold, ref}, {hold, ref}, 'a restored card is visible again')
        self.assertTrue(all(listed[i]['state'] == 'pending' and not listed[i]['task_id'] for i in (hold, ref)),
                        'restoring never turns a card into an accepted task')
        self.assertEqual({row['id'] for row in view['expired']} & {hold, ref}, set())
        self.assertEqual(view['hidden_count'], 2)
        self.assertEqual(self.state(hold)['due'], past, 'the original date is kept')

    def test_cleanup_never_reparks_a_kept_card_or_a_required_overdue_one(self):
        import family_cleanup_pending as cleanup
        # 987ce12: a parent-restored reference still hit R2, and an overdue required card hit R4 by age.
        kept_ref = self.item('kept-ref', tier='ref', created_hours=25, keep=True)
        overdue = self.item('overdue', tier='confirm', created_hours=49, due=(NOW - dt.timedelta(days=1)).date().isoformat())
        with self.store._db() as c:
            for ident, rule in ((kept_ref, 'R0'), (overdue, '')):
                row = c.execute('SELECT * FROM agent_items WHERE id=?', (ident,)).fetchone()
                self.assertEqual(cleanup._decide(c, row, json.loads(row['plan']), NOW, set())[0], rule, ident)

    def test_archive_reaches_every_parked_card_page_by_page(self):
        # Exact main 30077a6 returned only the newest 50 of 52; 987ce12 paged them but mixed both children's cards.
        mine_id = self.source['child_id']; other_id = 'child-2' if mine_id != 'child-2' else 'child-1'
        one = {self.item('parked-%02d' % i, tier='ref', created_hours=25) for i in range(52)}
        two = {self.item('other-%02d' % i, tier='ref', created_hours=25, child=other_id) for i in range(3)}
        agent._expire_school_pending(self.store, NOW)
        view = self.store.snapshot()
        mine, other = view['expired_by_child'][mine_id], view['expired_by_child'][other_id]
        self.assertEqual((mine['count'], len(mine['items'])), (52, 50))
        self.assertEqual(({row['id'] for row in other['items']}, other['count']), (two, 3))
        page = self.store.expired_page(mine_id, len(mine['items']))
        first, second = {row['id'] for row in mine['items']}, {row['id'] for row in page['expired']}
        self.assertEqual((page['expired_count'], page['child_id']), (52, mine_id))
        self.assertEqual(first & second, set())
        self.assertEqual(first | second, one)
        self.assertEqual(self.store.expired_page(mine_id, 52)['expired'], [])
        self.assertEqual({row['id'] for row in self.store.expired_page(other_id, 0)['expired']}, two)
        for bad in (('', 0), ('nobody', 0), (mine_id, 'x')):
            with self.assertRaises(agent.AgentError):
                self.store.expired_page(*bad)

    def test_the_event_table_and_source_columns_migrate_and_read_only_works(self):
        with self.store._db() as c:
            tables = {row['name'] for row in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            columns = {row['name'] for row in c.execute('PRAGMA table_info(agent_sources)')}
        self.assertIn('agent_item_events', tables)
        self.assertTrue({'error_code', 'fail_count'} <= columns)
        read_only = agent.Store(self.app.connect, self.app.profiles, self.store.data, initialize=False)
        self.assertIsInstance(read_only.snapshot(), dict)



class RegisteredTeacherInstructionTests(unittest.TestCase):
    """A registered coach's one-line instruction goes through the actual run_once to the reader; the model is a fixed mock."""
    def setUp(self):
        from test_agent import AgentTests
        self.fixture = AgentTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_short_registered_teacher_instruction_is_never_dropped_as_chatter(self):
        import family_cleanup_pending
        import family_teachers
        f = self.fixture
        family_teachers.Store(f.app).save_teacher(dict(display_name='虚构林教练', subject='体育', child_ids=['child-1'],
            source_ids=[f.source['id']], request_key='fiction_teacher_regression_1'))
        stamp = f.now.isoformat()
        message = dict(id='uniform-1', time=stamp, kind='text', sender='虚构林教练', sender_id='fiction-coach',
                       unread=False, message_order='1', text='请穿校服。')
        # Exact main 30077a6: prescreen said 'chatter', processed=1, model_calls=0, items=0 -- the instruction vanished.
        self.assertEqual(agent._school_noise(message, teacher=False), '')
        for text in ('收到', '👍'):
            self.assertNotEqual(agent._school_noise(dict(message, text=text)), '', 'a genuine ack/emote is still noise')
        f.store.ingest(dict(source_id=f.source['id'], expected_cursor='10', cursor='11', checked_at=stamp,
                            last_message_time=stamp, error='', messages=[message]))
        ref = 'message:%s:uniform-1' % f.source['id']
        answer = self.answer(ref)
        with patch.object(agent.family_llm, '_chat_json', return_value=answer) as llm:
            agent.run_once(f.app, f.now)
        self.assertGreaterEqual(llm.call_count, 1, 'the instruction reaches the reader')
        self.assertIn('请穿校服', str(llm.call_args_list))
        with f.store._db() as c:
            skipped = c.execute("SELECT COUNT(*) FROM agent_item_events WHERE item_id=? AND kind='prescreen'", (ref,)).fetchone()[0]
            processed = c.execute("SELECT processed FROM agent_messages WHERE id='uniform-1'").fetchone()[0]
            items = [dict(r) for r in c.execute("SELECT id,state FROM agent_items WHERE evidence LIKE ?", ('%uniform-1%',))]
            self.assertEqual(family_cleanup_pending._teacher_names(c), {'虚构林教练'}, 'teachers are read from their data JSON')
        self.assertEqual(skipped, 0)
        with f.store._db() as c:
            self.assertEqual(family_teachers.registered_teacher_names(c, source_id=f.source['id'], child_id='child-1'), {'虚构林教练'})
            self.assertEqual(family_teachers.registered_teacher_names(c, source_id='another-source'), set(), 'source scoped')
            self.assertEqual(family_teachers.registered_teacher_names(c, child_id='child-2'), set(), 'child scoped')
        self.assertEqual(processed, 1)
        self.assertGreaterEqual(len(items), 1, 'the instruction reaches the existing card path')

    @staticmethod
    def answer(ref):
        from test_agent import school_proposal
        return dict(proposals=[school_proposal(title_quote='请穿校服。', evidence=[dict(ref=ref)], task_title='体育：穿校服',
            task_goal='按教练要求穿校服。', task_state='review', task_reason='日期未写。', task_purpose='admin')])

    def test_an_old_chatter_skip_is_read_once_by_the_normal_tick_after_upgrade(self):
        f = self.fixture
        stamp = f.now.isoformat()
        message = dict(id='uniform-old', time=stamp, kind='text', sender='虚构林教练', sender_id='fiction-coach',
                       unread=False, message_order='1', text='请穿校服。')
        f.store.ingest(dict(source_id=f.source['id'], expected_cursor='10', cursor='11', checked_at=stamp,
                            last_message_time=stamp, error='', messages=[message]))
        real = agent._school_noise
        retired = lambda entry, teacher=False: 'chatter' if str(entry.get('text') or '').strip() == '请穿校服。' else real(entry, teacher)
        with patch.object(agent, '_school_noise', side_effect=retired), \
                patch.object(agent.family_llm, '_chat_json', side_effect=AssertionError('model forbidden')) as llm:
            agent.run_once(f.app, f.now)  # what exact main 30077a6 did: skipped as chatter, processed, no model, no card
        ref = 'message:%s:uniform-old' % f.source['id']
        with f.store._db() as c:
            self.assertEqual(c.execute("SELECT processed FROM agent_messages WHERE id='uniform-old'").fetchone()[0], 1)
            self.assertEqual([tuple(r) for r in c.execute('SELECT kind,after,note FROM agent_item_events WHERE item_id=?', (ref,))],
                             [('prescreen', 'skipped', 'chatter')])
            job = dict(c.execute("SELECT id,fingerprint,attempts,done FROM agent_jobs WHERE id LIKE 'messages:%'").fetchone())
            cursor = [tuple(r) for r in c.execute('SELECT * FROM agent_sources')]
        self.assertEqual((llm.call_count, job['done']), (0, 1))
        with patch.object(agent.family_llm, '_chat_json', return_value=self.answer(ref)) as llm:
            for minutes in (1, 60, 1440):
                agent.run_once(f.app, f.now + dt.timedelta(minutes=minutes))
        with f.store._db() as c:
            events = [tuple(r) for r in c.execute('SELECT kind,after,note FROM agent_item_events WHERE item_id=? ORDER BY id', (ref,))]
            items = c.execute('SELECT COUNT(*) FROM agent_items WHERE evidence LIKE ?', ('%uniform-old%',)).fetchone()[0]
            after = dict(c.execute('SELECT id,fingerprint,attempts,done FROM agent_jobs WHERE id=?', (job['id'],)).fetchone())
            processed = c.execute("SELECT processed FROM agent_messages WHERE id='uniform-old'").fetchone()[0]
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_messages WHERE id='uniform-old'").fetchone()[0], 1)
            cursor_after = [tuple(r) for r in c.execute('SELECT * FROM agent_sources')]
        self.assertEqual(llm.call_count, 1, 'read once; later ticks do not read it again')
        self.assertEqual((items, processed), (1, 1), 'one card, no duplicate on later ticks')
        self.assertEqual(events, [('prescreen', 'skipped', 'chatter'), ('prescreen', 'reread', 'retired-chatter')])
        self.assertEqual((after['fingerprint'], after['done']), (job['fingerprint'], 1), 'the same job identity finished it')
        self.assertGreaterEqual(after['attempts'], job['attempts'], 'attempts are never reset')
        self.assertEqual([row[:3] for row in cursor_after], [row[:3] for row in cursor], 'the source row/cursor is untouched')


if __name__ == '__main__':
    unittest.main()

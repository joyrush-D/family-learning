"""Run python3 test_daily_list_whole_day.py. Root's frozen fictional whole day (ROOT-FROZEN-WHOLE-DAY.json, 2026-11-04).

Six teacher messages, frozen before this test, go through the real Store ingest -> run_once -> save -> calendar list with one
fixed, correct fictional selection receipt: six executable school actions, one reference-only message, plus the child's own
oral report through the study store: seven original tasks, five for today and two future classroom/carrying actions. A pass
proves the real save/date/list path with a correct reply, never the product model's own extraction, which stays unmeasured.
Then the math task: its existing feedback -> an explicitly linked wrong record -> diagnosis and new attempts through the real
family_taxonomy calls (fabricated pack, stubbed grader as in test_deeptutor_bridge) -> that same task's saved progress.
"""
import contextlib
import datetime as dt
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

import family_agenda
import family_agent as agent
import family_deeptutor
import family_study
import family_taxonomy as ft
import test_agent as fixtures
import test_daily_list_frozen as frozen

DAY = '2026-11-04'
# The frozen originals, byte for byte (ids, order, senders and send times included).
MESSAGES = (('501', 'fictional-chinese', '虚构语文老师', '语文：今晚朗读《晚照》2遍，请家长签字，明天早读检查。', '16:00'),
            ('502', 'fictional-math', '虚构数学老师', '数学：今晚完成练习册第12页第2至4题，写出计算过程，明天交回。', '16:01'),
            ('503', 'fictional-english', '虚构英语老师', '英语：今晚听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写；明天英语课听写。', '16:02'),
            ('504', 'fictional-english', '虚构英语老师', '英语：明天英语课带《单词听写本》，不用在家练习。', '16:03'),
            ('505', 'fictional-form', '虚构班主任', '班主任通知：今晚请家长在《出游回执》勾选参加或不参加并签名，下周一由孩子交回。', '16:04'),
            ('506', 'fictional-reference', '虚构班主任', '供参考：读物《海边小记》，自愿阅读，不布置作业，不用提交。', '16:05'))
ORAL = '今天数学口头作业：订正课堂练习第5、6题，写出每题错因。'
# The frozen expectations: (anchor, own message, subjects ('综合事务' = no course, filed as 综合), complete_on, due_on, due_kind
# (None = tonight's work whose day may stand as completion or plain deadline), words kept, words never in it).
EXPECTED = (
    ('晚照', '501', ['语文'], DAY, '2026-11-05', 'inspection', ('《晚照》', '2遍', '家长', '签'), ('交回', '听写', '回执')),
    ('练习册第12页', '502', ['数学'], DAY, '2026-11-05', 'handback', ('12', '2', '4', '计算过程'), ('签', '听写', '回执')),
    ('跟读', '503', ['英语'], DAY, None, None, ('Unit 7', '3', '10', '3遍', '不用抄写'), ('听写本', '回执', '交回')),
    ('英语课听写', '503', ['英语'], '', '2026-11-05', 'inspection', ('听写',), ('今晚', '跟读', '回执')),
    ('单词听写本', '504', ['英语'], '', '2026-11-05', 'arranged', ('《单词听写本》', '不用在家练习'), ('跟读', '今晚', '回执')),
    ('出游回执', '505', '综合事务', DAY, '2026-11-09', 'handback', ('出游回执', '家长', '勾选', '参加或不参加', '签名', '孩子', '交回'),
     ('已选择', '确认参加', '报名参加', '晚照', '听写')))
NOTE = '题面：0.2+0.3=?\n学生原答：0.23\n可见订正/正确答案：0.5\n由照片标注生成，家长已核对；这不是掌握程度结论。'
TOPICS = [{'id': 'cnm_t1', 'name': '分数与小数互化', 'chapter': '五下 第4单元'}, {'id': 'cnm_t2', 'name': '小数加法', 'chapter': '五上 第1单元'}]
DEPS = [{'topicId': 'cnm_t2', 'prerequisiteId': 'cnm_t1', 'strength': 'hard'}]
QS = [{'id': 'cnm_t1_q%d' % i, 'topicId': 'cnm_t1', 'type': 'numeric', 'prompt': '1/2写成小数？', 'answer': '0.5'} for i in (1, 2)] + \
     [{'id': 'cnm_t2_q1', 'topicId': 'cnm_t2', 'type': 'numeric', 'prompt': '0.2+0.3=?', 'answer': '0.5'},
      {'id': 'cnm_t2_q2', 'topicId': 'cnm_t2', 'type': 'choice', 'prompt': '0.1+0.1=?', 'choices': [{'key': 'A', 'text': '0.2'}, {'key': 'B', 'text': '0.11'}], 'answer': 'A'}]


# Root's one actual product reply for these frozen originals (2026-10-30, deepseek-v4-1-flash-261017, ACTUAL-SELECTION.json), parsed and
# unchanged; only its fictional source id is mapped to this fixture's. Its 明天英语课听写 summary borrowed the sibling's range.
ACTUAL_REPLY = json.loads('{"proposals": [{"title_quote": "今晚朗读《晚照》2遍，请家长签字，明天早读检查", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:501"}], "task_title": "语文：朗读《晚照》2遍并家长签字", "task_goal": "今晚朗读《晚照》2遍。\\n请家长签字。\\n明天早读检查。", "task_advice": "可先通读一遍熟悉内容，再朗读第二遍；读完后请家长签字。", "learning_subject": "语文", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "已读文字明确要求今晚朗读2遍、家长签字，明天早读检查。", "task_purpose": "learning", "task_submission": "家长在朗读处签字，明天早读接受检查。"}, {"title_quote": "今晚完成练习册第12页第2至4题，写出计算过程，明天交回", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:502"}], "task_title": "数学：练习册第12页第2至4题", "task_goal": "今晚完成练习册第12页第2至4题。\\n须写出计算过程。\\n明天交回。", "task_advice": "可先独立完成，再检查计算过程是否写完整。", "learning_subject": "数学", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "已读文字明确要求完成练习册第12页第2至4题并写出计算过程，明天交回。", "task_purpose": "learning", "task_submission": "明天交回练习册。"}, {"title_quote": "今晚听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写", "focus": "school", "due": "", "evidence": [{"ref": "message:synthetic-group:503"}], "task_title": "英语：跟读Unit 7第3至10个单词", "task_goal": "今晚听音频跟读Unit 7第3至10个单词。\\n每词3遍。\\n不用抄写。", "task_advice": "可先听一遍音频再跟读，每个单词跟读3遍。", "learning_subject": "英语", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "已读文字明确要求听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写。", "task_purpose": "learning", "task_submission": ""}, {"title_quote": "明天英语课听写", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:503"}], "task_title": "英语：明天英语课听写", "task_goal": "明天英语课进行听写。\\n听写范围与今晚跟读的Unit 7第3至10个单词相关。", "task_advice": "可结合今晚跟读内容，听写前再听一遍音频熟悉单词。", "learning_subject": "英语", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "老师明确宣布明天英语课听写，按发送日换算为2026-11-05。", "task_purpose": "learning", "task_submission": ""}, {"title_quote": "明天英语课带《单词听写本》，不用在家练习", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:504"}], "task_title": "英语：明天带《单词听写本》", "task_goal": "明天英语课带《单词听写本》。\\n不用在家练习。", "task_advice": "可今晚把《单词听写本》放进书包，避免明天忘带。", "learning_subject": "", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "已读文字明确要求明天英语课携带《单词听写本》，并说明不用在家练习，属于带物事务。", "task_purpose": "admin", "task_submission": ""}, {"title_quote": "今晚请家长在《出游回执》勾选参加或不参加并签名，下周一由孩子交回", "focus": "school", "due": "2026-11-09", "evidence": [{"ref": "message:synthetic-group:505"}], "task_title": "家长：填写《出游回执》并签名", "task_goal": "今晚请家长在《出游回执》上勾选参加或不参加。\\n家长签名。\\n下周一由孩子交回。", "task_advice": "可今晚勾选并签名后放入孩子书包，提醒孩子下周一交回。", "learning_subject": "", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "已读文字明确要求家长今晚勾选参加或不参加并签名，下周一由孩子交回；按发送日换算交回日为2026-11-09。", "task_purpose": "admin", "task_submission": "下周一由孩子交回《出游回执》。"}, {"title_quote": "供参考：读物《海边小记》，自愿阅读，不布置作业，不用提交", "focus": "school", "due": "", "evidence": [{"ref": "message:synthetic-group:506"}], "task_title": "", "task_goal": "", "task_advice": "", "learning_subject": "", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "reference", "task_reason": "仅为自愿阅读的参考读物，明确不布置作业、不用提交，不生成必做任务。", "task_purpose": "optional", "task_submission": ""}]}')
# Root's second actual reply (ACTUAL-SELECTION-TITLE.json), as returned: 明天英语课听写 now also titles itself from its sibling.
ACTUAL_TITLE_REPLY = json.loads('{"proposals": [{"title_quote": "今晚朗读《晚照》2遍，请家长签字，明天早读检查", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:501"}], "task_title": "语文：朗读《晚照》2遍并家长签字", "task_goal": "今晚朗读《晚照》2遍。\\n请家长签字。\\n明天早读检查。", "task_advice": "可分两遍朗读，中间稍作休息；家长听完后在书上或指定处签字。", "learning_subject": "语文", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "老师明确要求今晚朗读2遍、家长签字，明天早读检查。", "task_purpose": "learning", "task_submission": "家长签字，明天早读接受检查"}, {"title_quote": "今晚完成练习册第12页第2至4题，写出计算过程，明天交回", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:502"}], "task_title": "数学：练习册第12页第2–4题", "task_goal": "今晚完成练习册第12页第2至4题。\\n须写出计算过程。\\n明天交回。", "task_advice": "做完后逐题检查计算过程是否写全，再整理进书包。", "learning_subject": "数学", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "老师明确要求完成练习册指定页题、写出过程并明天交回。", "task_purpose": "learning", "task_submission": "明天交回练习册"}, {"title_quote": "今晚听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写", "focus": "school", "due": "", "evidence": [{"ref": "message:synthetic-group:503"}], "task_title": "英语：跟读Unit 7第3–10个单词", "task_goal": "今晚听音频跟读Unit 7第3至10个单词。\\n每词3遍。\\n不用抄写。", "task_advice": "跟读时可先听一遍再逐词模仿，注意发音。", "learning_subject": "英语", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "老师明确要求今晚听音频跟读指定单词及遍数，并说明不用抄写。", "task_purpose": "learning", "task_submission": ""}, {"title_quote": "明天英语课听写", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:503"}], "task_title": "英语：Unit 7单词听写（明天）", "task_goal": "明天英语课进行听写。\\n范围与今晚跟读的Unit 7第3至10个单词对应。", "task_advice": "可在跟读后请家长抽问几个单词，帮助回忆。", "learning_subject": "英语", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "老师明确宣布明天英语课听写，范围与同条跟读单词对应。", "task_purpose": "learning", "task_submission": ""}, {"title_quote": "明天英语课带《单词听写本》，不用在家练习", "focus": "school", "due": "2026-11-05", "evidence": [{"ref": "message:synthetic-group:504"}], "task_title": "英语：明天带《单词听写本》", "task_goal": "明天英语课带《单词听写本》。\\n不用在家练习。", "task_advice": "今晚把《单词听写本》放进书包，避免明早遗漏。", "learning_subject": "", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "老师明确要求明天英语课携带听写本，并说明不用在家练习，属于带物事务。", "task_purpose": "admin", "task_submission": ""}, {"title_quote": "今晚请家长在《出游回执》勾选参加或不参加并签名，下周一由孩子交回", "focus": "school", "due": "2026-11-09", "evidence": [{"ref": "message:synthetic-group:505"}], "task_title": "交回《出游回执》（勾选并签名）", "task_goal": "今晚请家长在《出游回执》上勾选参加或不参加。\\n家长签名。\\n下周一由孩子交回。", "task_advice": "勾选后请家长确认签名，再放入孩子书包。", "learning_subject": "", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "ready", "task_reason": "班主任明确要求家长勾选参加或不参加并签名，下周一由孩子交回。", "task_purpose": "admin", "task_submission": "下周一由孩子交回《出游回执》"}, {"title_quote": "供参考：读物《海边小记》，自愿阅读，不布置作业，不用提交", "focus": "school", "due": "", "evidence": [{"ref": "message:synthetic-group:506"}], "task_title": "", "task_goal": "", "task_advice": "", "learning_subject": "", "learning_goal_id": "", "task_change": "new", "task_target_id": "", "task_state": "reference", "task_reason": "仅为自愿阅读的参考读物，明确不布置作业、不用提交，不生成任务。", "task_purpose": "optional", "task_submission": ""}]}')


# ROOT-baseline-native-titles.json: 46b8687 saving the second actual reply, before any title guard. The original native path
# already reads 501 and 502 as these headings and goals; the title guard leaves them so.
NATIVE_BASELINE = (('501', '语文：朗读《晚照》2遍', '今晚朗读《晚照》2遍，请家长签字，明天早读检查'),
                   ('502', '数学：完成练习册第12页第2至4题', '今晚完成练习册第12页第2至4题，写出计算过程，明天交回'))
# ROOT-old-saved-on-13d9e09.json: what earlier releases saved for 明天英语课听写 (first reply; second reply under 46b8687).
OLD_GUARDS = ('_school_sibling_free_title', '_school_sibling_free_goal')
OLD_SAVED = ('英语：明天英语课听写', '明天英语课进行听写。\n听写范围与今晚跟读的Unit 7第3至10个单词相关。')
OLD_TITLE_SAVED = ('英语：Unit 7单词听写（明天）', '明天英语课进行听写。')


def proposal(quote, refs, title, goal, subject='', due='', purpose='learning', submission=''):
    return fixtures.school_proposal(title_quote=quote, due=due, evidence=[dict(ref=r) for r in refs], learning_subject=subject,
                                    task_title=title, task_goal=goal, task_state='ready', task_purpose=purpose,
                                    task_submission=submission, task_reason='虚构固定回执，只验校验/保存/展示。')


class WholeDayTests(unittest.TestCase):
    setUp = frozen.DailyListFrozenTests.setUp
    _use_replies = frozen.DailyListFrozenTests._use_replies

    def _ingest(self):
        payload = self.fixture.payload(cursor='506')
        payload['messages'] = [dict(id=i, message_order=i, time=DAY + 'T' + hm + ':00+08:00', kind='text', sender=sender,
                                    sender_id=publisher, text=text, unread=False) for i, publisher, sender, text, hm in MESSAGES]
        self.store.ingest(payload)
        return payload, {i: 'message:' + self.source['id'] + ':' + i for i, *_ in MESSAGES}

    def _replies(self, r):
        """The correct fixed reply: one proposal per executable action and the reference-only 506 kept as reference."""
        return [proposal('今晚朗读《晚照》2遍，请家长签字，明天早读检查', [r['501']], '语文：朗读《晚照》2遍并请家长签字',
                         '今晚朗读《晚照》2遍；读完请家长签字；11月5日早读检查。', '语文', '2026-11-05'),
                proposal('今晚完成练习册第12页第2至4题，写出计算过程，明天交回', [r['502']], '数学：练习册第12页第2至4题',
                         '今晚完成练习册第12页第2至4题，写出计算过程；11月5日交回。', '数学', '2026-11-05', submission='明天交回'),
                proposal('今晚听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写', [r['503']], '英语：跟读Unit 7第3至10个单词',
                         '今晚听音频跟读Unit 7第3至10个单词，每词3遍；不用抄写。', '英语'),
                proposal('明天英语课听写', [r['503']], '英语：明天英语课听写', '11月5日英语课听写。', '英语', '2026-11-05'),
                proposal('明天英语课带《单词听写本》，不用在家练习', [r['504']], '英语：携带单词听写本',
                         '11月5日英语课带《单词听写本》，不用在家练习。', '', '2026-11-05', 'admin'),
                proposal('今晚请家长在《出游回执》勾选参加或不参加并签名，下周一由孩子交回', [r['505']], '出游回执：家长勾选并签名，孩子交回',
                         '今晚家长在《出游回执》勾选参加或不参加并签名；孩子11月9日交回。', '', '2026-11-09', 'admin', '下周一由孩子交回'),
                fixtures.school_proposal(title_quote='供参考：读物《海边小记》，自愿阅读，不布置作业，不用提交', evidence=[dict(ref=r['506'])],
                                         task_state='reference', task_purpose='optional', task_reason='参考读物，不布置作业。')]

    @staticmethod
    def _header_kept(proposals):
        """The same correct reply quoting each original from its own start, its header (英语：、班主任通知：) kept, as Root's
        alternate fixed reply does; a quote not opening its original (503's 明天英语课听写, 506's whole text) is unchanged."""
        texts = {i: text for i, _, _, text, _ in MESSAGES}
        out = []
        for p in proposals:
            text = texts[p['evidence'][0]['ref'].rsplit(':', 1)[-1]]
            header = text[:text.index('：') + 1] if '：' in text[:8] else ''
            out.append(dict(p, title_quote=header + p['title_quote']) if header and text.startswith(header + p['title_quote']) else p)
        return out

    def _list(self):
        snapshot = self.app.calendar_snapshot(DAY, DAY)
        mine = [i for i in snapshot['inbox'] if i['child_ids'] == ['child-1'] and i['kind'] in ('task', 'school')]
        visible = {i['title'] for i in snapshot['agenda'] if i['kind'] in ('task', 'school')}
        return mine, visible

    def _check_school(self, mine, refs):
        """Every school item against the frozen expectations; returns each one's listed agenda by its anchor."""
        school = [i for i in mine if i['agenda'].get('publications')]
        self.assertEqual(len(school), 6)
        listed = {}
        for anchor, ref, subjects, complete, due, kind, keep, never in EXPECTED:
            item, = [i for i in school if anchor in i['title'] + i['body']]
            m, words = item['agenda'], item['title'] + '\n' + item['body']
            self.assertEqual([p['ref'] for p in m['publications']], [refs[ref]], (anchor, 'its own teacher original only'))
            self.assertEqual(m['published_at'][:16], DAY + 'T' + dict((i, hm) for i, _, _, _, hm in MESSAGES)[ref], anchor)
            if subjects == '综合事务': self.assertEqual((m['subjects'], m['subject_state']), ([], 'general'), anchor)
            else: self.assertEqual(m['subjects'], subjects, anchor)
            for word in keep: self.assertIn(word, words, anchor)
            for word in never: self.assertNotIn(word, words, anchor)
            self.assertEqual(m['scheduled_on'], '', (anchor, 'no planned day is invented'))
            if kind is None:
                self.assertNotIn(m.get('due_kind', ''), ('handback', 'inspection', 'arranged'), anchor)
                self.assertIn(complete, (m.get('complete_on', ''), m['due_on'] if m.get('due_kind', '') in ('', 'deadline') else ''), anchor)
            else:
                self.assertEqual((m.get('complete_on', ''), m['due_on'], m.get('due_kind', '')), (complete, due, kind), anchor)
            listed[anchor] = (item['id'], m)
        return listed

    def _oral(self):
        study = family_study.Store(self.app, authorize=lambda c, child_id: None)  # the child's own report
        study._now = lambda: dt.datetime(2026, 11, 4, 20, 30, tzinfo=family_study.TZ)
        return study.save_item(dict(child_id='child-1', day=DAY, request_key='oral-whole-day-request-0001', title='数学：订正课堂练习第5、6题',
                                    subject='数学', report=dict(text=ORAL, goal='订正课堂练习第5、6题，写出每题错因。')))

    def _pack(self):
        pack = self.fixture.root / 'pack'; manifest = {}
        for rel, body in (('data/topics.json', TOPICS), ('data/dependencies.json', DEPS), ('data/questions.json', QS), ('diagnose/engine.js', None)):
            (pack / rel).parent.mkdir(parents=True, exist_ok=True)
            raw = b'/* fabricated test placeholder, not the upstream engine */' if body is None else json.dumps(body, ensure_ascii=False).encode()
            (pack / rel).write_bytes(raw); manifest[rel] = (hashlib.sha256(raw).hexdigest(), len(raw))
        self.stack.enter_context(mock.patch.object(ft, 'MANIFEST', manifest))
        self.stack.enter_context(mock.patch.object(family_deeptutor, 'DEFAULT_PYTHON', self.fixture.root / 'no-runtime' / 'python'))
        ft._PACKS.clear(); ft._VERIFIED.clear()
        return pack

    @staticmethod
    def fake_dt(op, snapshot, **kw):  # the bridge test's stub grader; the real DeepTutor run is Root's
        if op == 'register': return {'snapshot': 'S1'}
        if op == 'grade': return {'snapshot': 'S2', 'replayed': False, 'deeptutor_sha': 'x',
                                  'interaction': {'result': {'is_correct': kw['answer'] == 'A', 'independent': True}}}
        raise AssertionError(op)

    def dump(self):
        with self.app.connect() as c: return '\n'.join(c.iterdump())

    def test_root_frozen_whole_day_seven_tasks_then_math_progress_on_the_same_task(self):
        payload, refs = self._ingest()
        self._use_replies(payload, [dict(proposals=self._replies(refs))])
        result = agent.run_once(self.app, self.now)
        self.assertEqual((result['failed'], result['processed']), (0, 6))
        with self.store._db() as c:
            self.assertEqual([json.loads(r[0]) for r in c.execute('SELECT payload FROM agent_messages ORDER BY rowid')], payload['messages'])
        self._oral(); self._oral()  # the same oral request again (a lost reply) adds nothing; counted below
        mine, visible = self._list()
        self.assertEqual(len(mine), 7, [i['title'] for i in mine])
        self.assertFalse([i for i in mine if '海边小记' in i['title'] + i['body']], '506 is reference only')
        self._check_school(mine, refs)
        oral, = [i for i in mine if '第5、6题' in i['title'] + i['body']]
        self.assertFalse(oral['agenda'].get('publications'), 'the oral addition has no teacher original')
        on_day = sorted(i['title'] for i in mine if DAY in (i['agenda']['due_on'], i['agenda']['scheduled_on'], i['agenda'].get('complete_on', '')) and i['title'] in visible)
        self.assertEqual(len(on_day), 5, on_day)
        future = sorted(i['title'] for i in mine if i['title'] not in on_day)
        self.assertEqual(len(future), 2, future)
        self.assertTrue(any('听写' in t and '听写本' not in t for t in future) and any('听写本' in t for t in future), future)
        tasks = {t['id']: t for t in self.app.tasks()}
        oral_task, = [t for t in tasks.values() if '第5、6题' in t['title']]
        self.assertEqual(oral_task['source'], family_study.CHILD_REPORT_PENDING, 'keeps its 孩子自述 origin')
        self.assertFalse([t for t in tasks.values() if t.get('progress')], 'nothing saved yet: no progress line anywhere')
        replay = agent.run_once(self.app, self.now + dt.timedelta(minutes=7))
        self.assertEqual((replay['failed'], replay['processed'], replay['created']), (0, 0, 0))
        self.assertEqual(self.model.call_count, 1)

        # The math task: existing feedback, a lost reply resent with the same request, an explicit link, then real taxonomy calls.
        math, = [t for t in tasks.values() if t.get('school_origin') and '练习册第12页' in t['title'] + t.get('action', '')]
        photo = self.app.save_upload(io.BytesIO(b'synthetic page'), 14, 'synthetic-page.txt')['id']
        body = dict(task_id=math['id'], child='示例甲', day=DAY, request_key='whole-day-feedback-0001', note='第3题进位错了', attachments=[photo])
        first = self.app.save_task_feedback(body)
        self.assertEqual(first['task']['progress'], dict(feedback=1, wrong=0, wrong_ids=[], clues=0, retries=0, history=0), 'the save returns the new line')
        again = self.app.save_task_feedback(body)
        self.assertEqual((again['record_id'], again['task']['progress']['feedback']), (first['record_id'], 1), 'a lost reply resent adds nothing')
        wrong = self.app.save_record(dict(child='示例甲', day=DAY, category='学习进展', subject='数学', title='数学错题：第3题', note=NOTE, source=ft.WRONG_SOURCE))['record_id']
        other = self.app.save_record(dict(child='示例乙', day=DAY, category='学习进展', subject='数学', title='数学错题：第3题', note=NOTE, source=ft.WRONG_SOURCE))['record_id']
        self.assertEqual(next(t for t in self.app.tasks() if t['id'] == math['id'])['progress']['wrong'], 0, 'same subject and title are never a link')
        linked = self.app.link_record_task(dict(record_id=wrong, child='示例甲', task_id=math['id']))
        self.assertEqual(linked['task']['progress'], dict(feedback=1, wrong=1, wrong_ids=[wrong], clues=0, retries=0, history=0))
        with self.assertRaises(self.app.RecordError): self.app.link_record_task(dict(record_id=other, child='示例乙', task_id=math['id']))
        pack = self._pack()
        call = lambda fn, **obj: fn(self.app, dict(child_id='child-1', record_id=wrong, **obj), pack)
        call(ft.link_record, topic_id='cnm_t2', state='confirmed', request_id='link-request-000001')
        d = call(ft.start, topic_id='cnm_t2', request_id='start-request-00001')['diagnoses'][0]
        call(ft.answer, diagnosis_id=d['id'], seq=1, topic_id='cnm_t2', qid='cnm_t2_q1', kind='answer', answer='0.23', verdict='wrong',
             engine_result='wrong', session={'answers': [{'id': 'cnm_t2', 'qid': 'cnm_t2_q1', 'result': 'wrong', 'text': '0.23'}]}, summary={'finished': False})
        for qid in ('cnm_t2_q2', 'cnm_t1_q2'): call(ft.mark, diagnosis_id=d['id'], action='shown', mode='retry', qid=qid)
        with mock.patch.object(family_deeptutor, 'call', side_effect=self.fake_dt):
            call(ft.retry, diagnosis_id=d['id'], qid='cnm_t2_q2', answer='D', verdict='wrong', request_id='retry-request-ind001')
        with mock.patch.object(family_deeptutor, 'call', side_effect=AssertionError('a parent check calls no grader')):
            call(ft.retry, diagnosis_id=d['id'], qid='cnm_t1_q2', answer='0.5', verdict='manual', request_id='retry-request-man001')
        with self.app.connect() as c:
            self.assertEqual(sorted(r[0] for r in c.execute('SELECT outcome FROM topic_retries')), ['independent_wrong', 'parent_check'])
        before = self.dump()
        progress = next(t for t in self.app.tasks() if t['id'] == math['id'])['progress']
        self.assertEqual(progress, dict(feedback=1, wrong=1, wrong_ids=[wrong], clues=1, retries=1, history=0), 'the parent check is no independent attempt')
        self.assertEqual(self.dump(), before, 'opening the list writes nothing')

        # Reopen: the same seven tasks, the oral report once, progress only on the math task.
        mine, _ = self._list()
        self.assertEqual(len(mine), 7)
        self.assertEqual(len([i for i in mine if '第5、6题' in i['title'] + i['body']]), 1)
        reopened = {t['id']: t for t in self.app.tasks()}
        self.assertEqual([i for i, t in reopened.items() if t.get('progress')], [math['id']])
        self.assertEqual(reopened[math['id']]['progress'], progress)

    def test_root_actual_reply_keeps_each_action_of_one_original_to_its_own_words(self):
        """The actual reply's 明天英语课听写 goal adds 今晚跟读的Unit 7第3至10个单词 as its scope; the teacher gave none. Through the
        real run_once the classroom action stays ready and dated with only its own sentence, its sibling stays complete, the
        model's suggestion stays in advice, the other items and the oral addition are unchanged, and a reopen reads the same."""
        payload, refs = self._ingest()
        reply = [dict(p, evidence=[dict(ref=refs[q['ref'].rsplit(':', 1)[-1]]) for q in p['evidence']]) for p in ACTUAL_REPLY['proposals']]
        self._use_replies(payload, [dict(proposals=reply)])
        result = agent.run_once(self.app, self.now)
        self.assertEqual((result['failed'], result['processed']), (0, 6))
        with self.store._db() as c:
            self.assertEqual([json.loads(r[0]) for r in c.execute('SELECT payload FROM agent_messages ORDER BY rowid')], payload['messages'])
            plans = {r[0]: json.loads(r[1]) for r in c.execute("SELECT title, plan FROM agent_items WHERE kind='school'")}
        self._oral()
        mine, visible = self._list()
        self.assertEqual(len(mine), 7, [i['title'] for i in mine])
        listed = self._check_school(mine, refs)
        bodies = {i['title']: i['body'] for i in mine}
        self.assertEqual(bodies['英语：明天英语课听写'], '明天英语课进行听写。', 'its own action and teacher time; the range stays unknown')
        self.assertEqual(bodies['英语：跟读Unit 7第3至10个单词'], '今晚听音频跟读Unit 7第3至10个单词。\n每词3遍。\n不用抄写。')
        self.assertEqual(plans['英语：明天英语课听写']['school_task']['state'], 'ready', 'no extra parent confirmation')
        self.assertEqual(plans['英语：明天英语课听写']['school_task']['advice'], ACTUAL_REPLY['proposals'][3]['task_advice'], 'advice stays advice')
        # A model reference that names no requirement builds no card (plan §1); the original stays in the message view.
        self.assertEqual(sorted(p['school_task']['state'] for p in plans.values()), ['ready'] * 6, '506 is not a requirement')
        view = self.store.school_messages(dict(child_id='child-1', day=DAY), self.app.upload_info)
        seen = {m['source_id'] + ':' + m['message_id'] for g in view['groups'] for m in g['messages']}
        self.assertIn('synthetic-group:506', seen, 'the reference message itself stays in the message view')
        self.assertTrue(any('听写' in t and '听写本' not in t for t in visible) and len(mine) == 7)
        agent.Store(self.app.connect, self.app.profiles, self.app.DATA, app=self.app)
        replay = agent.run_once(self.app, self.now + dt.timedelta(minutes=7))
        self.assertEqual((replay['failed'], replay['processed'], replay['created']), (0, 0, 0))
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(self._check_school(self._list()[0], refs), listed)

    def _actual(self, reply):
        """One actual reply, only its fictional source ids mapped to this fixture, through the real run_once -> Store, then
        the child's own oral addition through study: the seven tasks the served browser fixture lists."""
        payload, refs = self._ingest()
        self._use_replies(payload, [dict(proposals=[dict(p, evidence=[dict(ref=refs[q['ref'].rsplit(':', 1)[-1]]) for q in p['evidence']])
                                                    for p in reply['proposals']])])
        result = agent.run_once(self.app, self.now)
        self.assertEqual((result['failed'], result['processed']), (0, 6))
        self._oral()
        return payload, refs

    def test_root_actual_title_reply_keeps_title_and_summary_to_their_own_words(self):
        """The second actual reply titles 明天英语课听写 英语：Unit 7单词听写（明天） and scopes its goal by 今晚跟读的Unit 7第3至10个单词;
        the teacher gave it neither. Through the real run_once its title and summary keep only its own words, ready and dated;
        every other title, the read-aloud's range, the advice and the oral addition stay, and a reopen reads the same."""
        payload, refs = self._actual(ACTUAL_TITLE_REPLY)
        with self.store._db() as c:
            plans = {r[0]: json.loads(r[1]) for r in c.execute("SELECT title, plan FROM agent_items WHERE kind='school'")}
        mine, visible = self._list()
        self.assertEqual(len(mine), 7, [i['title'] for i in mine])
        listed = self._check_school(mine, refs)
        items = {i['title']: i for i in mine}
        dictation, = [i for i in mine if '听写' in i['title'] and '听写本' not in i['title']]
        self.assertEqual(dictation['body'], '明天英语课进行听写。', 'its own action and teacher time; the range stays unknown')
        self.assertIn('英语课听写', dictation['title'])
        self.assertLessEqual(len(dictation['title']), 31, 'a short heading')
        for word in ('Unit', '单词', '第3', '10', '跟读', '今晚', '范围'):
            self.assertNotIn(word, dictation['title'] + '\n' + dictation['body'], word)
        by_ref = {i['agenda']['publications'][0]['ref'].rsplit(':', 1)[-1]: i for i in mine if i['agenda'].get('publications')}
        for ref, title, body in NATIVE_BASELINE:
            self.assertEqual((by_ref[ref]['title'], by_ref[ref]['body']), (title, body), (ref, 'the native baseline stays'))
        for title in ('英语：跟读Unit 7第3–10个单词', '英语：明天带《单词听写本》', '交回《出游回执》（勾选并签名）', '数学：订正课堂练习第5、6题'):
            self.assertIn(title, items, 'every other title stays as returned')
        self.assertEqual(items['英语：跟读Unit 7第3–10个单词']['body'], '今晚听音频跟读Unit 7第3至10个单词。\n每词3遍。\n不用抄写。')
        self.assertEqual(plans[dictation['title']]['school_task']['state'], 'ready', 'no extra parent confirmation')
        self.assertEqual(plans[dictation['title']]['school_task']['advice'], ACTUAL_TITLE_REPLY['proposals'][3]['task_advice'], 'advice stays advice')
        # A model reference that names no requirement builds no card (plan §1).
        self.assertEqual(sorted(p['school_task']['state'] for p in plans.values()), ['ready'] * 6, '506 is not a requirement')
        view = self.store.school_messages(dict(child_id='child-1', day=DAY), self.app.upload_info)
        seen = {m['source_id'] + ':' + m['message_id'] for g in view['groups'] for m in g['messages']}
        self.assertIn('synthetic-group:506', seen, 'the reference message itself stays in the message view')
        self.assertIn(dictation['title'], visible, 'the future classroom dictation is listed')
        agent.Store(self.app.connect, self.app.profiles, self.app.DATA, app=self.app)
        replay = agent.run_once(self.app, self.now + dt.timedelta(minutes=7))
        self.assertEqual((replay['failed'], replay['processed'], replay['created']), (0, 0, 0))
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(self._check_school(self._list()[0], refs), listed)

    def _old_saved(self, reply, guards=OLD_GUARDS):
        """An earlier release's saved whole day: the real run_once saves the reply with only the named sibling guards as
        identities, as a release before them did, plus the oral addition; then the real guards are back for every read."""
        with contextlib.ExitStack() as stack:
            for name in guards: stack.enter_context(mock.patch.object(agent, name, lambda quote, text, value, others: value))
            return self._actual(reply)

    def _rows(self):
        with self.app.connect() as c:
            names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            return {n: [tuple(r) for r in c.execute('SELECT * FROM "%s" ORDER BY rowid' % n)] for n in names}

    def _read_old_saved(self, reply, guards, saved=None):
        """Only reading an earlier release's list: the dictation saved with its sibling's range shows its own words, the
        seven tasks, days, originals and ids are the frozen ones, and no row, receipt or original changes; no model call."""
        payload, refs = self._old_saved(reply, guards)
        with self.app.connect() as c:
            row, = [r for r in c.execute("SELECT * FROM agent_items WHERE kind='school'") if json.loads(r['plan']).get('school_date_quote') == '明天英语课听写']
            sibling, = [r for r in c.execute("SELECT * FROM agent_items WHERE kind='school'") if json.loads(r['plan']).get('school_date_quote') == '今晚听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写']
            task = c.execute('SELECT title, action FROM manual_tasks WHERE id=?', (row['task_id'],)).fetchone()
            receipts = {r['id']: json.loads(r['plan']).get('school_selection_receipt') for r in c.execute("SELECT id, plan FROM agent_items")}
            ids = {r[0] for r in c.execute('SELECT id FROM manual_tasks')}
        self.assertEqual((row['state'], tuple(task)), ('accepted', (row['title'], row['body'])), 'the saved task is the item\'s own words')
        if saved: self.assertEqual((row['title'], row['body']), saved, 'the earlier release saved these borrowed words')
        self.assertIn('Unit 7', row['title'] + row['body'], 'the saved words borrow the sibling range')
        rows, calls = self._rows(), self.model.call_count
        mine, visible = self._list()
        self.assertEqual(len(mine), 7, [i['title'] for i in mine])
        self.assertEqual({i['id'] for i in mine}, ids, 'the same saved task ids')
        listed = self._check_school(mine, refs)
        dictation, = [i for i in mine if i['id'] == row['task_id']]
        self.assertEqual((dictation['title'], dictation['body']), ('英语：明天英语课听写', '明天英语课进行听写。'), 'shown by its own words')
        self.assertIn(dictation['title'], visible, 'listed on its own day')
        shown, = [t for t in self.app.tasks() if t['id'] == row['task_id']]
        self.assertEqual((shown['title'], shown['action']), (dictation['title'], dictation['body']), 'the task reader shows the same')
        read, = [i for i in mine if i['id'] == sibling['task_id']]
        self.assertEqual((read['title'], read['body']), (sibling['title'], '今晚听音频跟读Unit 7第3至10个单词。\n每词3遍。\n不用抄写。'), 'the sibling keeps its own words and range')
        self.assertIn('Unit 7第3', read['title'], 'its own range stays in its own title')
        self.assertEqual(self._check_school(self._list()[0], refs), listed, 'a reopen reads the same')
        self.assertEqual(self._rows(), rows, 'reading changed no saved row')
        self.assertEqual(self.model.call_count, calls, 'reading called no model')
        with self.app.connect() as c:
            self.assertEqual({r['id']: json.loads(r['plan']).get('school_selection_receipt') for r in c.execute("SELECT id, plan FROM agent_items")}, receipts)
        return row

    def test_an_old_saved_summary_borrowing_its_siblings_range_reads_its_own_words(self):
        self._read_old_saved(ACTUAL_REPLY, OLD_GUARDS, OLD_SAVED)

    def test_an_old_saved_title_borrowing_its_siblings_range_reads_its_own_words(self):
        self._read_old_saved(ACTUAL_TITLE_REPLY, OLD_GUARDS[:1], OLD_TITLE_SAVED)

    def test_an_old_saved_title_and_summary_both_borrowing_read_their_own_words(self):
        self._read_old_saved(ACTUAL_TITLE_REPLY, OLD_GUARDS)

    def test_a_parents_own_title_and_goal_on_an_old_saved_task_stay_the_parents(self):
        import family_task_focus
        row = self._read_old_saved(ACTUAL_TITLE_REPLY, OLD_GUARDS)
        mine = '英语：Unit 7单词听写（家长改）', '家长更正：明天听写Unit 7第3至10个单词。'
        family_task_focus.save(self.app, dict(id=row['task_id'], request_key='parent-own-fix-0001', version=0, mode='next', next_action='',
                                              waiting_for='', review_on='', title=mine[0], goal=mine[1]))
        shown, = [t for t in self.app.tasks() if t['id'] == row['task_id']]
        self.assertEqual((shown['title'], shown['action']), mine, 'a parent\'s own words are never read again')
        item, = [i for i in self._list()[0] if i['id'] == row['task_id']]
        self.assertEqual((item['title'], item['body']), mine)
        with self.app.connect() as c:
            self.assertEqual(tuple(c.execute('SELECT title, action FROM manual_tasks WHERE id=?', (row['task_id'],)).fetchone()), (row['title'], row['body']))
        self.assertEqual(self.model.call_count, 1)

    def test_an_old_saved_task_whose_original_changed_keeps_its_saved_words(self):
        row = self._read_old_saved(ACTUAL_TITLE_REPLY, OLD_GUARDS)
        key = json.loads(row['evidence'])[0]['ref'][len('message:'):].rsplit(':', 1)
        with self.app.connect() as c:
            payload = c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', key).fetchone()[0]
        original = json.loads(payload)
        for change in (dict(text=original['text'] + '（虚构补充）'), dict(time='2026-11-04T16:03:00+08:00'),
                       dict(sender_id='fictional-other'), dict(kind='image'), dict(unread=True)):
            with self.app.connect() as c:
                c.execute('UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?', (json.dumps(dict(original, **change), ensure_ascii=False), *key))
                c.commit()
            shown, = [t for t in self.app.tasks() if t['id'] == row['task_id']]
            self.assertEqual((shown['title'], shown['action']), (row['title'], row['body']), 'a changed original proves no old basis: %s' % change)
        with self.app.connect() as c:
            c.execute('UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?', (payload, *key))
            c.commit()
        shown, = [t for t in self.app.tasks() if t['id'] == row['task_id']]
        self.assertEqual((shown['title'], shown['action']), ('英语：明天英语课听写', '明天英语课进行听写。'), 'the unchanged original reads again')
        with self.app.connect() as c:
            self.assertEqual(tuple(c.execute('SELECT title, action FROM manual_tasks WHERE id=?', (row['task_id'],)).fetchone()), (row['title'], row['body']))
        self.assertEqual(self.model.call_count, 1)

    def test_a_title_naming_a_sibling_scope_becomes_the_teachers_own_heading(self):
        text, own = MESSAGES[2][3], '明天英语课听写'
        sibling = '今晚听音频跟读Unit 7第3至10个单词，每词3遍，不用抄写'
        title = agent._school_sibling_free_title(own, text, '英语：Unit 7单词听写（明天）', [sibling])
        self.assertIn('英语课听写', title)
        for word in ('Unit', '单词', '（明天）'): self.assertNotIn(word, title)
        for kept in ('英语：明天英语课听写', '英语：课堂听写'):  # nothing borrowed: the returned title stays
            self.assertEqual(agent._school_sibling_free_title(own, text, kept, [sibling]), kept)
        self.assertEqual(agent._school_sibling_free_title(sibling, text, '英语：跟读Unit 7第3–10个单词', [own]), '英语：跟读Unit 7第3–10个单词')
        back = '英语：今晚跟读Unit 7第3至10个单词；明天听写上述同一组单词。'
        self.assertEqual(agent._school_sibling_free_title('明天听写上述同一组单词', back, '英语：听写Unit 7单词', ['今晚跟读Unit 7第3至10个单词']),
                         '英语：听写Unit 7单词', 'a quote pointing back shares the scope')
        long = '明天英语课先默写课文第一段再完成课堂听写练习并当堂交给老师批改和订正，不用在家准备'
        title = agent._school_sibling_free_title(long, '英语：今晚跟读Unit 7第3至10个单词；' + long + '。', '英语：Unit 7单词听写', ['今晚跟读Unit 7第3至10个单词'])
        self.assertTrue(title.endswith('…') and len(title) <= 31 and 'Unit' not in title, title)

    def test_a_sibling_scope_stays_only_where_the_teacher_points_back_to_it(self):
        text = '英语：今晚跟读Unit 7第3至10个单词；明天听写上述同一组单词。'
        own, sibling = '明天听写上述同一组单词', '今晚跟读Unit 7第3至10个单词'
        self.assertEqual(agent._school_sibling_free_goal(own, text, '明天听写Unit 7第3至10个单词。', [sibling]), '明天听写Unit 7第3至10个单词。')
        plain = text.replace('上述同一组', '')
        self.assertEqual(agent._school_sibling_free_goal('明天听写单词', plain, '明天听写今晚跟读的Unit 7第3至10个单词。', [sibling]), '明天听写单词。')
        self.assertEqual(agent._school_sibling_free_goal('明天听写单词', plain, '明天课堂听写单词。\n范围是今晚跟读的单词。', [sibling]), '明天课堂听写单词。')
        self.assertEqual(agent._school_sibling_free_goal(sibling, plain, '今晚跟读Unit 7第3至10个单词。', ['明天听写单词']), '今晚跟读Unit 7第3至10个单词。')

    def test_the_same_correct_reply_keeping_each_header_lists_and_reopens_the_same_whole_day(self):
        """Root's alternate fixed reply quotes 英语：明天英语课带《单词听写本》，不用在家练习 whole: its own course header names the
        item, never the predicate, so every action reads the same day and role as the header-stripped run above."""
        payload, refs = self._ingest()
        kept = self._header_kept(self._replies(refs))
        self.assertEqual(sorted(p['title_quote'] for p in kept if p['title_quote'] not in [q['title_quote'] for q in self._replies(refs)]),
                         sorted(text.rstrip('。').split('；')[0] for i, _, _, text, _ in MESSAGES if i != '506'), 'five header-kept quotes')
        self._use_replies(payload, [dict(proposals=kept)])
        result = agent.run_once(self.app, self.now)
        self.assertEqual((result['failed'], result['processed']), (0, 6))
        with self.store._db() as c:
            self.assertEqual([json.loads(r[0]) for r in c.execute('SELECT payload FROM agent_messages ORDER BY rowid')], payload['messages'])
            plans = [json.loads(r[0]) for r in c.execute("SELECT plan FROM agent_items WHERE kind='school'")]
        quotes = [p.get('school_date_quote') or p.get('school_native_action', {}).get('quote', '') for p in plans]
        self.assertIn('英语：明天英语课带《单词听写本》，不用在家练习', quotes, 'the header-kept quote is the one saved')
        mine, visible = self._list()
        self.assertEqual(len(mine), 6, [i['title'] for i in mine])
        listed = self._check_school(mine, refs)
        on_day = [i['title'] for i in mine if DAY in (i['agenda']['due_on'], i['agenda'].get('complete_on', '')) and i['title'] in visible]
        future = [i['title'] for i in mine if i['title'] not in on_day]
        self.assertEqual(len(on_day), 4, on_day)
        self.assertTrue(len(future) == 2 and any('听写' in t and '听写本' not in t for t in future) and any('听写本' in t for t in future), future)
        # Reopen after a restart: a fresh Store over the same data asks nothing again and lists the same days and roles.
        agent.Store(self.app.connect, self.app.profiles, self.app.DATA, app=self.app)
        replay = agent.run_once(self.app, self.now + dt.timedelta(minutes=7))
        self.assertEqual((replay['failed'], replay['processed'], replay['created']), (0, 0, 0))
        self.assertEqual(self.model.call_count, 1)
        self.assertEqual(self._check_school(self._list()[0], refs), listed)


    def _diary_rows(self, task):
        days = (DAY, (dt.date.fromisoformat(DAY) + dt.timedelta(days=1)).isoformat())
        return [r for d in days for g in self.app.day_view('child-1', d).get('groups', []) for r in g.get('items', [])
                if r.get('task_id') == task]

    def _diary_accepted(self):
        """Wholly fictional: a learning diary ending in 家长签字/交给课代表 and a 回执, saved by a fixed reply, accepted normally."""
        lines = ('语文：今晚完成《植物观察日记》。', '选择家中的一盆植物。', '用直尺测量一片叶子的长度。', '画出观察到的叶片。',
                 '正文不少于150字。', '请家长检查记录本后签字。', '明天早上由孩子交给语文课代表。')
        texts = (('901', '\n'.join(lines), '16:08'), ('902', '《秋季校园开放日回执》今晚请家长签字，明天早上让孩子交给班主任。', '17:00'))
        payload = self.fixture.payload(cursor='902')
        payload['messages'] = [dict(id=i, message_order=i, time=DAY + 'T' + hm + ':00+08:00', kind='text', sender='虚构老师',
                                    sender_id='fictional-teacher', text=text, unread=False) for i, text, hm in texts]
        self.store.ingest(payload)
        ref = {i: 'message:' + self.source['id'] + ':' + i for i, *_ in texts}
        goal = '\n'.join(('今晚完成《植物观察日记》。',) + lines[1:])
        self._use_replies(payload, [dict(proposals=[
            proposal('今晚完成《植物观察日记》', [ref['901']], '语文：完成《植物观察日记》', goal, '语文'),
            proposal('《秋季校园开放日回执》今晚请家长签字', [ref['902']], '交《秋季校园开放日回执》',
                     '《秋季校园开放日回执》今晚请家长签字。\n明天早上让孩子交给班主任。', '',
                     (dt.date.fromisoformat(DAY) + dt.timedelta(days=1)).isoformat(), 'admin')])])
        self.assertEqual(agent.run_once(self.app, self.now)['failed'], 0)
        with self.store._db() as c:
            rows = [(r[0], r[1]) for r in c.execute("SELECT id,evidence FROM agent_items WHERE kind='school'")]
        ids = {key: next(i for i, ev in rows if ref[key] in ev) for key in ('901', '902')}
        return {key: self.store.act(dict(id=ident, action='accept'))['task_id'] for key, ident in ids.items()}

    def test_an_accepted_learning_diary_handed_in_stays_learning_on_the_day_and_after_reopen(self):
        tasks = self._diary_accepted()
        for reopen in (False, True):
            if reopen: agent.Store(self.app.connect, self.app.profiles, self.app.DATA, app=self.app)
            learning, admin = self._diary_rows(tasks['901']), self._diary_rows(tasks['902'])
            self.assertTrue(learning and admin, (reopen, learning, admin))
            for row in learning:
                self.assertEqual((row['category'], row['work']), ('homework', {'kind': 'other', 'label': '作业', 'evidence': 'confirm',
                                                                                  'need_photo': False}), row)
                words = '\n'.join([row['title']] + list(row['lines']) + [f.get('text', '') for f in row.get('follow_ups', [])])
                for kept in ('150字', '测量', '画出', '签字', '交给语文课代表'): self.assertIn(kept, words)
            for row in admin:
                self.assertEqual(row['work'], {'kind': 'errand', 'label': '事务', 'evidence': 'photo', 'need_photo': True}, row)

    def test_a_parents_explicit_errand_category_still_wins_over_the_learning_reading(self):
        import family_task_focus
        tasks = self._diary_accepted()
        family_task_focus.save(self.app, dict(id=tasks['901'], version=0, request_key='synthetic-diary-category', mode='next',
                                              next_action='', waiting_for='', review_on='', category='todo', scheduled_on=DAY))
        rows = self._diary_rows(tasks['901'])
        self.assertTrue(rows)
        for row in rows: self.assertEqual((row['category'], row['work']['kind']), ('todo', 'errand'), row)


FRIDAY = '2026-11-06'
# A fictional Friday whose correct reply quotes each action short: the later check, the ordered second step's 今晚 and the
# carrying arrangement are only in each item's own complete original words.
FRIDAY_MESSAGES = (('801', 'fictional-cn', '虚构语文老师', '语文今晚完成《溪边》课后第1、3题，只写答案；明早语文课检查。', '17:01'),
                   ('802', 'fictional-cn', '虚构语文老师', '更正：刚才《溪边》的课后题要写出理由，不是只写答案。其他要求不变。', '17:04'),
                   ('803', 'fictional-math', '虚构数学老师', '数学今晚先完成《口算本》第6页第2、5题，每题写计算过程。再订正《单元卷》第4题，订正写在原题旁。', '17:10'),
                   ('804', 'fictional-science', '虚构科学老师', '科学课下周一带《叶片记录表》；本周末不用填写，课堂上再做。', '17:21'))


class FridayOwnRangeTests(unittest.TestCase):
    """Short quotes and split actions keep the time, later check and carrying their own complete original words state."""
    setUp = frozen.DailyListFrozenTests.setUp
    _use_replies = frozen.DailyListFrozenTests._use_replies
    _list = WholeDayTests._list

    def _run(self, messages, replies):
        self.fixture.now = self.now = dt.datetime(2026, 11, 6, 18, tzinfo=agent.TZ)
        payload = self.fixture.payload(cursor=messages[-1][0])
        payload['messages'] = [dict(id=i, message_order=i, time=FRIDAY + 'T' + hm + ':00+08:00', kind='text', sender=sender,
                                    sender_id=publisher, text=text, unread=False) for i, publisher, sender, text, hm in messages]
        self.store.ingest(payload)
        refs = {i: 'message:' + self.source['id'] + ':' + i for i, *_ in messages}
        self._use_replies(payload, [dict(proposals=replies(refs))])
        result = agent.run_once(self.app, self.now)
        self.assertEqual((result['failed'], result['processed']), (0, len(messages)))
        with self.store._db() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM agent_items WHERE kind='school' ORDER BY rowid")]
        snapshot = self.app.calendar_snapshot(FRIDAY, '2026-11-12')
        listed = {i['id']: i for i in snapshot['inbox'] if i['kind'] in ('task', 'school') and i['child_ids'] == ['child-1']}
        return rows, listed, refs

    @staticmethod
    def _replies(cn='语文今晚完成《溪边》课后第1、3题', second='再订正《单元卷》第4题，订正写在原题旁',
                 carry='科学课下周一带《叶片记录表》；本周末不用填写，课堂上再做'):
        return lambda r: [
            proposal(cn, [r['801'], r['802']], '语文：完成溪边课后题并写出理由', '今晚完成《溪边》课后第1、3题，每题写出理由。明早语文课检查。',
                     '语文', '2026-11-07'),
            proposal('数学今晚先完成《口算本》第6页第2、5题，每题写计算过程', [r['803']], '数学：口算本第6页第2、5题',
                     '今晚完成《口算本》第6页第2、5题，每题写计算过程。', '数学'),
            proposal(second, [r['803']], '数学：订正单元卷第4题', '今晚订正《单元卷》第4题，订正写在原题旁。', '数学'),
            proposal(carry, [r['804']], '科学：下周一带叶片记录表', '科学课下周一带《叶片记录表》；本周末不用填写，课堂上再做。',
                     '', '2026-11-09', 'admin')]

    def _agenda(self, rows, listed, anchor):
        row, = [r for r in rows if anchor in json.loads(r['plan'])['school_task']['goal']]
        brief = json.loads(row['plan'])['school_task']
        return row, brief, listed[row['task_id'] or row['id']]['agenda']

    def _check_friday(self, rows, listed):
        self.assertEqual(len(rows), 4)
        row, brief, a = self._agenda(rows, listed, '溪边')
        self.assertEqual((row['state'], brief['state']), ('accepted', 'ready'), brief['reason'])
        self.assertEqual((a['complete_on'], a['due_on'], a['due_kind'], a['subjects']), (FRIDAY, '2026-11-07', 'inspection', ['语文']))
        self.assertNotIn('只写答案', brief['goal'])
        for anchor in ('口算本', '单元卷'):
            row, brief, a = self._agenda(rows, listed, anchor)
            self.assertEqual((row['state'], brief['state']), ('accepted', 'ready'), anchor)
            self.assertTrue(a['complete_on'] == FRIDAY or (a['due_on'], a['due_kind']) == (FRIDAY, 'deadline'), (anchor, a))
            self.assertNotIn(a['due_kind'], ('handback', 'inspection', 'arranged'), anchor)
        row, brief, a = self._agenda(rows, listed, '叶片记录表')
        self.assertEqual((row['state'], a['category'], a['complete_on'], a['due_on'], a['due_kind']), ('accepted', 'todo', '', '2026-11-09', 'arranged'))

    def test_friday_short_quotes_keep_their_own_check_ordered_step_and_carrying_through_the_store(self):
        rows, listed, _ = self._run(FRIDAY_MESSAGES, self._replies())
        self._check_friday(rows, listed)
        # Reopen after a restart: nothing asked or written again, the same days and roles.
        before = [dict(r) for r in rows]
        agent.Store(self.app.connect, self.app.profiles, self.app.DATA, app=self.app)
        replay = agent.run_once(self.app, self.now + dt.timedelta(minutes=7))
        self.assertEqual((replay['failed'], replay['processed'], replay['created'], self.model.call_count), (0, 0, 0, 1))
        with self.store._db() as c:
            self.assertEqual([dict(r) for r in c.execute("SELECT * FROM agent_items WHERE kind='school' ORDER BY rowid")], before)

    def test_friday_variants_read_the_same_own_range(self):
        """The whole own clause quoted, 然后再, and the lesson after its day read the same; the reply's goal never dates it."""
        texts = {i: t for i, _, _, t, _ in FRIDAY_MESSAGES}
        for name, change, kwargs in (
                ('complete short quote', {}, dict(cn='语文今晚完成《溪边》课后第1、3题，只写答案')),
                ('然后再', {'803': texts['803'].replace('。再', '。然后再')}, dict(second='然后再订正《单元卷》第4题，订正写在原题旁')),
                ('day before lesson', {'804': '下周一科学课带《叶片记录表》；本周末不用填写，课堂上再做。'},
                 dict(carry='下周一科学课带《叶片记录表》；本周末不用填写，课堂上再做'))):
            with self.subTest(name):
                self.setUp()
                messages = tuple((i, p, s, change.get(i, t), hm) for i, p, s, t, hm in FRIDAY_MESSAGES)
                self._check_friday(*self._run(messages, self._replies(**kwargs))[:2])

    def test_friday_other_actions_teachers_days_and_negations_never_lend_their_words(self):
        sent = FRIDAY + 'T17:01:00+08:00'
        cited = lambda *texts: [dict(ref='message:fictional:%d' % n, text=t, time=sent) for n, t in enumerate(texts)]
        own = '语文今晚完成《溪边》课后第1、3题'
        self.assertEqual(agent._school_role_days(own, cited(FRIDAY_MESSAGES[0][3], FRIDAY_MESSAGES[1][3]), []), ({FRIDAY}, '2026-11-07'))
        for text in ('语文今晚完成《溪边》课后第1、3题，数学明天交练习册；明早语文课检查。',   # another action's own day in the rest
                     '语文今晚完成《溪边》课后第1、3题，只写答案；明早数学课检查。',          # another subject's lesson
                     '语文今晚完成《溪边》课后第1、3题，只写答案；后天或明早语文课检查。'):  # an open day
            with self.subTest(text):self.assertIsNone(agent._school_role_days(own, cited(text), []))
        self.assertIsNone(agent._school_role_days(own, cited(FRIDAY_MESSAGES[0][3]), ['明早语文课检查']), 'another proposal quotes the check')
        span = '语文今晚完成《溪边》课后第1、3题，只写答案；明早语文课检查。'
        for later in ('更正：刚才《溪边》的课后题改为后天检查。', '更正：《溪边》课后题明早不用检查了。', '更正：刚才《溪边》的课后题要带到学校再写。'):
            with self.subTest(later):self.assertTrue(agent._school_range_withdrawn(span, ['', '', later]))
        self.assertFalse(agent._school_range_withdrawn(span, ['', '', FRIDAY_MESSAGES[1][3]]), 'only how the work is written changed')
        math = FRIDAY_MESSAGES[2][3]
        self.assertEqual(agent._school_scope_day('再订正《单元卷》第4题，订正写在原题旁', cited(math))['day'], FRIDAY)
        for text, quote in ((math.replace('今晚先完成', '今晚完成'), '再订正《单元卷》第4题，订正写在原题旁'),  # no ordered 先
                            (math.replace('再订正', '再明天订正'), '再明天订正《单元卷》第4题，订正写在原题旁'),  # its own other day
                            (math.replace('再订正', '英语再订正'), '英语再订正《单元卷》第4题，订正写在原题旁'),  # another subject
                            (math.replace('再订正', '再请家长签字并订正'), '再请家长签字并订正《单元卷》第4题，订正写在原题旁')):
            with self.subTest(text):self.assertNotEqual((agent._school_scope_day(quote, cited(text)) or {}).get('kind'), 'continued')
        from family_agenda import date_meaning
        self.assertEqual(date_meaning('科学课下周一带《叶片记录表》', '2026-11-09', FRIDAY), 'arranged')
        for text in ('科学课下周一不用带《叶片记录表》', '科学课下周一前带《叶片记录表》', '科学课下周一交《叶片记录表》'):
            with self.subTest(text):self.assertNotEqual(date_meaning(text, '2026-11-09', FRIDAY), 'arranged')

    def test_friday_counted_heading_and_same_day_restating_correction_through_the_store(self):
        """数学今晚有两项：1.…；2.…，订正写在原题旁 keeps two items reading the shared 今晚; 今天照常完成，明天照常检查 moves no role."""
        messages = (('811', 'fictional-cn', '虚构语文老师', '语文今天先做《溪边》课后第1、3题，答案只需写结论。明天早读检查。', '17:01'),
                    ('812', 'fictional-cn', '虚构语文老师', '更正刚才《溪边》课后题：每题还要写出理由，今天照常完成，明天照常检查。', '17:04'),
                    ('813', 'fictional-math', '虚构数学老师', '数学今晚有两项：1.完成《口算本》第6页第2、5题，每题写计算过程；2.订正《单元卷》第4题，订正写在原题旁。', '17:10'))
        rows, listed, _ = self._run(messages, lambda r: [
            proposal('语文今天先做《溪边》课后第1、3题', [r['811'], r['812']], '语文：溪边课后题写出理由',
                     '今天完成《溪边》课后第1、3题，每题写出理由。明天早读检查。', '语文', '2026-11-07'),
            proposal('完成《口算本》第6页第2、5题，每题写计算过程', [r['813']], '数学：口算本第6页', '今晚完成《口算本》第6页第2、5题，每题写计算过程。', '数学'),
            proposal('订正《单元卷》第4题，订正写在原题旁', [r['813']], '数学：订正单元卷第4题', '今晚订正《单元卷》第4题，订正写在原题旁。', '数学')])
        self.assertEqual(len(rows), 3)
        row, brief, a = self._agenda(rows, listed, '溪边')
        self.assertEqual((row['state'], brief['state']), ('accepted', 'ready'), brief['reason'])
        self.assertEqual((a['complete_on'], a['due_on'], a['due_kind']), (FRIDAY, '2026-11-07', 'inspection'))
        for anchor, kept in (('口算本', '计算过程'), ('单元卷', '原题旁')):
            row, brief, a = self._agenda(rows, listed, anchor)
            self.assertEqual((row['state'], brief['state'], a['subjects']), ('accepted', 'ready', ['数学']), anchor)
            self.assertIn(kept, brief['goal'])
            self.assertTrue(a['complete_on'] == FRIDAY or (a['due_on'], a['due_kind']) == (FRIDAY, 'deadline'), (anchor, a))

    def test_friday_counted_heading_and_restating_correction_never_widen(self):
        sent = FRIDAY + 'T17:10:00+08:00'
        math = '数学今晚有两项：1.完成《口算本》第6页第2、5题，每题写计算过程；2.订正《单元卷》第4题，订正写在原题旁。'
        first, second = '完成《口算本》第6页第2、5题，每题写计算过程', '订正《单元卷》第4题，订正写在原题旁'
        ledger = lambda text: agent._school_native_actions([dict(ref='message:fictional:813', text=text, kind='text', publisher='p-math', time=sent)])
        # The standard 订正写在原题旁 stays with its own item: exactly two outcomes, each its whole numbered words.
        self.assertEqual([a['quote'] for a in ledger(math)], [first, second])
        cited = lambda text: [dict(text=text, time=sent)]
        self.assertEqual([agent._school_list_heading_day(q, cited(math), [o]) for q, o in ((first, second), (second, first))], [FRIDAY, FRIDAY])
        for text in (math.replace('两项', '三项'),               # numbers that do not meet the stated count head nothing
                     math.replace('今晚', '明天'),               # another heading day
                     math.replace('2.订正', '2.明天订正'),        # an item's own other day
                     math.replace('今晚有两项', '今晚第2项')):    # an ordinal is no count
            with self.subTest(text):
                self.assertEqual({agent._school_list_heading_day(q, cited(text), []) for q in (first, second) if q in text} - {''}, set())
        self.assertNotEqual([a['quote'] for a in ledger(math.replace('两项', '三项'))], [first, second])
        own, t1 = '语文今天先做《溪边》课后第1、3题', '语文今天先做《溪边》课后第1、3题，答案只需写结论。明天早读检查。'
        fix = '更正刚才《溪边》课后题：每题还要写出理由，今天照常完成，明天照常检查。'
        pair = lambda later, publisher='p-cn', hm='17:04': [
            dict(ref='message:fictional:811', text=t1, time=FRIDAY + 'T17:01:00+08:00', publisher='p-cn', kind='text', message_order='811'),
            dict(ref='message:fictional:812', text=later, time=FRIDAY + 'T' + hm + ':00+08:00', publisher=publisher, kind='text', message_order='812')]
        self.assertEqual(agent._school_role_days(own, pair(fix), []), ({FRIDAY}, '2026-11-07'))
        self.assertEqual(agent._school_role_days(own, pair(fix), [], words=True)[1], '2026-11-07')
        for later in (fix.replace('明天照常检查', '后天检查'),              # a changed day
                      fix.replace('明天照常检查', '明天不用检查'),          # a withdrawn check
                      fix.replace('明天照常检查', '明天或后天检查'),        # an open day
                      fix.replace('《溪边》', '《山行》'),                 # another title
                      fix.replace('《溪边》', '数学'),                     # another subject
                      fix + '后天再交一次。'):                             # a further sentence of its own
            with self.subTest(later):self.assertIsNone(agent._school_role_days(own, pair(later), []))
        self.assertIsNone(agent._school_role_days(own, pair(fix, 'p-other'), []), 'another teacher')
        self.assertIsNone(agent._school_role_days(own, pair(fix, 'p-cn', '16:00'), []), 'not later')
        self.assertIsNone(agent._school_role_days(own, [dict(text=t1, time=FRIDAY + 'T17:01:00+08:00'), dict(text=fix, time=FRIDAY + 'T17:04:00+08:00')], []),
                          'no proven teacher')
        # A bare check names this item only when the message holds nothing else.
        self.assertIsNone(agent._school_role_days(own, cited('英语今晚读Unit 2。' + t1), []))
        self.assertIsNone(agent._school_role_days(own, cited(t1 + '数学明天交练习册。'), []))


def serve_actual(port, guards=()):
    """Browser fixture for test_daily_list_actual_scope_ui.cjs: Root's second actual reply saved by the real run_once into a
    disposable fictional Store, plus the child's oral addition, served as of the frozen 2026-11-04 evening. No model is
    configured or called; no household path, collector, print or device is used."""
    case = WholeDayTests('test_root_actual_title_reply_keeps_title_and_summary_to_their_own_words')
    case.setUp()
    try:
        case._old_saved(ACTUAL_TITLE_REPLY, guards)  # no guards: today's saving; OLD_GUARDS: an earlier release's saved list
        frozen.serve_store(case, port, 'Actual whole day served')
    finally:
        case.doCleanups()



class ImageOriginalDateScopeTests(unittest.TestCase):
    """The two requirements a fictional English teacher's linked image holds, as its actual reader reply restated them on
    their sending day: the shared date readers give the evening work its own completion day and the next day's lesson
    dictation its classroom check, as the same message words (今晚…；明天英语课听写) already read. Each from its own words only."""
    SENT = DAY + 'T16:02:00+08:00'
    FOLLOW = '2026年11月4日晚听音频跟读Unit 7第3至10个单词，每个单词跟读3遍；不用抄写。'
    DICTATION = '2026年11月5日英语课参加听写。'

    def test_the_evening_work_keeps_its_own_completion_day(self):
        self.assertEqual(family_agenda.completion_day(self.FOLLOW, '', self.SENT, ''), DAY)
        self.assertEqual(family_agenda.completion_day(self.FOLLOW, '', self.SENT, DAY), '')  # due_on is never rewritten
        self.assertNotIn(family_agenda.date_meaning(self.FOLLOW, DAY, DAY, '英语'), ('handback', 'inspection', 'arranged'))

    def test_the_lesson_dictation_is_the_classroom_check_not_a_home_deadline(self):
        self.assertEqual(family_agenda.deadlines(self.DICTATION, DAY), {'2026-11-05'})
        self.assertEqual(family_agenda.date_meaning(self.DICTATION, '2026-11-05', DAY, '英语'), 'inspection')
        self.assertEqual(family_agenda.date_meaning('明天英语课听写。', '2026-11-05', DAY, '英语'), 'inspection')
        self.assertEqual(family_agenda.completion_day(self.DICTATION, '', self.SENT, '2026-11-05'), '')

    def test_unknown_past_or_handed_in_days_stay_unknown(self):
        self.assertEqual(family_agenda.completion_day('2026年11月3日晚听音频跟读Unit 7单词。', '', self.SENT, ''), '')
        self.assertEqual(family_agenda.completion_day('2026年11月4日晚交回练习册。', '', self.SENT, ''), '')
        self.assertEqual(family_agenda.completion_day('2026年11月4日晚不用跟读。', '', self.SENT, ''), '')
        self.assertEqual(family_agenda.completion_day('英语：老师布置的两项要求见图片。', '', self.SENT, ''), '')
        self.assertEqual(family_agenda.completion_day(self.FOLLOW, '', DAY + 'T16:02:00', ''), '')  # no written timezone

import datetime as _p8_dt
import json


def family_agent_fold(f, r):
    import family_agent
    return family_agent._fold_school_follows(f.app, r['store'], f.now)


import unittest as _p8_unittest
from unittest.mock import patch as _p8_patch


class Phase8WholeDayStoreTests(_p8_unittest.TestCase):
    """M4 phase 8, fictional only: real Store ingest/save/accept -> snapshot/day_view; no model or network."""
    ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，请家长签字，周五交给数学老师。'
    CORRECTION = '更正今天数学《每日练习》的范围：第26页只做第1—3题，第4题不做。写算式、验算和家长签字、周五交回都不变。'
    REMINDER = '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，周五交。'
    CURRENT = ('数学：完成《每日练习》第26页第1—3题', '完成数学《每日练习》第26页第1—3题；第4题不做。\n每题写出算式并验算。\n请家长签字。\n周五交给老师。')
    # M4-FAILURES F01's saved raw parsed reply, unchanged but for its fictional ref and target in this store.
    RAW = dict(title_quote='再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，周五交。', due='2026-11-06',
               task_title='数学：完成《每日练习》第26页1—4题', task_goal='今晚完成数学《每日练习》第26页第1—4题。\n做完请家长签字。\n周五交给老师。',
               task_advice='可先让孩子独立完成，家长签字前快速看一眼书写和是否漏题。', task_change='update', task_state='review',
               task_reason='本条把原第26页第1—3题、第4题不做改为第1—4题，范围扩大，需按更正后要求执行；签字与周五交回保留。',
               task_purpose='learning', task_submission='家长签字后，周五交给老师。')

    CHILD_SIGN_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，做完由孩子自己签名，周五交给数学老师。'
    RANGE_ONLY_CORRECTION = '更正今天数学《每日练习》的范围：第26页只做第1—3题，第4题不做，其余要求不变。'
    CHILD_SIGN_CURRENT = ('数学：完成《每日练习》第26页第1—3题', '完成数学《每日练习》第26页第1—3题；第4题不做。\n每题写出算式并验算。\n做完由孩子自己签名。\n周五交给老师。')
    PARENT_SIGN_NOTICE = '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做，完成后请家长签字，周五交。'

    SAFE_REMINDER = '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做，周五交。'
    SAME_SIGNER_REMINDER = '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做，请家长签字，周五交。'
    CHILD_SIGNS_PARENT_CHECKS = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，孩子自己签名后交给家长核对，周五交给数学老师。'
    CHILD_SIGNS_PARENT_CHECKS_CURRENT = ('数学：完成《每日练习》第26页第1—3题', '完成数学《每日练习》第26页第1—3题；第4题不做。\n每题写出算式并验算。\n孩子自己签名后交给家长核对。\n周五交给老师。')
    UNBOUND_SIGN_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，做完签字，周五交给数学老师。'
    NO_PARENT_SIGN_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，不用家长签字，周五交给数学老师。'
    TWO_SIGNERS_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，孩子自己签名，再请家长签字，周五交给数学老师。'
    PAUSED_PARENT_SIGN_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，暂不要求家长签字，周五交给数学老师。'
    LATER_PARENT_SIGN_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，家长签字这次先不用，周五交给数学老师。'
    RECIPIENT_NOTICE = '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，周五交给{}。'
    GENERIC_HANDBACK_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，请家长签字，周五交。'
    TWO_RECIPIENTS_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，请家长签字，周五交给数学老师，订正后交给组长。'
    NEGATED_HANDBACK_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，请家长签字，暂不交给数学老师。'
    TEACHER_SIGN_ORIGINAL = '数学《每日练习》第26页1—4题，今晚做，每题写出算式并验算，周五交老师签字。'

    def _store(self, now):
        from test_agent import AgentTests
        f = AgentTests(methodName='runTest'); f.setUp(); self.addCleanup(f.doCleanups)
        f.now = _p8_dt.datetime.fromisoformat(now); f.p8_cursor = '10'
        return f

    def _ingest(self, f, key, time, text, sender_id, sender='虚构周老师'):
        # Two clocks: each collection attempt is later than the last (monotonic checked_at, a watermark that only moves
        # forward), while the message keeps its own sending time; an original sent earlier may be collected later.
        f.p8_captures = getattr(f, 'p8_captures', 0) + 1
        f.p8_latest = max(getattr(f, 'p8_latest', ''), time)
        message = dict(id=key, time=time, kind='text', sender=sender, sender_id=sender_id, unread=False, message_order='1', text=text)
        f.store.ingest(dict(source_id=f.source['id'], expected_cursor=f.p8_cursor, cursor=key,
                            checked_at=(f.now + _p8_dt.timedelta(seconds=f.p8_captures)).isoformat(), last_message_time=f.p8_latest,
                            error='', messages=[message]))
        f.p8_cursor = key
        return 'message:' + f.source['id'] + ':' + key

    def _save(self, f, job, title, goal, due, cited, *, change='new', target='', state='ready', reason='虚构完整原文。', advice='',
              submission='', quote=''):
        import family_agent
        plan = dict(school_task=dict(title=title, goal=goal, advice=advice, state=state, reason=reason, purpose='learning',
                                     submission=submission, change=change, target_id=target, policy=family_agent.SCHOOL_TASK_POLICY),
                    school_date_quote=quote)
        f.store._save(job, 'fixed-' + job, [dict(child_id='child-1', kind='school', title=title, body=goal, due=due,
                                                 evidence=[dict(ref=ref, text=text) for ref, text in cited], plan=plan)], f.now)
        with f.store._db() as c: return c.execute('SELECT id FROM agent_items WHERE job_id=?', (job,)).fetchone()[0]

    @staticmethod
    def _state(t):
        a = t.get('agenda') or {}
        return (t['title'], t.get('action'), t.get('status'), a.get('due_on'), a.get('due_kind'), a.get('complete_on'))

    def _f01(self, *, time='2026-11-04T16:00:00+08:00', sender_id='fiction-math', text=None, second=False, notice=None, unknown=False,
             original=None, correction=None, current=None):
        import family_agenda
        f = self._store('2026-11-04T18:30:00+08:00')
        original, correction, current = original or self.ORIGINAL, correction or self.CORRECTION, current or self.CURRENT
        first = self._ingest(f, 'h-m01', '2026-11-04T15:40:00+08:00', original, 'fiction-math')
        fixed = self._ingest(f, 'h-m09', '2026-11-04T17:00:00+08:00', correction, 'fiction-math')
        item = self._save(f, 'p8-f01-current', *current, '2026-11-06', [(first, original), (fixed, correction)], quote=original)
        task_id = f.store.act(dict(id=item, action='accept'))['task_id']
        if second:
            words = '数学《每日练习》第25页订正，周五交给数学老师。'
            other = self._ingest(f, 'h-m02', '2026-11-04T15:50:00+08:00', words, 'fiction-math')
            extra = self._save(f, 'p8-f01-other', '数学：订正《每日练习》第25页', '订正数学《每日练习》第25页。\n周五交给数学老师。', '2026-11-06',
                               [(other, words)], quote=words)
            f.store.act(dict(id=extra, action='accept'))
        with f.app.connect() as c: before = [t for t in f.app.tasks(c) if t['id'] == task_id][0]
        said, raw = text or self.REMINDER, self.RAW
        late = self._ingest(f, 'h-m04', time, said, sender_id, '虚构周老师' if sender_id == 'fiction-math' else '虚构李老师')
        if notice:  # a fixed summary of this notice as its own reading (an independent action or a new count), saved as replied
            pending = self._save(f, 'p8-f01-late', notice['title'], said, notice.get('due', ''), [(late, said)], change=notice['change'],
                                 target=task_id, state='review', quote=said)
        else:
            pending = self._save(f, 'p8-f01-late', raw['task_title'], raw['task_goal'], raw['due'], [(late, said)], change=raw['task_change'],
                                 target=task_id, state=raw['task_state'], reason=raw['task_reason'], advice=raw['task_advice'],
                                 submission=raw['task_submission'], quote=said if text else raw['title_quote'])
        if unknown:  # its sending time lost after collection: nothing proves it older
            import json
            with f.store._db() as c:
                row = c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (f.source['id'], 'h-m04')).fetchone()
                payload = json.loads(row['payload']); payload['time'] = ''
                c.execute('UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?', (json.dumps(payload), f.source['id'], 'h-m04'))
        snapshot = family_agenda.snapshot(f.app, '2026-11-04', '2026-11-06')
        with f.app.connect() as c: tasks = f.app.tasks(c); profile = f.app.profiles(c)[0]
        row = next(x for x in snapshot['inbox'] if x.get('kind') == 'task' and x.get('task_id') == task_id)
        view = family_agenda.day_view(snapshot['inbox'], tasks, [], profile, '2026-11-04', '2026-11-04', 'wrong')
        return dict(before=before, after=[t for t in tasks if t['id'] == task_id][0], row=row, snapshot=snapshot, pending=pending, late=late, f=f,
                    shown=[r for g in view['groups'] for r in g['items'] if r.get('task_id') == task_id])

    def test_f01_older_reminder_after_an_adopted_correction_is_history_not_a_review(self):
        # Phase 12 restores the frozen raw reply's own reminder (今晚做、签字): its generic signature carries the one adopted
        # positive signer (请家长签字 / 家长签字不变), so it is history. No signature / same named signer are extra, not substitutes.
        for name, text in (('frozen raw reminder', None), ('no signature', self.SAFE_REMINDER), ('same named signer', self.SAME_SIGNER_REMINDER)):
            with self.subTest(name):
                r = self._f01(text=text)
                self.assertEqual(self._state(r['before']), self._state(r['after']))
                self.assertNotIn('version', r['row'])
                self.assertEqual(r['row']['title'], self.CURRENT[0])
                self.assertIn('第4题不做', r['row']['body'])
                self.assertIn(r['late'], [p['ref'] for p in r['row']['agenda']['publications']])
                self.assertNotIn(r['pending'], [x['id'] for x in r['snapshot']['inbox']])
                self.assertEqual(len(r['shown']), 1)
                self.assertNotIn('version', r['shown'][0])

    def test_f01_review_protection_stays_for_every_unproven_or_later_notice(self):
        for name, kwargs in (('other publisher', dict(sender_id='fiction-other')),
                             ('later expansion', dict(time='2026-11-04T18:00:00+08:00', text='再更正今天数学《每日练习》：第26页1—4题都要做，今晚做、签字，周五交。')),
                             ('older cancel', dict(text='今天数学《每日练习》第26页取消，不用做了。')),
                             ('second candidate item', dict(second=True)),
                             ('unknown sending time', dict(unknown=True)),
                             ('unnamed independent action', dict(text='数学：另外写一句解题想法。', notice=dict(title='数学：写解题想法', change='append'))),
                             ('same book independent action', dict(text='数学《每日练习》：另外写一句解题想法。',
                                                                   notice=dict(title='数学：在《每日练习》写解题想法', change='append'))),
                             ('new count', dict(text='再提醒今天那份数学《每日练习》：第26页1—5题，今晚做、签字，周五交。',
                                                notice=dict(title='数学：完成《每日练习》第26页1—5题', change='update', due='2026-11-06'))),
                             ('new standard', dict(text='再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，用红笔写出解题想法，周五交。')),
                             ('unexplained negative modifier before the signature', dict(text=self.SAME_SIGNER_REMINDER, original=self.PAUSED_PARENT_SIGN_ORIGINAL,
                                                                                         correction=self.RANGE_ONLY_CORRECTION)),
                             ('generic signature over an unexplained modifier', dict(original=self.PAUSED_PARENT_SIGN_ORIGINAL, correction=self.RANGE_ONLY_CORRECTION)),
                             ('unexplained negative modifier after the signature', dict(text=self.SAME_SIGNER_REMINDER, original=self.LATER_PARENT_SIGN_ORIGINAL,
                                                                                        correction=self.RANGE_ONLY_CORRECTION)),
                             ('unexplained modifier in the late notice', dict(text='再提醒今天那份数学《每日练习》：第26页1—4题，今晚做，暂不要求家长签字，周五交。')),
                             ('negated parent signature in the originals', dict(text=self.SAME_SIGNER_REMINDER, original=self.NO_PARENT_SIGN_ORIGINAL,
                                                                                correction=self.RANGE_ONLY_CORRECTION)),
                             ('generic signature over two adopted signers', dict(original=self.TWO_SIGNERS_ORIGINAL, correction=self.RANGE_ONLY_CORRECTION)),
                             ('child signs then parent checks', dict(text=self.PARENT_SIGN_NOTICE, original=self.CHILD_SIGNS_PARENT_CHECKS,
                                                                     correction=self.RANGE_ONLY_CORRECTION, current=self.CHILD_SIGNS_PARENT_CHECKS_CURRENT)),
                             ('unbound signer in the originals', dict(text=self.SAME_SIGNER_REMINDER, original=self.UNBOUND_SIGN_ORIGINAL,
                                                                      correction=self.RANGE_ONLY_CORRECTION)),
                             ('teacher signer in the originals', dict(text=self.SAME_SIGNER_REMINDER, original=self.TEACHER_SIGN_ORIGINAL,
                                                                      correction=self.RANGE_ONLY_CORRECTION)),
                             ('new parent signer over a child self-sign', dict(text=self.PARENT_SIGN_NOTICE, original=self.CHILD_SIGN_ORIGINAL,
                                                                              correction=self.RANGE_ONLY_CORRECTION, current=self.CHILD_SIGN_CURRENT))):
            with self.subTest(name):
                r = self._f01(**kwargs)
                self.assertEqual(self._state(r['before']), self._state(r['after']))
                self.assertIn('version', r['row'])
                if name != 'later expansion': self.assertEqual(r['row']['version']['state'], 'review')
                self.assertEqual(r['row']['title'], self.CURRENT[0])
                self.assertNotIn(r['pending'], [x['id'] for x in r['snapshot']['inbox']])

    def _raw_rows(self, f):
        with f.store._db() as c:
            return ([tuple(x) for x in c.execute('SELECT id,state,plan,evidence,updated,task_id FROM agent_items ORDER BY id')],
                    [tuple(x) for x in c.execute('SELECT * FROM agent_messages ORDER BY source_id,id')])

    def _app_store(self, f):
        import family_agent
        return family_agent.Store(f.app.connect, f.app.profiles, f.app.DATA, initialize=False, app=f.app)

    def test_d_a_proven_historical_reminder_asks_nothing_and_accept_is_refused(self):
        import family_agent
        r = self._f01(); f = r['f']; store = self._app_store(f); before = self._raw_rows(f)
        snap = store.snapshot()
        item = next(x for x in snap['items'] if x['id'] == r['pending'])
        self.assertEqual(item['state'], 'pending')
        self.assertEqual(item['historical']['task_id'], r['row']['task_id'])
        self.assertEqual(snap['pending_count'], 0)
        with self.assertRaises(family_agent.AgentError) as refused:
            store.act(dict(id=r['pending'], action='accept'))
        info = repr((refused.exception.args, vars(refused.exception)))
        self.assertIn('409', info); self.assertIn('school_older_restatement', info)
        self.assertEqual(before, self._raw_rows(f))  # reads and the refusal write nothing; raw card, plan and evidence unchanged
        with f.app.connect() as c: task = [t for t in f.app.tasks(c) if t['id'] == r['row']['task_id']][0]
        self.assertEqual(self._state(r['before']), self._state(task))

    def test_d_an_unproven_notice_stays_actionable(self):
        for name, kwargs in (('unexplained modifier before the signature', dict(text=self.SAME_SIGNER_REMINDER, original=self.PAUSED_PARENT_SIGN_ORIGINAL,
                                                                                  correction=self.RANGE_ONLY_CORRECTION)),
                             ('unnamed independent action', dict(text='数学：另外写一句解题想法。', notice=dict(title='数学：写解题想法', change='append'))),
                             ('child signs then parent checks', dict(text=self.PARENT_SIGN_NOTICE, original=self.CHILD_SIGNS_PARENT_CHECKS,
                                                                     correction=self.RANGE_ONLY_CORRECTION, current=self.CHILD_SIGNS_PARENT_CHECKS_CURRENT)),
                             ('new parent signer', dict(text=self.PARENT_SIGN_NOTICE, original=self.CHILD_SIGN_ORIGINAL,
                                                        correction=self.RANGE_ONLY_CORRECTION, current=self.CHILD_SIGN_CURRENT))):
            with self.subTest(name):
                r = self._f01(**kwargs); snap = self._app_store(r['f']).snapshot()
                item = next(x for x in snap['items'] if x['id'] == r['pending'])
                self.assertNotIn('historical', item)
                self.assertEqual(snap['pending_count'], 1)

    def test_a_the_signer_is_bound_to_the_signature_itself(self):
        import family_agenda
        actors, covered = family_agenda._sign_actors, family_agenda._restatement_covered
        self.assertEqual(actors('孩子自己签名后交给家长核对'), {('child', False)})
        self.assertEqual(actors('完成后请家长签字'), {('parent', False)})
        self.assertEqual(actors('由家长在练习纸上签名'), {('parent', False)})
        self.assertEqual(actors('周五交老师签字'), {('teacher', False)})
        self.assertEqual(actors('今晚做、签字'), {('', False)})
        self.assertEqual(actors('请签字'), {('', False)})
        self.assertEqual(actors('不用家长签字'), {('parent', True)})
        self.assertEqual(actors('家长不用签字'), {('parent', True)})
        self.assertEqual(actors('无需签字'), {('', True)})
        self.assertEqual(actors('暂不要求家长签字'), {('parent', None)})
        self.assertEqual(actors('家长签字这次先不用'), {('parent', None)})
        self.assertEqual(actors('写算式、验算和家长签字、周五交回都不变'), {('parent', False)})
        self.assertFalse(covered(self.SAME_SIGNER_REMINDER, self.PAUSED_PARENT_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.REMINDER, self.PAUSED_PARENT_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.SAME_SIGNER_REMINDER, self.LATER_PARENT_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.SAME_SIGNER_REMINDER, self.NO_PARENT_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.REMINDER, self.NO_PARENT_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.REMINDER, self.TWO_SIGNERS_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.REMINDER, self.UNBOUND_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered('再提醒今天那份数学《每日练习》：第26页1—4题，今晚做，不用家长签字，周五交。', self.ORIGINAL + '\n' + self.CORRECTION))
        self.assertEqual(actors('每题写出算式并验算'), set())
        self.assertFalse(covered(self.PARENT_SIGN_NOTICE, self.CHILD_SIGNS_PARENT_CHECKS + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.PARENT_SIGN_NOTICE, self.CHILD_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.SAME_SIGNER_REMINDER, self.UNBOUND_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.SAME_SIGNER_REMINDER, self.TEACHER_SIGN_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertTrue(covered(self.REMINDER, self.ORIGINAL + '\n' + self.CORRECTION))  # phase 12: frozen F01 restored
        self.assertTrue(covered(self.SAME_SIGNER_REMINDER, self.ORIGINAL + '\n' + self.CORRECTION))
        self.assertTrue(covered(self.SAFE_REMINDER, self.ORIGINAL + '\n' + self.CORRECTION))

    def test_d_accept_proves_history_inside_its_own_write_transaction(self):
        import family_agent, family_agenda
        r = self._f01(); f = r['f']; store = self._app_store(f); before = self._raw_rows(f)
        seen, real = [], family_agenda.historical_notices
        def spy(app, connection=None):
            seen.append(connection is not None and bool(getattr(connection, 'in_transaction', False)))
            return real(app, connection)
        with _p8_patch.object(family_agenda, 'historical_notices', spy):
            with self.assertRaises(family_agent.AgentError) as refused:
                store.act(dict(id=r['pending'], action='accept'))
        self.assertEqual(seen, [True])  # proved once, on the accept's own connection inside its open write transaction
        self.assertIn('school_older_restatement', repr((refused.exception.args, vars(refused.exception))))
        self.assertEqual(before, self._raw_rows(f))

    def test_d_a_changed_basis_is_proven_again_never_refused_stale(self):
        import family_agent, json
        r = self._f01(); f = r['f']; store = self._app_store(f)
        self.assertIn('historical', next(x for x in store.snapshot()['items'] if x['id'] == r['pending']))
        with f.store._db() as c:  # its sending time lost after the first proof: nothing proves it older any more
            row = c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (f.source['id'], 'h-m04')).fetchone()
            payload = json.loads(row['payload']); payload['time'] = ''
            c.execute('UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?', (json.dumps(payload), f.source['id'], 'h-m04'))
        snap = store.snapshot()
        self.assertNotIn('historical', next(x for x in snap['items'] if x['id'] == r['pending']))
        self.assertEqual(snap['pending_count'], 1)
        try: store.act(dict(id=r['pending'], action='accept'))
        except family_agent.AgentError as error: self.assertNotIn('school_older_restatement', repr((error.args, vars(error))))

    def _complete(self, f, task_id):
        import family_agent
        real = _p8_dt.datetime
        class Fixed(real):
            @classmethod
            def now(cls, tz=None):
                value = real(2026, 11, 4, 20, tzinfo=family_agent.TZ)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        with _p8_patch.object(f.app.dt, 'datetime', Fixed):  # the parent's explicit completion through the existing save path
            f.app.save_task(dict(id=task_id, status='已完成', note='虚构家长已核对完成。'))

    def test_d_a_parent_completed_target_keeps_its_proven_reminder_historical(self):
        import family_agent, family_agenda
        r = self._f01(); f = r['f']; store = self._app_store(f); task_id = r['row']['task_id']
        self.assertEqual(store.snapshot()['pending_count'], 0)
        self._complete(f, task_id)
        before = self._raw_rows(f)
        snap = store.snapshot()
        item = next(x for x in snap['items'] if x['id'] == r['pending'])
        self.assertEqual((item['state'], item['historical']['task_id'], snap['pending_count']), ('pending', task_id, 0))
        day = family_agenda.snapshot(f.app, '2026-11-04', '2026-11-06')
        row = next(x for x in day['inbox'] if x.get('kind') == 'task' and x.get('task_id') == task_id)
        self.assertEqual((row['closed'], row['status']), (True, '已完成'))  # the parent's completion is kept
        self.assertNotIn('version', row)
        self.assertIn(r['late'], [p['ref'] for p in row['agenda']['publications']])
        self.assertNotIn(r['pending'], [x['id'] for x in day['inbox']])
        with self.assertRaises(family_agent.AgentError) as refused:
            store.act(dict(id=r['pending'], action='accept'))
        self.assertIn('school_older_restatement', repr((refused.exception.args, vars(refused.exception))))
        self.assertEqual(before, self._raw_rows(f))  # snapshot reads and the refusal write nothing

    def test_d_a_completed_target_still_keeps_competing_later_and_unknown_notices_for_review(self):
        for name, kwargs in (('second candidate item', dict(second=True)),
                             ('later expansion', dict(time='2026-11-04T18:00:00+08:00', text='再更正今天数学《每日练习》：第26页1—4题都要做，今晚做、签字，周五交。')),
                             ('unknown sending time', dict(unknown=True))):
            with self.subTest(name):
                r = self._f01(**kwargs); f = r['f']; self._complete(f, r['row']['task_id'])
                snap = self._app_store(f).snapshot()
                self.assertNotIn('historical', next(x for x in snap['items'] if x['id'] == r['pending']))
                self.assertEqual(snap['pending_count'], 1)

    def test_r_the_handover_recipient_is_bound_and_proven(self):
        import family_agenda
        got, covered = family_agenda._handover_recipients, family_agenda._restatement_covered
        self.assertEqual(got('周五交给数学老师'), {('数学老师', False)})
        self.assertEqual(got('写算式、验算和家长签字、周五交回都不变'), {('', False)})
        self.assertEqual(got('暂不交给数学老师'), {('数学老师', None)})
        self.assertEqual(got('周五交给组长'), {('组长', False)})
        basis = self.ORIGINAL + '\n' + self.CORRECTION
        self.assertTrue(covered(self.REMINDER, basis))  # frozen F01: generic 周五交 over the one adopted 数学老师
        self.assertTrue(covered(self.RECIPIENT_NOTICE.format('数学老师'), basis))
        self.assertTrue(covered(self.RECIPIENT_NOTICE.format('老师'), basis))
        for who in ('组长', '课代表', '英语老师'):
            self.assertFalse(covered(self.RECIPIENT_NOTICE.format(who), basis), who)
        self.assertFalse(covered(self.RECIPIENT_NOTICE.format('组长'), self.GENERIC_HANDBACK_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.REMINDER, self.TWO_RECIPIENTS_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))
        self.assertFalse(covered(self.RECIPIENT_NOTICE.format('数学老师'), self.NEGATED_HANDBACK_ORIGINAL + '\n' + self.RANGE_ONLY_CORRECTION))

    def test_r_a_new_recipient_stays_review_with_its_requirement_visible(self):
        for who in ('组长', '课代表', '英语老师'):
            with self.subTest(who):
                r = self._f01(text=self.RECIPIENT_NOTICE.format(who),
                              notice=dict(title='数学：完成《每日练习》第26页1—4题', change='update', due='2026-11-06'))
                self.assertEqual(r['row']['version']['state'], 'review')
                self.assertIn('交给' + who, '\n'.join(line for n in r['row']['version']['notices'] for line in n['lines']))
                snap = self._app_store(r['f']).snapshot()
                self.assertNotIn('historical', next(x for x in snap['items'] if x['id'] == r['pending']))
                self.assertEqual(snap['pending_count'], 1)
                self.assertEqual(self._state(r['before']), self._state(r['after']))
        for name, kwargs in (('only a generic adopted handback', dict(text=self.RECIPIENT_NOTICE.format('组长'), original=self.GENERIC_HANDBACK_ORIGINAL,
                                                                       correction=self.RANGE_ONLY_CORRECTION)),
                             ('two adopted recipients', dict(original=self.TWO_RECIPIENTS_ORIGINAL, correction=self.RANGE_ONLY_CORRECTION)),
                             ('paused adopted handover', dict(text=self.RECIPIENT_NOTICE.format('数学老师'), original=self.NEGATED_HANDBACK_ORIGINAL,
                                                               correction=self.RANGE_ONLY_CORRECTION))):
            with self.subTest(name):
                r = self._f01(**kwargs)
                self.assertEqual(r['row']['version']['state'], 'review')

    def test_r_the_same_or_uniquely_proven_recipient_stays_history(self):
        import family_agent
        for name, text in (('frozen generic 周五交', None), ('same recipient', self.RECIPIENT_NOTICE.format('数学老师')),
                           ('unqualified teacher', self.RECIPIENT_NOTICE.format('老师'))):
            with self.subTest(name):
                r = self._f01(text=text); f = r['f']; store = self._app_store(f); before = self._raw_rows(f)
                self.assertNotIn('version', r['row'])
                snap = store.snapshot()
                self.assertIn('historical', next(x for x in snap['items'] if x['id'] == r['pending']))
                self.assertEqual(snap['pending_count'], 0)
                with self.assertRaises(family_agent.AgentError) as refused:
                    store.act(dict(id=r['pending'], action='accept'))
                self.assertIn('school_older_restatement', repr((refused.exception.args, vars(refused.exception))))
                self.assertEqual(before, self._raw_rows(f))

    # Phase 18: the two frozen actual parsed replies (exact fields; only task_target_id is remapped, asserted, to this store's task).
    FROZEN = {'01': {'title_quote': '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，周五交。', 'due': '2026-11-06', 'task_title': '数学：完成《每日练习》第26页1—4题', 'task_goal': '完成数学《每日练习》第26页第1—4题。\n今晚完成并请家长签字。\n周五交给老师。', 'task_advice': '可先按题号逐题完成，做完后自查再请家长签字。', 'task_change': 'same', 'task_target_id': 'AGENT-161fd35f7650f98847b2b200', 'task_state': 'ready', 'task_reason': '本条为同一发布者对该已保存数学《每日练习》事项的再次提醒，发送时间早于已采用的更晚原消息，按较早提醒处理，不改变原事项。', 'task_purpose': 'learning', 'task_submission': '今晚完成并家长签字，周五交给老师。'}, '02': {'title_quote': '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字，周五交给组长。', 'due': '2026-11-06', 'task_title': '数学：完成《每日练习》第26页第1—4题', 'task_goal': '完成数学《每日练习》第26页第1—4题。\n今晚完成。\n请家长签字。\n周五交给组长。', 'task_advice': '可先按题号逐题完成，做完后请家长检查并签字，周五记得交给组长。', 'task_change': 'same', 'task_target_id': 'AGENT-161fd35f7650f98847b2b200', 'task_state': 'ready', 'task_reason': '本条为同一发布者对该已保存数学《每日练习》事项的再次提醒，对象、范围与提交方式一致，仅题号范围按本条原文归纳。', 'task_purpose': 'learning', 'task_submission': '周五交给组长，家长签字。'}}

    # A public commit whose own _fold_school_follows folded every same-target reminder without the shared proof and wrote its
    # words into the action (后到提醒原文): the legacy stored shape. Its real fold runs isolated on this fixture's own store.
    OLD_FOLD = '04b83c81df6af56e8c3403350fa3e115d151b043'

    def _old_public_fold(self, f):
        import os, subprocess, sys, tarfile, io, tempfile
        here = os.path.dirname(os.path.abspath(__file__))
        subprocess.run(['git', '-C', here, 'cat-file', '-e', self.OLD_FOLD + '^{commit}'], check=True)
        old = tempfile.TemporaryDirectory(prefix='synthetic-old-fold-'); self.addCleanup(old.cleanup)
        archive = subprocess.run(['git', '-C', here, 'archive', self.OLD_FOLD], check=True, capture_output=True).stdout
        tarfile.open(fileobj=io.BytesIO(archive)).extractall(old.name)
        script = ('import sys,json,datetime as dt;from pathlib import Path;src,root,data,now=sys.argv[1:5];sys.path.insert(0,src)\n'
                  'import family_review,family_agent as agent\n'
                  'app=family_review.load_app(Path(root),Path(data));store=agent.Store(app.connect,app.profiles,Path(data),app=app)\n'
                  'print(json.dumps(agent._fold_school_follows(app,store,dt.datetime.fromisoformat(now))))')
        root = getattr(f, 'root', f.data.parent)
        out = subprocess.run([sys.executable, '-I', '-c', script, old.name, str(root), str(f.data), f.now.isoformat()], check=True,
                             capture_output=True, text=True, cwd=old.name, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1')).stdout
        return json.loads(out.strip().splitlines()[-1])

    def _fold_case(self, key, legacy=False):
        import family_agent
        p = self.FROZEN[key]
        f = self._store('2026-11-04T18:30:00+08:00')
        first = self._ingest(f, 'h-m01', '2026-11-04T15:40:00+08:00', self.ORIGINAL, 'fiction-math')
        fixed = self._ingest(f, 'h-m09', '2026-11-04T17:00:00+08:00', self.CORRECTION, 'fiction-math')
        item = self._save(f, 'p18-current', *self.CURRENT, '2026-11-06', [(first, self.ORIGINAL), (fixed, self.CORRECTION)], quote=self.ORIGINAL)
        task_id = f.store.act(dict(id=item, action='accept'))['task_id']
        late = self._ingest(f, 'h-m04', '2026-11-04T16:00:00+08:00', p['title_quote'], 'fiction-math')
        self.assertEqual((p['task_change'], p['task_state']), ('same', 'ready'))
        self.assertTrue(p['task_target_id'].startswith('AGENT-') and task_id.startswith('AGENT-'))  # the only remap: frozen target -> this task
        # _select keeps SAME + target and normalizes the brief to review (Root's trace); saved as the normal tick saves it.
        pending = self._save(f, 'p18-late', p.get('task_title') or p['title_quote'], p['task_goal'], p['due'], [(late, p['title_quote'])],
                             change='same', target=task_id, state='review', reason=p.get('task_reason', ''), advice=p.get('task_advice', ''),
                             submission=p.get('task_submission', ''), quote=p['title_quote'])
        with f.app.connect() as c: before = [dict(t) for t in f.app.tasks(c) if t['id'] == task_id][0]
        store = self._app_store(f)
        if legacy:  # the old stored shape, written by a fixed old public source's own fold; everything below reads it with this code
            folded = self._old_public_fold(f)
        else:
            folded = family_agent._fold_school_follows(f.app, store, f.now)
        with f.app.connect() as c: after = [dict(t) for t in f.app.tasks(c) if t['id'] == task_id][0]
        return dict(f=f, task_id=task_id, pending=pending, late=late, folded=folded, before=before, after=after, store=store)

    def _day_row(self, r):
        import family_agenda
        day = family_agenda.snapshot(r['f'].app, '2026-11-04', '2026-11-06')
        return day, next(x for x in day['inbox'] if x.get('kind') == 'task' and x.get('task_id') == r['task_id'])

    def test_s_frozen_true_older_same_reminder_folds_as_history_only(self):
        r = self._fold_case('01'); f = r['f']
        self.assertEqual(r['folded'], 1)
        self.assertEqual(r['after']['action'], r['before']['action'])  # no old 1—4 line appended to the current script
        self.assertIn('1—4题', r['after']['source'])  # the raw reminder stays readable as provenance
        with f.store._db() as c: row = c.execute('SELECT state,plan FROM agent_items WHERE id=?', (r['pending'],)).fetchone()
        self.assertEqual((row['state'], json.loads(row['plan'])['school_same_receipt']['proof']), ('accepted', 'history'))
        before = self._raw_rows(f)
        day, task = self._day_row(r)
        self.assertNotIn('version', task)
        self.assertEqual(self._app_store(f).snapshot()['pending_count'], 0)
        self.assertEqual(before, self._raw_rows(f))  # read only
        self.assertEqual(family_agent_fold(f, r), 0)  # a repeated tick folds nothing again

    def test_s_frozen_new_recipient_same_reply_stays_visible_review(self):
        r = self._fold_case('02'); f = r['f']
        self.assertEqual(r['folded'], 0)
        self.assertEqual(r['after']['action'], r['before']['action'])
        with f.store._db() as c: self.assertEqual(c.execute('SELECT state FROM agent_items WHERE id=?', (r['pending'],)).fetchone()[0], 'pending')
        day, task = self._day_row(r)
        self.assertEqual(task['version']['state'], 'review')
        self.assertIn('组长', '\n'.join(line for n in task['version']['notices'] for line in n['lines']))
        snap = self._app_store(f).snapshot()
        self.assertNotIn('historical', next(x for x in snap['items'] if x['id'] == r['pending']))
        self.assertEqual(snap['pending_count'], 1)
        self.assertEqual(family_agent_fold(f, r), 0)

    def test_s_legacy_auto_folds_are_read_again_through_the_shared_proof(self):
        bad = self._fold_case('02', legacy=True); f = bad['f']
        self.assertEqual(bad['folded'], 1)  # the c916 fold accepted the new 组长 obligation silently
        before = self._raw_rows(f)
        day, task = self._day_row(bad)
        self.assertEqual(task['version']['state'], 'review')  # it reappears for the parent's decision
        self.assertEqual(task['version']['pending_id'], bad['pending'])
        self.assertNotIn(bad['pending'], [x['id'] for x in day['inbox']])
        self.assertEqual(before, self._raw_rows(f))  # zero writes: raw accepted row, receipt and task text unchanged
        good = self._fold_case('01', legacy=True)
        day, task = self._day_row(good)
        self.assertNotIn('version', task)  # the true older reminder stays history

    def test_s_legacy_review_is_counted_and_decided_explicitly(self):
        import family_agent
        bad = self._fold_case('02', legacy=True); f = bad['f']; store = self._app_store(f)
        snap = store.snapshot()
        item = next(x for x in snap['items'] if x['id'] == bad['pending'])
        self.assertEqual((item['state'], item['legacy_review']['kind'], snap['pending_count']), ('accepted', 'legacy_review', 1))
        before = self._raw_rows(f)
        with self.assertRaises(family_agent.AgentError) as refused:  # apply goes through the existing explicit change review
            store.act(dict(id=bad['pending'], action='accept'))
        self.assertIn('请核对要更新或取消的原事项', repr(refused.exception.args))
        self.assertEqual(before, self._raw_rows(f))
        self.assertEqual(store.act(dict(id=bad['pending'], action='dismiss'))['legacy_decision'], 'keep_current')
        self.assertTrue(store.act(dict(id=bad['pending'], action='dismiss'))['replayed'])
        self.assertEqual(store.snapshot()['pending_count'], 0)
        day, task = self._day_row(bad)
        self.assertNotIn('version', task)
        with f.store._db() as c: self.assertEqual(c.execute('SELECT state FROM agent_items WHERE id=?', (bad['pending'],)).fetchone()[0], 'accepted')
        good = self._fold_case('01', legacy=True)
        self.assertNotIn('legacy_review', next(x for x in self._app_store(good['f']).snapshot()['items'] if x['id'] == good['pending']))

    def test_s_legacy_review_applies_through_the_existing_change_contract(self):
        import family_agent
        bad = self._fold_case('02', legacy=True); f = bad['f']; store = self._app_store(f)
        with f.store._db() as c:
            row = c.execute('SELECT updated,plan FROM agent_items WHERE id=?', (bad['pending'],)).fetchone()
            upd = c.execute('SELECT updated FROM task_updates WHERE id=?', (bad['task_id'],)).fetchone()
        with f.app.connect() as c: task = [t for t in f.app.tasks(c) if t['id'] == bad['task_id']][0]
        body = '完成数学《每日练习》第26页第1—3题；第4题不做。\n每题写出算式并验算。\n请家长签字。\n周五交给组长。'
        obj = dict(action='school_change', id=bad['pending'], target_id=bad['task_id'], change='update', title=task['title'], body=body,
                   due=task['agenda']['due_on'], expected_updated=row['updated'], target_version=task['focus']['version'], target_updated=upd['updated'] if upd else '')
        stale = dict(obj, target_version=task['focus']['version'] + 1)
        with self.assertRaises(family_agent.AgentError):
            family_agent.apply_school_change(f.app, store, stale)  # competing version: refused, nothing written
        done = family_agent.apply_school_change(f.app, store, obj)
        self.assertTrue(done['ok'])
        self.assertTrue(family_agent.apply_school_change(f.app, store, obj)['replayed'])  # same key: the original outcome
        with f.app.connect() as c: after = [t for t in f.app.tasks(c) if t['id'] == bad['task_id']][0]
        self.assertIn('交给组长', after['action'])
        snap = store.snapshot()
        self.assertNotIn('legacy_review', next(x for x in snap['items'] if x['id'] == bad['pending']))
        self.assertEqual(snap['pending_count'], 0)

    def test_s_legacy_folded_lines_leave_current_and_previous_lines(self):
        import family_agenda
        for key, review in (('01', False), ('02', True)):
            with self.subTest(key):
                r = self._fold_case(key, legacy=True); f = r['f']
                with f.app.connect() as c: raw = [t for t in f.app.tasks(c) if t['id'] == r['task_id']][0]['action']
                folded = [l for l in raw.splitlines() if l.strip() and l.strip() not in r['before']['action']]
                self.assertTrue(folded)  # the c916 fold appended lines to the raw action (kept as written)
                day = family_agenda.snapshot(f.app, '2026-11-04', '2026-11-06')
                with f.app.connect() as c: tasks = f.app.tasks(c); profile = f.app.profiles(c)[0]
                view = family_agenda.day_view(day['inbox'], tasks, [], profile, '2026-11-04', '2026-11-04', 'wrong')
                row = next(x for g in view['groups'] for x in g['items'] if x.get('task_id') == r['task_id'])
                self.assertFalse(any(l.strip() in '\n'.join(row['lines']) for l in folded), row['lines'])
                self.assertIn('第4题不做', '\n'.join(row['lines']))
                if review:
                    self.assertEqual(row['version']['state'], 'review')
                    self.assertFalse(any(l.strip() in '\n'.join(row['version']['previous']['lines']) for l in folded))
                else:
                    self.assertNotIn('version', row)

    def test_s_manual_same_apply_needs_the_shared_proof(self):
        import family_agent
        for key, proven in (('02', False), ('01', True)):
            with self.subTest(key):
                p = self.FROZEN[key]
                f = self._store('2026-11-04T18:30:00+08:00')
                first = self._ingest(f, 'h-m01', '2026-11-04T15:40:00+08:00', self.ORIGINAL, 'fiction-math')
                fixed = self._ingest(f, 'h-m09', '2026-11-04T17:00:00+08:00', self.CORRECTION, 'fiction-math')
                item = self._save(f, 'p19b-current', *self.CURRENT, '2026-11-06', [(first, self.ORIGINAL), (fixed, self.CORRECTION)], quote=self.ORIGINAL)
                task_id = f.store.act(dict(id=item, action='accept'))['task_id']
                late = self._ingest(f, 'h-m04', '2026-11-04T16:00:00+08:00', p['title_quote'], 'fiction-math')
                pending = self._save(f, 'p19b-late', p.get('task_title') or p['title_quote'], p['task_goal'], p['due'], [(late, p['title_quote'])],
                                     change='same', target=task_id, state='ready', submission=p.get('task_submission', ''), quote=p['title_quote'])
                store = self._app_store(f)
                # An old cached ready brief, as earlier code saved it: the fresh same_basis this real store's school_targets reads
                # for the current task and the original message's real basis, coherent row/expected_updated; so apply_school_same
                # passes its existing CAS/brief/source checks and reaches the shared proof gate itself (nothing mocked).
                with f.store._db() as c:
                    row = dict(c.execute('SELECT * FROM agent_items WHERE id=?', (pending,)).fetchone())
                    evidence, _ = family_agent._school_material(store, c, row)
                    targets = family_agent.school_targets(f.app, store, 'child-1', connection=c, evidence=[e.get('text', '') for e in evidence])
                    current = next(t for t in targets if t['id'] == task_id)
                    self.assertTrue(current.get('same_basis'), 'school_targets gave no same_basis for the current task')
                    plan = json.loads(row['plan']); brief = plan['school_task']
                    brief.update(state='ready', policy=family_agent.SCHOOL_TASK_POLICY, target_id=task_id, target_basis=current['same_basis'],
                                 input_basis=family_agent._school_message_basis(evidence))
                    c.execute('UPDATE agent_items SET plan=? WHERE id=?', (json.dumps(plan, ensure_ascii=False), pending))
                with f.store._db() as c: updated = c.execute('SELECT updated FROM agent_items WHERE id=?', (pending,)).fetchone()[0]
                before = self._raw_rows(f)
                with f.app.connect() as c: task_before = tuple(c.execute('SELECT * FROM manual_tasks WHERE id=?', (task_id,)).fetchone())
                with f.app.connect() as c: self.assertEqual(family_agent._school_same_proof(f.app, c, pending), 'history' if proven else '')
                if proven:  # the gate lets a proven older reminder through; later existing guards may still decide
                    try: family_agent.apply_school_same(f.app, store, pending, updated)
                    except family_agent.AgentError as error: self.assertNotEqual(getattr(error, 'code', ''), 'school_same_unproven')
                else:
                    with self.assertRaises(family_agent.AgentError) as refused:
                        family_agent.apply_school_same(f.app, store, pending, updated)
                    self.assertEqual(refused.exception.code, 'school_same_unproven', repr(refused.exception.args))  # the new gate itself
                    self.assertEqual(before, self._raw_rows(f))  # refused before any write
                    with f.app.connect() as c: self.assertEqual(task_before, tuple(c.execute('SELECT * FROM manual_tasks WHERE id=?', (task_id,)).fetchone()))

    def test_t_legacy_same_original_opens_from_its_task(self):
        import family_agent
        for key in ('01', '02'):
            with self.subTest(key):
                r = self._fold_case(key, legacy=True); f = r['f']; store = self._app_store(f)
                keys = dict(child_id='child-1', source_id=f.source['id'], message_id='h-m04')
                before = self._raw_rows(f)
                view = store.message(dict(keys, task_id=r['task_id']), f.app.upload_info)
                self.assertEqual(view['task_id'], r['task_id'])
                self.assertIn(self.FROZEN[key]['title_quote'], json.dumps(view, ensure_ascii=False))  # the real original words, whole
                self.assertEqual(before, self._raw_rows(f))  # reading writes nothing
                # Only its own raw message, as the source: no quote, file, page or confirmed task scope is claimed for it.
                self.assertEqual(view['action_material'], dict(scoped=False, source_message_only=True, quotes=[]))
                self.assertEqual((view['message']['id'], view['message']['text'], view['message']['time']),
                                 ('h-m04', self.FROZEN[key]['title_quote'], '2026-11-04T16:00:00+08:00'))
                self.assertEqual((view['attachments'], view['unavailable_attachment_ids'], view['pdf_material'], view['material_draft'],
                                  view['pages'], view['nearby_materials']), ([], [], None, None, [], []))
                with f.app.connect() as c:  # the adopted current requirement is not replaced by the older original's own words
                    self.assertEqual([dict(t) for t in f.app.tasks(c) if t['id'] == r['task_id']][0], r['after'])
                for wrong in (dict(keys, message_id='no-such-message', task_id=r['task_id']), dict(keys, task_id='AGENT-000000000000000000000000'),
                              dict(keys, child_id='child-2', task_id=r['task_id'])):
                    with self.assertRaises(family_agent.AgentError):  # unknown message, foreign task, other child: refused, no fallback
                        store.message(wrong, f.app.upload_info)
                day, task = self._day_row(r)  # still classified: true older reminder history, new receiver review
                if key == '01': self.assertNotIn('version', task)
                else: self.assertEqual(task['version']['state'], 'review')
                with f.store._db() as c:  # an unknown read state is never shown as plain, fully read words
                    raw = json.loads(c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (f.source['id'], 'h-m04')).fetchone()[0])
                    c.execute('UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?', (json.dumps(dict(raw, unread=True)), f.source['id'], 'h-m04'))
                with self.assertRaises(family_agent.AgentError) as caught:
                    store.message(dict(keys, task_id=r['task_id']), f.app.upload_info)
                self.assertEqual((caught.exception.status, caught.exception.code), (409, 'school_original_scope_stale'))
                self.assertEqual(store.message(keys, f.app.upload_info)['message']['text'], self.FROZEN[key]['title_quote'])  # the whole original stays readable

    def test_f02_bring_words_keep_their_own_role(self):
        import family_agenda
        meaning = lambda quote: family_agenda.date_meaning(quote, '2026-11-05', '2026-11-04')
        self.assertEqual(meaning('英语：今晚完成《虚构星芽》第7页第1—3题。做完放进英语夹，明早带来。'), 'bring')
        self.assertEqual(meaning('英语《每日练习》见今天这份附件，今晚完成，做完放进英语夹里，明天带来'), 'bring')
        self.assertEqual(meaning('英语：今晚完成《虚构星芽》第8页第1—3题。明早交给英语老师。'), 'handback')
        self.assertEqual(meaning('做完放进英语夹，11月5日前带来。'), 'deadline')
        self.assertEqual(meaning('做完放进英语夹，不用明天带来。'), 'deadline')
        facts = family_agenda.day_facts(dict(due_on='2026-11-05', due_kind='bring', complete_on='2026-11-04', published_on='2026-11-04'),
                                        '2026-11-04', '2026-11-04', True)
        self.assertEqual([(x['kind'], x['label'], x['state']) for x in facts if x['role'] == 'due'], [('bring', '带来', 'next_morning')])
        self.assertEqual([x['value'] for x in facts if x['role'] == 'complete'], ['2026-11-04'])
        old = family_agenda.day_facts(dict(due_on='2026-11-05', due_kind='deadline'), '2026-11-04', '2026-11-04', True)
        self.assertEqual([(x['label'], x['state']) for x in old if x['role'] == 'due'], [('截止', 'next_morning')])

    def test_f02_f03_store_to_day_projection(self):
        import family_agent, family_agenda
        f = self._store('2026-11-04T16:00:00+08:00'); sent = '2026-11-04T16:00:00+08:00'; ids = {}
        for key, title, text, due in (
                ('bring', '英语：完成《虚构星芽》第7页', '英语：今晚完成《虚构星芽》第7页第1—3题。做完放进英语夹，明早带来。', '2026-11-05'),
                ('handback', '英语：完成《虚构星芽》第8页', '英语：今晚完成《虚构星芽》第8页第1—3题。明早交给英语老师。', '2026-11-05'),
                ('unfinished', '数学：完成《虚构数格》第9页', '数学：今晚完成《虚构数格》第9页第1—3题。周五交给老师。', '2026-11-06'),
                ('future-return-only', '数学：交回《虚构数格》第10页', '数学：周五交回《虚构数格》第10页。', '2026-11-06'),
                ('future-completion', '数学：完成《虚构数格》第11页', '数学：明晚完成《虚构数格》第11页。周五交回。', '2026-11-06'),
                ('closed', '数学：完成《虚构数格》第12页', '数学：今晚完成《虚构数格》第12页。周五交给老师。', '2026-11-06'),
                ('completion-unknown', '数学：完成《虚构数格》第13页', '数学：完成《虚构数格》第13页。周五交回。', '2026-11-06')):
            ref = self._ingest(f, key, sent, text, 'fiction-' + key, '虚构任老师')
            ids[key] = f.store.act(dict(id=self._save(f, 'p8-' + key, title, text, due, [(ref, text)], quote=text), action='accept'))['task_id']
        real = _p8_dt.datetime
        class Fixed(real):
            @classmethod
            def now(cls, tz=None):
                value = real(2026, 11, 4, 20, tzinfo=family_agent.TZ)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        with _p8_patch.object(f.app.dt, 'datetime', Fixed):
            f.app.save_task(dict(id=ids['closed'], status='已完成', note='虚构家长已核对完成。'))
        with f.app.connect() as c: tasks = f.app.tasks(c); profile = f.app.profiles(c)[0]
        by = {t['id']: t for t in tasks}
        snapshot = family_agenda.snapshot(f.app, '2026-11-04', '2026-11-06')
        def isolated(key, day='2026-11-05'):
            own = family_agenda._Inbox(x for x in snapshot['inbox'] if x.get('task_id') == ids[key])
            view = family_agenda.day_view(own, tasks, [], profile, day, '2026-11-04', 'wrong')
            return view, [r for g in view['groups'] for r in g['items'] if r.get('task_id') == ids[key]]
        bring = by[ids['bring']]['agenda']
        self.assertEqual((bring['due_kind'], bring['due_on'], bring['complete_on']), ('bring', '2026-11-05', '2026-11-04'))
        self.assertEqual(by[ids['handback']]['agenda']['due_kind'], 'handback')
        row = isolated('bring', '2026-11-04')[1][0]
        self.assertEqual([(x['label'], x['value'], x['state']) for x in row['facts'] if x['role'] == 'due'], [('带来', '2026-11-05', 'next_morning')])
        view, rows = isolated('unfinished')
        self.assertEqual((view['counts']['overdue'], [r['when'] for r in rows]), (1, ['overdue']))
        a = by[ids['unfinished']]['agenda']
        self.assertEqual((a['complete_on'], a['due_on'], a['due_kind']), ('2026-11-04', '2026-11-06', 'handback'))
        self.assertEqual(sorted(x['value'] for x in rows[0]['facts'] if x['role'] in ('complete', 'due')), ['2026-11-04', '2026-11-06'])
        for key in ('future-return-only', 'future-completion', 'completion-unknown'):
            self.assertEqual(isolated(key)[0]['counts']['overdue'], 0, key)
        self.assertEqual(by[ids['completion-unknown']]['agenda']['complete_on'], '')
        view, rows = isolated('closed')
        self.assertEqual(rows, [])
        self.assertNotIn(ids['closed'], [u.get('task_id') for u in view.get('upcoming', [])])


class ReminderRelationProofTests(_p8_unittest.TestCase):
    """M4 relation packet, fictional only: QQ 15:50 and 17:40 adopted on one task, then a WeChat (or same QQ) 17:15 reminder
    whose only words beyond the task's are relation (再提醒一下、不另加题). Real Store save -> snapshot/day_view -> normal
    run_once: one task, its requirements, days and state unchanged, the reminder its own-source history; zero model calls,
    no cursor or retry reset. Every real change still waits for the parent; source identity is never broadened."""
    Q1 = '数学《计算小卡》第4页第1—6题，今晚做完。不用抄题，直接写得数，明天交。'
    WX = '数学《计算小卡》第4页1—6题再提醒一下，今晚做完，明天交，不另加题。'
    Q2 = '计算小卡还是第4页1—6题，不用抄题。做过的就不用再做一遍。'
    CURRENT = ('数学：完成《计算小卡》第4页第1—6题', '今晚完成数学《计算小卡》第4页第1—6题。\n不用抄题，直接写得数。\n明天交。')
    QQ = dict(id='synthetic-qq', platform='qq', child_id='child-1', name='虚构QQ群', cursor='10', enabled=True)
    WXS = dict(id='synthetic-wx', platform='wechat', child_id='child-1', name='虚构微信群', cursor='10', enabled=True)
    _store = Phase8WholeDayStoreTests._store
    _save = Phase8WholeDayStoreTests._save
    _state = staticmethod(Phase8WholeDayStoreTests._state)
    _raw_rows = Phase8WholeDayStoreTests._raw_rows
    _app_store = Phase8WholeDayStoreTests._app_store

    def _put(self, f, source, key, time, text, sender_id, sender='虚构数学老师'):
        f.p8_captures = getattr(f, 'p8_captures', 0) + 1
        cursors, latest = f.__dict__.setdefault('relation_cursors', {}), f.__dict__.setdefault('relation_latest', {})
        latest[source['id']] = max(latest.get(source['id'], ''), time)
        f.store.ingest(dict(source_id=source['id'], expected_cursor=cursors.get(source['id'], source['cursor']), cursor=key,
                            checked_at=(f.now + _p8_dt.timedelta(seconds=f.p8_captures)).isoformat(), last_message_time=latest[source['id']],
                            error='', messages=[dict(id=key, time=time, kind='text', sender=sender, sender_id=sender_id, unread=False,
                                                     message_order='1', text=text)]))
        cursors[source['id']] = key
        return 'message:' + source['id'] + ':' + key

    def _late(self, *, text=None, cross=True, sender='虚构数学老师', change='same'):
        f = self._store('2026-11-04T18:30:00+08:00')
        (f.data / 'agent.json').write_text(json.dumps({'enabled': True, 'sources': [self.QQ, self.WXS]}))
        first = self._put(f, self.QQ, 'r-q1', '2026-11-04T15:50:00+08:00', self.Q1, 'synthetic-math-qq')
        later = self._put(f, self.QQ, 'r-q2', '2026-11-04T17:40:00+08:00', self.Q2, 'synthetic-math-qq')
        item = self._save(f, 'relation-current', *self.CURRENT, '2026-11-05', [(first, self.Q1), (later, self.Q2)], quote=self.Q1)
        task_id = f.store.act(dict(id=item, action='accept'))['task_id']
        with f.app.connect() as c: before = [t for t in f.app.tasks(c) if t['id'] == task_id][0]
        said = text or self.WX
        source, sender_id = (self.WXS, 'synthetic-math-wx') if cross else (self.QQ, 'synthetic-math-qq')
        late = self._put(f, source, 'r-w1', '2026-11-04T17:15:00+08:00', said, sender_id, sender)
        pending = self._save(f, 'relation-late', '数学：完成《计算小卡》第4页1—6题', said, '2026-11-05', [(late, said)], change=change,
                             target=task_id, state='review', reason='虚构：模型认为是同一事项的再次提醒。', quote=said)
        # As the earlier normal round that saved these cards leaves them: its messages are processed (a direct _save does not mark them).
        with f.store._db() as c: c.execute('UPDATE agent_messages SET processed=1 WHERE source_id IN (?,?)', (self.QQ['id'], self.WXS['id']))
        return dict(f=f, task_id=task_id, before=before, late=late, pending=pending, said=said, source=source)

    def _read(self, r):
        import family_agenda
        f = r['f']; snapshot = family_agenda.snapshot(f.app, '2026-11-04', '2026-11-05')
        with f.app.connect() as c: tasks = f.app.tasks(c); profile = f.app.profiles(c)[0]
        row = next(x for x in snapshot['inbox'] if x.get('kind') == 'task' and x.get('task_id') == r['task_id'])
        view = family_agenda.day_view(snapshot['inbox'], tasks, [], profile, '2026-11-04', '2026-11-04', 'wrong')
        return dict(snapshot=snapshot, row=row, after=[t for t in tasks if t['id'] == r['task_id']][0],
                    shown=[x for g in view['groups'] for x in g['items'] if x.get('task_id') == r['task_id']])

    def _is_history(self, r):
        seen = self._read(r); row = seen['row']
        self.assertEqual(self._state(r['before']), self._state(seen['after']))
        self.assertNotIn('version', row)
        self.assertEqual(row['title'], self.CURRENT[0])
        for words in ('第4页第1—6题', '不用抄题', '直接写得数', '今晚', '明天交'): self.assertIn(words, row['title'] + '\n' + row['body'])
        own = [p for p in row['agenda']['publications'] if p['ref'] == r['late']]
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0].get('source_name'), r['source']['name'])
        self.assertNotIn(r['pending'], [x['id'] for x in seen['snapshot']['inbox']])
        self.assertEqual(len(seen['shown']), 1)
        self.assertNotIn('version', seen['shown'][0])
        snap = self._app_store(r['f']).snapshot()
        self.assertEqual(snap['pending_count'], 0)
        item = next((x for x in snap['items'] if x['id'] == r['pending']), None)
        if item is not None and item['state'] == 'pending': self.assertEqual(item['historical']['task_id'], r['task_id'])

    def test_late_relation_only_reminder_is_history_through_store_and_normal_tick(self):
        import family_agent
        for cross, change in ((True, 'same'), (False, 'same'), (True, 'update')):
            with self.subTest(cross=cross, change=change):
                r = self._late(cross=cross, change=change); f = r['f']
                self._is_history(r)
                rows = self._raw_rows(f)
                with f.store._db() as c:
                    stored = json.loads(c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (r['source']['id'], 'r-w1')).fetchone()[0])
                self.assertEqual((stored['text'], stored['time'], stored['sender']), (r['said'], '2026-11-04T17:15:00+08:00', '虚构数学老师'))
                # The saved pending card continues in the ordinary background tick, twice: nothing asked of the model, no row
                # rewritten (state, plan, evidence, attempts and cursors as saved), and a reopened Store reads the same history.
                ticks = []
                with _p8_patch.object(family_agent.family_llm, '_chat_json', side_effect=AssertionError('no model call')) as model:
                    for minutes in (7, 14):
                        result = family_agent.run_once(f.app, f.now + _p8_dt.timedelta(minutes=minutes))
                        self.assertEqual((result.get('failed', 0), result.get('created', 0)), (0, 0), result)
                        ticks.append(self._raw_rows(f))
                model.assert_not_called()
                self.assertEqual(ticks[0], ticks[1])  # a repeated tick changes nothing
                self.assertEqual(rows[1], ticks[1][1])  # originals, their processed marks and cursors as saved
                card = {x[0]: x for x in ticks[1][0]}[r['pending']]
                # The card stays as saved, or the ordinary fold binds it to this same task as provenance; never a second task.
                self.assertTrue(card == {x[0]: x for x in rows[0]}[r['pending']] or (card[1], card[5]) == ('accepted', r['task_id']), card)
                # Every other card as saved; a fold may only add its school_folded provenance entry to the adopted card's plan.
                def plain(x):
                    plan = json.loads(x[2]); plan.pop('school_folded', None)
                    return (x[0], x[1], plan, x[3], x[5])
                self.assertEqual([plain(x) for x in ticks[1][0] if x[0] != r['pending']], [plain(x) for x in rows[0] if x[0] != r['pending']])
                self._is_history(r)

    def test_every_real_change_or_unproven_identity_still_waits_for_the_parent(self):
        for name, kwargs in (
                ('new count', dict(text='数学《计算小卡》第4页1—8题再提醒一下，今晚做完，明天交，不另加题。')),
                ('excused copy now required', dict(text='数学《计算小卡》第4页1—6题再提醒一下，今晚做完，要抄题，明天交，不另加题。')),
                ('relation words joined to a new action', dict(text='数学《计算小卡》第4页1—6题再提醒一下，今晚做完，明天交，不另加题但要订正。')),
                ('extra round', dict(text='数学《计算小卡》第4页1—6题再提醒一下，今晚做完，明天交，不另加题，再做一轮。')),
                ('handback moved', dict(text='数学《计算小卡》第4页1—6题再提醒一下，今晚做完，后天交，不另加题。')),
                ('new signer', dict(text='数学《计算小卡》第4页1—6题再提醒一下，今晚做完，请家长签字，明天交，不另加题。')),
                ('new standard', dict(text='数学《计算小卡》第4页1—6题再提醒一下，今晚做完，用红笔写出算式，明天交，不另加题。')),
                ('real cancellation', dict(text='数学《计算小卡》第4页1—6题今晚不用做了。')),
                ('denied unit the reminder does not restate', dict(text='数学《计算小卡》再提醒一下，今晚做完，明天交，不另加题。')),
                ('another publisher name on the other channel', dict(sender='虚构英语老师'))):
            with self.subTest(name):
                r = self._late(**kwargs); seen = self._read(r)
                self.assertEqual(self._state(r['before']), self._state(seen['after']))
                self.assertIn('version', seen['row'])
                self.assertEqual(seen['row']['version']['state'], 'review')
                self.assertEqual(seen['row']['title'], self.CURRENT[0])
                snap = self._app_store(r['f']).snapshot()
                self.assertNotIn('historical', next(x for x in snap['items'] if x['id'] == r['pending']))

    NEW = '数学《计算小卡》第4页1—6题再提醒一下，今晚做完，要抄题，明天交，不另加题。'

    def _later(self, text, state='review'):
        # Root's polarity case: the same QQ publisher's 15:50 original adopted, its 18:15 notice saved after as a same card.
        f = self._store('2026-11-04T18:30:00+08:00')
        (f.data / 'agent.json').write_text(json.dumps({'enabled': True, 'sources': [self.QQ, self.WXS]}))
        first = self._put(f, self.QQ, 'p-q1', '2026-11-04T15:50:00+08:00', self.Q1, 'synthetic-math-qq')
        item = self._save(f, 'polarity-current', *self.CURRENT, '2026-11-05', [(first, self.Q1)], quote=self.Q1)
        task_id = f.store.act(dict(id=item, action='accept'))['task_id']
        with f.app.connect() as c: before = [t for t in f.app.tasks(c) if t['id'] == task_id][0]
        late = self._put(f, self.QQ, 'p-q2', '2026-11-04T18:15:00+08:00', text, 'synthetic-math-qq')
        pending = self._save(f, 'polarity-late', '数学：完成《计算小卡》第4页1—6题', text, '2026-11-05', [(late, text)], change='same',
                             target=task_id, state=state, reason='虚构：模型认为是同一事项的再次提醒。', quote=text)
        with f.store._db() as c: c.execute('UPDATE agent_messages SET processed=1 WHERE source_id IN (?,?)', (self.QQ['id'], self.WXS['id']))
        return dict(f=f, task_id=task_id, before=before, late=late, first=first, pending=pending, said=text, source=self.QQ)

    def _tick(self, r):
        # The ordinary background: the school refresh, then two run_once rounds; never a model call.
        import family_agent
        f = r['f']
        with _p8_patch.object(family_agent.family_llm, '_chat_json', side_effect=AssertionError('no model call')) as model:
            family_agent._refresh_school(f.app, self._app_store(f), f.now, 0)
            for minutes in (7, 14):
                result = family_agent.run_once(f.app, f.now + _p8_dt.timedelta(minutes=minutes))
                self.assertEqual((result.get('failed', 0), result.get('created', 0)), (0, 0), result)
        model.assert_not_called()
        with f.store._db() as c: return tuple(c.execute('SELECT state,task_id FROM agent_items WHERE id=?', (r['pending'],)).fetchone())

    def test_a_later_reminder_reversing_a_step_stays_a_visible_review_through_refresh_and_run_once(self):
        for name, text in (
                ('excused copy now required', self.NEW),
                ('excused copy required without a modal', '数学《计算小卡》第4页1—6题再提醒一下，今晚做完，抄题，明天交，不另加题。'),
                ('required handback now excused', '数学《计算小卡》第4页1—6题再提醒一下，今晚做完，不用交，不另加题。'),
                ('relation words and a reversed step in one clause', '数学《计算小卡》第4页1—6题再提醒一下，今晚做完，明天交，不另加题要抄题。')):
            for state in ('review', 'ready'):
                with self.subTest(name, state=state):
                    r = self._later(text, state)
                    for turn in ('saved', 'ticked'):
                        seen = self._read(r)
                        self.assertEqual(self._state(r['before']), self._state(seen['after']))
                        self.assertEqual((seen['row'].get('version') or {}).get('state'), 'review', turn)
                        self.assertEqual(seen['row']['title'], self.CURRENT[0])
                        self.assertIn('不用抄题', seen['row']['body'])
                        shown = json.dumps(seen['row'], ensure_ascii=False)
                        self.assertIn(r['first'], shown); self.assertIn(r['late'], shown)
                        snap = self._app_store(r['f']).snapshot()
                        card = next(x for x in snap['items'] if x['id'] == r['pending'])
                        self.assertNotIn('historical', card); self.assertEqual(snap['pending_count'], 1)
                        if turn == 'saved': self.assertEqual(self._tick(r)[0], 'pending')

    def test_a_later_reminder_restating_the_same_exemption_is_still_the_same_affair(self):
        r = self._later('数学《计算小卡》第4页1—6题再提醒一下，今晚做完，不用抄题，明天交，不另加题。')
        seen = self._read(r)
        self.assertNotIn('version', seen['row']); self.assertEqual(self._state(r['before']), self._state(seen['after']))
        self.assertEqual(self._tick(r), ('accepted', r['task_id']))
        seen = self._read(r); before, after = self._state(r['before']), self._state(seen['after'])
        self.assertNotIn('version', seen['row'])
        # A later proven same reminder is provenance only (canonical requirements stay): title, action, status and every role
        # date stay exactly, while its own original stays independently readable: its message ref and text in the task's
        # sources, its own 18:15 sending time and text in its stored message, and its merge receipt on its own row.
        self.assertEqual(before, after)
        self.assertNotIn('18:15', after[1]); self.assertNotIn('再提醒一下', after[1])
        f = r['f']; ref = 'message:%s:p-q2' % self.QQ['id']
        with f.store._db() as c:
            task = dict(c.execute('SELECT * FROM manual_tasks WHERE id=?', (r['task_id'],)).fetchone())
            row = dict(c.execute('SELECT * FROM agent_items WHERE id=?', (r['pending'],)).fetchone())
            sent = json.loads(c.execute('SELECT payload FROM agent_messages WHERE source_id=? AND id=?', (self.QQ['id'], 'p-q2')).fetchone()[0])
        self.assertIn(ref + '\n' + r['said'], task['source'])
        self.assertEqual((sent['time'], sent['text']), ('2026-11-04T18:15:00+08:00', r['said']))
        plan = json.loads(row['plan'])
        self.assertEqual((row['state'], row['task_id'], plan['school_same_receipt']['proof'], json.loads(row['evidence'])[0]['ref']),
                         ('accepted', r['task_id'], 'same', ref))
        # Reopened and ticked again: the same one task, no model call, nothing moves.
        self.assertEqual(self._tick(r), ('accepted', r['task_id']))
        again = self._read(r); self.assertEqual(self._state(again['after']), after); self.assertNotIn('version', again['row'])
        with f.app.connect() as c: self.assertEqual(sum(1 for t in f.app.tasks(c) if t['id'] == r['task_id']), 1)

    def test_step_polarity_is_read_per_step_never_by_word_overlap(self):
        import family_agent
        flipped = family_agent._school_polarity_flipped
        for said, facts in (('要抄题', '不用抄题'), ('抄题', '不用抄题'), ('要录音', '不用录音'), ('不用上传', '拍照上传'),
                            ('不需要再打印', '打印出来'), ('打印出来', '无需打印'), ('请家长签字', '不用家长签字'),
                            ('暂不要求家长签字', '家长签字'), ('不另加题要抄题', '不用抄题'), ('要贴红标', '不用贴红标'),
                            ('别忘了交', '不用交')):
            with self.subTest(said=said, facts=facts): self.assertTrue(flipped(said, facts))
        for said, facts in (('不用抄题', '不用抄题，直接写得数'), ('明天交', '明天交'), ('家长不用签字', '不用家长签字'),
                            ('今晚做完', '不用抄题'), ('不用背诵', '朗读两遍'), ('回执参加、不参加都交', '回执周五交班主任'),
                            ('不会的题抄三遍', '不会的题抄三遍'), ('别忘了交', '明天交'), ('周五别忘交签好字的回执', '周五交回执，家长签字'),
                            ('抄写生字', '抄写生字，不用抄题'), ('无需上传', '无需上传，明天带来原卡'), ('明天带来原卡', '无需上传，明天带来原卡')):
            with self.subTest(said=said, facts=facts): self.assertFalse(flipped(said, facts))
        facts = self.CURRENT[0] + '\n' + self.CURRENT[1] + '\n' + self.Q1
        self.assertTrue(family_agent._school_restated_reason(family_agent._school_relation_body(self.NEW)[0], facts, self.CURRENT[0]))
        self.assertFalse(family_agent._school_restated_reason(family_agent._school_relation_body(self.WX)[0], facts + '\n' + self.Q2, self.CURRENT[0]))

    # Root's units round, fictional only: an unlisted step reversed, an effective version superseding a range, an unchanged one.
    ART = ('美术《色彩观察卡》今晚完成A栏，不用贴红标，明天带来。', '美术《色彩观察卡》今晚完成A栏，要贴红标，明天带来。再提醒一下，不另加作业。',
           ('美术：完成《色彩观察卡》A栏', '今晚完成美术《色彩观察卡》A栏。\n不用贴红标。\n明天带来。'))
    SCI = ('科学《观察卡》今晚填写三项观察记录，无需上传，明天带来原卡。', '科学《观察卡》今晚填写三项观察记录，无需上传，明天带来原卡。再提醒一下，不另加任务。',
           ('科学：填写《观察卡》三项观察记录', '今晚填写科学《观察卡》三项观察记录。\n无需上传。\n明天带来原卡。'))
    M0 = '数学《计算小卡》第4页第1—4题，今晚做完。不用抄题，直接写得数，明天交。'
    MFIX = '只做第1—3题，第4题不做。今晚做完，不用抄题、直接写得数、明天交都不变。'
    MREM = '数学《计算小卡》第4页第1—4题，今晚做完，不用抄题，直接写得数，明天交。再提醒一下，不另加题。'
    MCUR = ('数学：完成《计算小卡》第4页第1—3题', '今晚完成数学《计算小卡》第4页第1—3题；第4题不做。\n不用抄题，直接写得数。\n明天交。')

    X02 = '数学《计算小卡》第4页，第4题也做，今晚做完，明天交。再提醒一下，不另加题。'
    U13 = '数学《计算小卡》第4页第1—3题，第4题不做，今晚做完，不用抄题，直接写得数，明天交。再提醒一下，不另加题。'

    def _units(self, original, current, reminder, sent, fix=False, title=None):
        import family_agent
        f = self._store('2026-11-04T18:30:00+08:00')
        (f.data / 'agent.json').write_text(json.dumps({'enabled': True, 'sources': [self.QQ, self.WXS]}))
        first = self._put(f, self.QQ, 'u-1', '2026-11-04T15:40:00+08:00' if fix else '2026-11-04T15:50:00+08:00', original, 'synthetic-math-qq')
        start = ('数学：完成《计算小卡》第4页第1—4题', '今晚完成数学《计算小卡》第4页第1—4题。\n不用抄题，直接写得数。\n明天交。') if fix else current
        item = self._save(f, 'u-current', *start, '2026-11-05', [(first, original)], quote=original)
        task_id = f.store.act(dict(id=item, action='accept'))['task_id']
        refs = [first]
        if fix:  # the teacher's 17:00 correction, accepted through the parent's ordinary school change
            fixed = self._put(f, self.QQ, 'u-2', '2026-11-04T17:00:00+08:00', self.MFIX, 'synthetic-math-qq'); refs.append(fixed)
            change = self._save(f, 'u-fix', current[0], self.MFIX, '2026-11-05', [(fixed, self.MFIX)], change='update', target=task_id, state='review', quote=self.MFIX)
            with f.app.connect() as c:
                task = next(t for t in f.app.tasks(c) if t['id'] == task_id); up = c.execute('SELECT updated FROM task_updates WHERE id=?', (task_id,)).fetchone()
                row = c.execute('SELECT updated FROM agent_items WHERE id=?', (change,)).fetchone()
            family_agent.apply_school_change(f.app, f.store, dict(action='school_change', id=change, target_id=task_id, change='update', title=current[0], body=current[1],
                                             due='2026-11-05', expected_updated=row['updated'], target_version=task['focus']['version'],
                                             target_updated=up['updated'] if up else ''), school_auto=False)
        with f.app.connect() as c: before = [t for t in f.app.tasks(c) if t['id'] == task_id][0]
        late = self._put(f, self.QQ, 'u-3', sent, reminder, 'synthetic-math-qq')
        # The reply restates the reminder's own title, as a model reply does (第1—4题 for the math reminder).
        title = title or ('数学：完成《计算小卡》第4页第1—4题' if fix else current[0])
        pending = self._save(f, 'u-late', title, reminder, '2026-11-05', [(late, reminder)], change='same', target=task_id, state='review', quote=reminder)
        with f.store._db() as c: c.execute('UPDATE agent_messages SET processed=1 WHERE source_id IN (?,?)', (self.QQ['id'], self.WXS['id']))
        return dict(f=f, task_id=task_id, before=before, late=late, first=first, refs=refs, pending=pending, said=reminder, source=self.QQ)

    def test_units_effective_version_and_content_polarity_through_store_refresh_and_run_once(self):
        cases = (('unlisted step reversed', (self.ART[0], self.ART[2], self.ART[1], '2026-11-04T18:15:00+08:00'), {}, 'review'),
                 ('newer reminder of the superseded range', (self.M0, self.MCUR, self.MREM, '2026-11-04T18:00:00+08:00'), dict(fix=True), 'review'),
                 ('older reminder of the superseded range', (self.M0, self.MCUR, self.MREM, '2026-11-04T16:00:00+08:00'), dict(fix=True), 'history'),
                 ('unchanged with its own exemption', (self.SCI[0], self.SCI[2], self.SCI[1], '2026-11-04T18:15:00+08:00'), {}, 'same'),
                 ('newer reminder making the excused 4th required', (self.M0, self.MCUR, self.X02, '2026-11-04T18:00:00+08:00'),
                  dict(fix=True, title='数学：《计算小卡》第4页第4题也做'), 'review'),
                 ('newer unchanged reminder of the current 1—3 and 4th excused', (self.M0, self.MCUR, self.U13, '2026-11-04T18:00:00+08:00'),
                  dict(fix=True, title='数学：完成《计算小卡》第4页第1—3题'), 'same'))
        for name, args, kwargs, expected in cases:
            with self.subTest(name):
                r = self._units(*args, **kwargs); before = self._state(r['before'])
                for turn in ('saved', 'ticked'):
                    seen = self._read(r); row = seen['row']; after = self._state(seen['after'])
                    snap = self._app_store(r['f']).snapshot()
                    card = next((x for x in snap['items'] if x['id'] == r['pending']), None)
                    if expected == 'review':
                        self.assertEqual(before, after)
                        self.assertEqual((row.get('version') or {}).get('state'), 'review', turn)
                        self.assertEqual(snap['pending_count'], 1); self.assertNotIn('historical', card)
                        shown = json.dumps(row, ensure_ascii=False)
                        for ref in r['refs'] + [r['late']]: self.assertIn(ref, shown)
                    else:
                        # A same card waits for the ordinary fold (only history is answered on read); after the tick none is left.
                        self.assertNotIn('version', row, turn); self.assertEqual(snap['pending_count'], 1 if expected == 'same' and turn == 'saved' else 0)
                        self.assertEqual(before[:1] + before[2:], after[:1] + after[2:])
                        self.assertTrue(after[1].startswith(before[1]), after[1])
                        if expected == 'history': self.assertEqual(before, after)
                        self.assertIn(r['late'], [p['ref'] for p in row['agenda']['publications']])
                    if kwargs.get('fix'): self.assertIn('第1—3题', after[1]); self.assertIn('第4题不做', after[1])
                    if name.startswith('unchanged'): self.assertIn('无需上传', after[1])
                    if turn == 'saved':
                        state = self._tick(r)
                        if expected == 'review': self.assertEqual(state[0], 'pending')
                        else: self.assertEqual(state, ('accepted', r['task_id']))

    def test_unit_polarity_is_bound_to_its_own_step(self):
        import family_agent
        pol = lambda text, g=-1: [u[4] for u in family_agent._school_units(text, True).get(len(family_agent._SCHOOL_UNIT_STEPS) + g if g < 0 else g, [])]
        self.assertEqual(pol('第4题不做'), [False]); self.assertEqual(pol('第4题也做'), [True]); self.assertEqual(pol('只做第1—3题'), [True])
        self.assertEqual(pol('《不必赶路》今晚读两遍', 1), [True]); self.assertEqual(pol('秋游回执参加、不参加都交', 0), [True])
        self.assertEqual(pol('周五别忘交', 0), [True]); self.assertEqual(pol('不用把题目抄下来', 9), [None])
        self.assertTrue(family_agent._school_units_differ('第4题也做', self.MCUR[0] + '\n' + self.MCUR[1]))
        self.assertFalse(family_agent._school_units_differ('第4题不做，今晚做完', self.MCUR[0] + '\n' + self.MCUR[1]))

    def test_the_relation_unit_reads_only_a_restated_denied_count_unit(self):
        import family_agent, family_agenda
        self.assertEqual(family_agent._school_relation_clause('不另加题'), (True, '题'))
        self.assertEqual(family_agent._school_relation_clause('不另加两题'), (False, ''))
        self.assertEqual(family_agent._school_relation_clause('不另加题但要订正'), (False, ''))
        body, kept = family_agent._school_relation_body(self.WX)
        self.assertEqual(kept, ['不另加题']); self.assertNotIn('不另加题', body); self.assertIn('再提醒一下', body)
        self.assertIn('不另加题', family_agent._school_relation_body('数学《计算小卡》再提醒一下，今晚做完，不另加题。')[0])
        basis = self.Q1 + '\n' + self.Q2
        self.assertTrue(family_agenda._restatement_covered(self.WX, basis))
        self.assertFalse(family_agenda._restatement_covered(self.WX.replace('1—6题', '1—8题'), basis))
        self.assertFalse(family_agenda._restatement_covered(self.WX.replace('不另加题', '不另加题但要订正'), basis))


if __name__ == '__main__':
    import sys
    if sys.argv[1:2] == ['--serve-actual']:
        serve_actual(int(sys.argv[2]))
    elif sys.argv[1:2] == ['--serve-actual-saved']:
        serve_actual(int(sys.argv[2]), OLD_GUARDS)
    else:
        unittest.main()

"""Synthetic regressions for daily-list deduplication, batched projection queries, overdue family reviews,
and all-subject (Chinese/English/Math) wrong-question remediation + diagnosis loop.
All children, records and tasks are fictional; no network, model call or real household data."""
import datetime as dt
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
import family_agenda
import family_remediation
import family_taxonomy


NOW = dt.datetime(2026, 11, 10, 18, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
DOCS = {
    '家庭运行规则.md': '| child-1 | 示例甲 | — | 11岁 | 六年级 |\n| child-2 | 示例乙 | — | 9岁 | 四年级 |\n',
    '跟踪台账.md': (
        '| T01 | 示例甲 | 英语：朗读第3课 | 2026-11-10 | 待跟进 | 虚构学校通知 | 朗读第3课2遍 |\n'
        '| T02 | 示例甲 | 语文：古诗默写 | 2026-11-10 | 待跟进 | 虚构学校通知 | 默写《静夜思》并核对 |\n'
    ),
    '学习与成长.md': '全虚构优化验收。',
    '消息来源.md': '',
}


class Frozen(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        v = NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)
        return cls(v.year, v.month, v.day, v.hour, v.minute, v.second, tzinfo=v.tzinfo)


class DailyClarityTests(unittest.TestCase):
    def test_count_and_signature_and_salutation_dedup_preserve_guards(self):
        # 2遍 vs 两遍 deduplicates into one line; different counts (2遍 vs 3遍) stay distinct.
        lines = family_agenda.action_lines(
            '英语：完成《每日练习》',
            '请同学们完成英语《每日练习》。\n各读2遍。\n补充要求：各读两遍。\n需家长签字。\n请家长签字。',
            complete_on='2026-11-10',
        )
        self.assertEqual(sum('读' in x for x in lines), 1, lines)
        self.assertEqual(sum('签字' in x for x in lines), 1, lines)
        self.assertFalse(any('请同学们' in x for x in lines), lines)

        distinct = family_agenda.action_lines(
            '语文：朗读课文',
            '第一段读2遍。\n第二段读3遍。\n不用录音。',
            complete_on='2026-11-10',
        )
        self.assertTrue(any('2遍' in x for x in distinct) and any('3遍' in x for x in distinct), distinct)
        self.assertTrue(any('不用录音' in x for x in distinct), distinct)

        # Parent actor is never stripped as a student salutation.
        parent_line = family_agenda.action_lines(
            '家长填写回执',
            '家长填写回执并明天交给班主任。',
            complete_on='2026-11-10',
        )
        self.assertTrue(any('班主任' in x for x in parent_line), parent_line)


class LearningLoopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='synthetic-learning-loop-')
        self.data = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(dt, 'datetime', Frozen),
            mock.patch.dict(os.environ, {'FAMILY_DATA': self.tmp.name, 'FAMILY_TAXONOMY_DIR': str(self.data / 'no-pack')}),
            mock.patch.multiple(app, DATA=self.data, DB=self.data / 'family.sqlite3', read=lambda name: DOCS.get(name, '')),
            mock.patch.object(app.family_llm, '_chat_json', side_effect=AssertionError('no model call')),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        while self.patches:
            self.patches.pop().stop()
        self.tmp.cleanup()

    def test_tasks_batched_queries_and_single_child_day_view(self):
        # Create 30 manual tasks and verify app.tasks() does not perform N per-task scans on records.
        with app.connect() as c:
            for i in range(30):
                c.execute(
                    'INSERT INTO manual_tasks VALUES (?,?,?,?,?,?,?)',
                    (f'M{i:02d}', '示例甲', f'虚构事项{i}', '2026-11-10', '待跟进', '家长录入', f'完成第{i}题'),
                )
        app.save_record(dict(child='示例乙', day='2026-11-10', category='学习进展', subject='英语',
                             title='示例乙错题', note='题面：apple拼写\n学生原答：aple', source='错题照片核对'))
        with app.connect() as c:
            sql = []
            c.set_trace_callback(sql.append)
            ts = app.tasks(c)
            c.set_trace_callback(None)
        self.assertGreaterEqual(len(ts), 32)
        record_scans = [s for s in sql if 'FROM records' in s]
        self.assertLessEqual(len(record_scans), 2, record_scans)

        view = app.day_view('child-1', '2026-11-10')
        self.assertNotIn('示例乙错题', json.dumps(view, ensure_ascii=False))
        # Read-only guarantee: no calendar/topic/diagnoses tables created on read.
        with sqlite3.connect(app.DB) as c:
            created = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name IN ('calendar_events','topic_links','diagnoses')")}
        self.assertEqual(created, set())

    def test_all_subject_spaced_review_defer_complete_remediate_and_diagnosis_view(self):
        # 1) Create English (linked to T01) and Chinese (standalone) wrong questions.
        fb = app.save_task_feedback(dict(task_id='T01', child='示例甲', day='2026-11-08', note='听写错词', request_key='loop-fb-00000001'))
        w_en = app.save_record(dict(
            child='示例甲', day='2026-11-08', category='学习进展', subject='英语',
            title='错题：under 拼写', note='题面：看图写单词 under\n学生原答：undre\n可见订正/正确答案：under',
            source='错题照片核对', related_record_id=fb['record_id'], followup_kind='补充观察',
        ))['record_id']
        w_cn = app.save_record(dict(
            child='示例甲', day='2026-11-08', category='学习进展', subject='语文',
            title='错题：默写错字', note='题面：默写《静夜思》\n学生原答：低头思古乡\n可见订正/正确答案：低头思故乡',
            source='错题照片核对',
        ))['record_id']

        day0 = app.day_view('child-1', '2026-11-10')
        wrong_items = {x['id']: x for g in day0['wrong'] for x in g['items']}
        self.assertTrue(wrong_items[w_en]['basis'])
        self.assertTrue(wrong_items[w_cn]['basis'])
        self.assertEqual(wrong_items[w_en]['task_id'], 'T01')

        # 2) Schedule an overdue English review (2026-11-09) and today's Chinese review (2026-11-10) using day_view basis.
        ev_en_id = '1' * 32
        ev_cn_id = '2' * 32
        store = app.calendar_store()
        store.save(dict(
            id=ev_en_id, version=0, child_ids=['child-1'], title='家庭复习：错题：under 拼写', category='study',
            day='2026-11-09', start_time='', end_time='', location='', note='间隔复测', status='confirmed',
            repeat='none', until='',
            review=dict(child_id='child-1', record_id=w_en, topic_id='', task_id='T01', basis=wrong_items[w_en]['basis']),
        ), app.calendar_review_check)
        store.save(dict(
            id=ev_cn_id, version=0, child_ids=['child-1'], title='家庭复习：错题：默写错字', category='study',
            day='2026-11-10', start_time='19:30', end_time='', location='', note='间隔复测', status='confirmed',
            repeat='none', until='',
            review=dict(child_id='child-1', record_id=w_cn, topic_id='', task_id='', basis=wrong_items[w_cn]['basis']),
        ), app.calendar_review_check)

        # 3) Save a Chinese diagnosis with a due 7-day re-check (including % and 已掌握 in model prose to test sanitization).
        with app.connect() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS diagnoses (
                id INTEGER PRIMARY KEY, child_id TEXT NOT NULL, subject TEXT NOT NULL, created TEXT NOT NULL,
                evidence_hash TEXT NOT NULL, payload TEXT NOT NULL, superseded TEXT)''')
            payload = dict(
                diagnosis=dict(
                    summary='默写易混同音字，准确率80%，部分已掌握。',
                    uncertainties=[],
                    knowledge_components=[dict(
                        name='古诗同音字辨析', error_type='同音字混淆', misconception='故与古混淆',
                        status='有支持', evidence=[f'record:{w_cn}'], suggestion='听写后遮盖再默写一次',
                        review_on='2026-11-10',
                    )],
                ),
                evidence=[dict(ref=f'record:{w_cn}', kind='wrong_question', day='2026-11-08', subject='语文', title='错题：默写错字')],
            )
            c.execute('INSERT INTO diagnoses(child_id,subject,created,evidence_hash,payload,superseded) VALUES(?,?,?,?,?,NULL)',
                      ('child-1', '语文', '2026-11-08T20:00:00+08:00', 'h', json.dumps(payload, ensure_ascii=False)))

        # 4) Verify day_view and snapshot today_view surface overdue + today reviews and sanitized subject diagnosis identically, with 0 DB writes.
        app.snapshot()
        before_hash = hashlib.sha256(Path(app.DB).read_bytes()).hexdigest()
        day1 = app.day_view('child-1', '2026-11-10')
        snap1 = app.snapshot()
        self.assertEqual(hashlib.sha256(Path(app.DB).read_bytes()).hexdigest(), before_hash)
        self.assertEqual(day1['due_reviews'], snap1['today_view']['child-1']['due_reviews'])
        self.assertEqual([r['id'] for r in day1['due_reviews']], [ev_en_id, ev_cn_id])
        self.assertTrue(day1['due_reviews'][0]['overdue'])
        self.assertEqual(day1['due_reviews'][0]['days_overdue'], 1)
        self.assertEqual(day1['due_reviews'][0]['review']['basis_state'], 'current')
        self.assertFalse(day1['due_reviews'][1]['overdue'])

        learning_json = json.dumps(day1['learning'], ensure_ascii=False)
        self.assertNotIn('%', learning_json)
        self.assertNotIn('已掌握', learning_json)
        self.assertIn('语文', day1['learning']['subject_diagnoses'])
        self.assertEqual(day1['learning']['diagnosis_due'][0]['record_id'], w_cn)

        # 5) Defer overdue English review to tomorrow (2026-11-11) and mark Chinese review completed.
        en_due = day1['due_reviews'][0]
        store.save(dict(
            id=en_due['id'], version=en_due['version'], child_ids=en_due['child_ids'], title=en_due['title'],
            category='study', day='2026-11-11', start_time='', end_time='', location='', note=en_due['note'],
            status='confirmed', repeat='none', until='',
            review={k: en_due['review'][k] for k in ('child_id', 'record_id', 'topic_id', 'task_id', 'basis')},
        ), app.calendar_review_check)
        cn_due = day1['due_reviews'][1]
        store.save(dict(
            id=cn_due['id'], version=cn_due['version'], child_ids=cn_due['child_ids'], title=cn_due['title'],
            category='study', day=cn_due['day'], start_time=cn_due['start_time'], end_time='', location='',
            note=cn_due['note'], status='completed', repeat='none', until='',
            review={k: cn_due['review'][k] for k in ('child_id', 'record_id', 'topic_id', 'task_id', 'basis')},
        ), app.calendar_review_check)
        day2 = app.day_view('child-1', '2026-11-10')
        self.assertEqual(day2['due_reviews'], [])
        tomorrow = app.day_view('child-1', '2026-11-11')
        self.assertEqual([r['id'] for r in tomorrow['due_reviews']], [ev_en_id])

        # 6) Verify Socratic guided remediation works for Chinese wrong question too.
        rem = family_remediation.from_wrong_question(app, dict(child_id='child-1', record_id=w_cn, request_key='rem-cn-key-00000001'))
        self.assertTrue(rem['ok'])
        self.assertTrue(rem.get('session_id') or rem.get('session'))


if __name__ == '__main__':
    unittest.main()

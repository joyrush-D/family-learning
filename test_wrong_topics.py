"""Synthetic check for the topic roll-up of photographed wrong questions.

Only the roll-up is exercised: rows are written straight into the records table so the test
does not depend on the vision model, and no real family data, upload or network is used.
"""
from http.client import HTTPConnection
from urllib.parse import quote

PNG = bytes.fromhex(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4'
    '890000000d49444154789c6360000002000100ffff03000006000557bfab4400'
    '00000049454e44ae426082')
import datetime
import json
import os
import pathlib
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

import app


def day(offset):
    return (datetime.date.today() - datetime.timedelta(days=offset)).isoformat()


class TopicRollupTest(unittest.TestCase):
    def setUp(self):
        self.ctx = tempfile.TemporaryDirectory(prefix='synthetic-topics-')
        root = pathlib.Path(self.ctx.name)
        private = root / 'private'
        private.mkdir()
        (root / '家庭运行规则.md').write_text(
            '| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n')
        self._patches = [
            patch.multiple(app, ROOT=root, DATA=private, DB=private / 'family.sqlite3'),
            patch.dict(app.os.environ, {'FAMILY_HOST': 'family.example.invalid',
                                        'FAMILY_USER': 'parent@example.invalid'}),
        ]
        for p in self._patches:
            p.start()
        self.server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.headers = {'X-Family-Token': app.TOKEN, 'Content-Type': 'application/json'}
        code, state = self.request('/api/state')
        self.assertEqual(code, 200, state)
        self.child = state['children'][0]['name']
        self.db = private / 'family.sqlite3'
        self.ids = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        for p in self._patches:
            p.stop()
        self.ctx.cleanup()

    def request(self, path, obj=None):
        c = HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            c.request('GET' if obj is None else 'POST', path,
                      None if obj is None else json.dumps(obj), headers=self.headers)
            r = c.getresponse()
            body = r.read()
            return r.status, json.loads(body) if body else {}
        finally:
            c.close()

    def wrong(self, when, hint, subject='数学', label='第1题'):
        note = ['题面：3+5', '由照片标注生成，家长已核对；这不是掌握程度结论。']
        if hint:
            note.insert(2, '知识点（家长核对）：' + hint)
        with sqlite3.connect(self.db) as c:
            cur = c.execute(
                "INSERT INTO records(child,day,subject,title,note,source,created,followup_kind)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (self.child, when, subject, subject + '错题：' + label, '\n'.join(note),
                 '错题照片核对', when + 'T20:00:00', ''))
            self.ids.append(cur.lastrowid)
            return cur.lastrowid

    def correct(self, record_id, when):
        with sqlite3.connect(self.db) as c:
            c.execute(
                "INSERT INTO records(child,day,subject,title,note,source,created,"
                "related_record_id,followup_kind) VALUES(?,?,?,?,?,?,?,?,?)",
                (self.child, when, '数学', '订正：第1题', '已订正', '错题订正', when + 'T21:00:00',
                 record_id, '订正'))

    def retry(self, record_id, when, note, kind='复测'):
        with sqlite3.connect(self.db) as c:
            c.execute(
                "INSERT INTO records(child,day,subject,title,note,source,created,"
                "related_record_id,followup_kind) VALUES(?,?,?,?,?,?,?,?,?)",
                (self.child, when, '数学', '新题再试 · 第1题', note, '错题订正', when + 'T21:00:00',
                 record_id, kind))

    def test_a_passed_retry_lowers_the_score_and_a_failed_one_raises_it(self):
        passed = self.wrong(day(2), '10以内的加法', label='第1题')
        self.retry(passed, day(1), '题库核对：对；复核结果：对（独立作答，两项检查一致）')
        failed = self.wrong(day(2), '10以内的减法', label='第2题')
        self.wrong(day(1), '10以内的减法', label='第3题')
        self.retry(failed, day(1), '题库核对：对；复核结果：错（独立作答，两项检查不一致）')
        code, out = self.request('/api/wrong/topics?days=30')
        self.assertEqual(code, 200, out)
        rows = {row['name']: row for row in out['topics']}
        done = rows['10以内的加法']
        self.assertEqual((done['passed'], done['failed'], done['open']), (1, 0, 0), done)
        self.assertEqual(done['tier'], '已稳住', done)
        self.assertAlmostEqual(done['score'], 0.3, places=2)
        again = rows['10以内的减法']
        self.assertEqual((again['passed'], again['failed'], again['open']), (0, 1, 1), again)
        self.assertEqual(again['tier'], '要留意', again)
        self.assertTrue(1.2 < again['score'] <= 2.2, again)
        self.assertIn('还有 1 题没订正', again['reason'])
        code, adv = self.request('/api/wrong/advice?days=30&limit=3')
        self.assertEqual(code, 200, adv)
        actions = {row['name']: row['action'] for row in adv['advice']}
        self.assertEqual(actions.get('10以内的减法'), 'correct', adv)

    def test_the_rollup_reads_names_days_and_open_items(self):
        self.wrong(day(25), '10以内的加法', label='第3题')
        self.wrong(day(25), '10以内的加法', label='第7题')
        self.wrong(day(6), '10以内的加法', label='第2题')
        last = self.wrong(day(0), '10以内的加法', label='第4题')
        self.wrong(day(0), '20以内的退位减法', label='第5题')
        self.wrong(day(0), '', label='第6题')
        self.correct(last, day(0))
        code, out = self.request('/api/wrong/topics?days=30')
        self.assertEqual(code, 200, out)
        self.assertEqual(out['pending']['count'], 1, out)
        topics = {t['name']: t for t in out['topics']}
        self.assertEqual(set(topics), {'10以内的加法', '20以内的退位减法'}, topics)
        first = topics['10以内的加法']
        self.assertEqual((first['items'], first['days'], first['open']), (4, 3, 3), first)
        self.assertEqual(first['last_day'], day(0))
        self.assertEqual(first['score'], 2.3, first)
        self.assertTrue(first['weak'])
        self.assertEqual(first['tier'], '反复错')
        self.assertIn('错了 3 次（4 题）', first['reason'])
        self.assertIn('还有 3 题没订正', first['reason'])
        second = topics['20以内的退位减法']
        self.assertEqual((second['items'], second['days'], second['score']), (1, 1, 1.0), second)
        self.assertFalse(second['weak'])

    def upload(self, name='虚构错题.png'):
        c = HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            c.request('POST', '/api/upload', body=PNG, headers={
                'X-Family-Token': app.TOKEN, 'X-File-Name': quote(name),
                'Content-Type': 'application/octet-stream'})
            r = c.getresponse()
            body = json.loads(r.read())
            self.assertEqual(r.status, 200, body)
            return body['attachment']['id']
        finally:
            c.close()

    def save_wrong(self, when, hint, label='第1题', key=None):
        attachment = self.upload()
        key = key or ('k' + str(len(self.ids)) + 'a' * 30)[:32]
        code, out = self.request('/api/wrong/save', {
            'child': self.child, 'day': when, 'subject': '数学', 'request_key': key,
            'items': [{'label': label, 'text': '3+5', 'attachment': attachment, 'topic_hint': hint}],
        })
        self.assertEqual(code, 200, out)
        self.ids.append(out['saved'][0]['id'])

    def test_a_topic_lists_its_questions_and_a_correction_closes_one(self):
        first = self.wrong(day(3), '10以内的加法', label='第1题')
        second = self.wrong(day(1), '10以内的加法', label='第2题')
        self.wrong(day(0), '20以内的退位减法', label='第3题')
        code, out = self.request('/api/wrong/topic?name=' + quote('10以内的加法'))
        self.assertEqual(code, 200, out)
        self.assertEqual((out['count'], out['open']), (2, 2), out)
        self.assertEqual([item['day'] for item in out['items']], [day(1), day(3)], out)
        self.assertEqual(out['items'][0]['label'], '第2题', out)
        key = 'k' * 32
        code, out = self.request('/api/wrong/followup', {'record_id': second, 'kind': 'correction', 'request_key': key})
        self.assertEqual(code, 200, out)
        code, again = self.request('/api/wrong/followup', {'record_id': second, 'kind': 'correction', 'request_key': key})
        self.assertEqual(code, 200, again)
        code, detail = self.request('/api/wrong/topic?name=' + quote('10以内的加法'))
        self.assertEqual((detail['count'], detail['open']), (2, 1), detail)
        code, rollup = self.request('/api/wrong/topics?days=30')
        topic = {row['name']: row for row in rollup['topics']}['10以内的加法']
        self.assertEqual(topic['open'], 1, topic)
        self.assertEqual(topic['score'], 1.7, topic)
        code, missing = self.request('/api/wrong/followup', {'record_id': 999999, 'kind': 'correction', 'request_key': key})
        self.assertEqual(code, 404, missing)
        self.assertEqual(missing['code'], 'wrong_unknown', missing)
        code, bad = self.request('/api/wrong/followup', {'record_id': first, 'kind': 'nope', 'request_key': key})
        self.assertEqual(code, 400, bad)
        self.assertEqual(self.request('/api/wrong/topic?name=')[0], 400)

    def test_a_narrower_window_leaves_the_old_day_out(self):
        self.wrong(day(25), '10以内的加法')
        self.wrong(day(6), '10以内的加法')
        self.wrong(day(0), '10以内的加法')
        code, out = self.request('/api/wrong/topics?days=7')
        self.assertEqual(code, 200, out)
        first = out['topics'][0]
        self.assertEqual((first['items'], first['days'], first['score']), (2, 2, 2.0), first)
        self.assertTrue(first['weak'])

    def test_a_saved_topic_is_linked_to_the_fixed_tree(self):
        packs = sorted((pathlib.Path.home() / '.local/share/family-learning/application/knowledge').glob('cn-math-taxonomy-*'))
        if not packs:
            self.skipTest('本机没有知识点包，跳过树关联检查')
        patcher = patch.dict(os.environ, {'FAMILY_TAXONOMY_DIR': str(packs[-1])})
        patcher.start(); self.addCleanup(patcher.stop)
        self.save_wrong(day(0), '10以内的加法', label='第1题')
        self.save_wrong(day(0), '20以内的退位减法', label='第2题')
        with sqlite3.connect(self.db) as c:
            rows = dict(c.execute('SELECT record_id,topic_id FROM wrong_topics'))
        self.assertEqual(sorted(rows.values()), ['', 'cnm_p010'], rows)
        code, rollup = self.request('/api/wrong/topics?days=30')
        self.assertEqual(code, 200, rollup)
        found = {row['name']: row for row in rollup['topics']}
        self.assertEqual(found['10以内的加法']['topic_id'], 'cnm_p010', found)
        self.assertEqual(found['20以内的退位减法']['topic_id'], '', found)
        code, by_id = self.request('/api/wrong/topic?name=cnm_p010')
        self.assertEqual(code, 200, by_id)
        self.assertEqual((by_id['count'], by_id['topic_id']), (1, 'cnm_p010'), by_id)
        code, by_name = self.request('/api/wrong/topic?name=' + quote('20以内的退位减法'))
        self.assertEqual((by_name['count'], by_name['topic_id']), (1, ''), by_name)


    def test_advice_turns_the_weakest_topic_into_one_action(self):
        for index in range(3):
            self.save_wrong(day(0), '10以内的加法', label='第%d题' % (index + 1))
        self.save_wrong(day(0), '20以内的退位减法', label='第9题')
        code, out = self.request('/api/wrong/advice?days=30&limit=3')
        self.assertEqual(code, 200, out)
        self.assertEqual(len(out['advice']), 1, out['advice'])
        row = out['advice'][0]
        self.assertEqual((row['name'], row['action'], row['open']), ('10以内的加法', 'correct', 3), row)
        self.assertIn('没订正', row['headline'])
        self.assertEqual(row['sample']['label'], '第3题', row['sample'])
        self.assertEqual(out['pending']['count'], 0)

    def test_a_weak_topic_can_be_put_on_the_review_calendar_once(self):
        for index in range(3):
            self.save_wrong(day(0), '10以内的加法', label='第%d题' % (index + 1))
        body = dict(child=self.child, day='2026-03-02', topic='10以内的加法', request_key='r' + 'a' * 31)
        code, first = self.request('/api/wrong/review', body)
        self.assertEqual(code, 200, first)
        event = first['event']
        self.assertEqual((event['day'], event['start_time'], event['end_time']), ('2026-03-02', '19:30', '19:50'), event)
        self.assertEqual(event['title'], '复习：10以内的加法')
        code, again = self.request('/api/wrong/review', body)
        self.assertEqual(code, 200, again)
        self.assertEqual(again['event']['id'], event['id'], again)
        with sqlite3.connect(self.db) as c:
            rows = c.execute('SELECT id,title,note,child_ids FROM calendar_events WHERE id=?', (event['id'],)).fetchall()
        self.assertEqual(len(rows), 1, rows)
        self.assertIn('来自错题本', rows[0][2])
        code, missing = self.request('/api/wrong/review', dict(body, topic='20以内的退位减法', request_key='s' + 'a' * 31))
        self.assertEqual((code, missing['code']), (409, 'wrong_topic_absent'), missing)


    def test_drill_turns_saved_questions_into_variants_with_answers(self):
        for index in range(2):
            self.save_wrong(day(0), '10以内的加法', label='第%d题' % (index + 1))
        code, out = self.request('/api/wrong/drill?topic=' + quote('10以内的加法') + '&count=5')
        self.assertEqual(code, 200, out)
        self.assertEqual(out['count'], 5, out)
        sums = []
        for item in out['items']:
            left, right = [int(part) for part in item['question'].replace('= ?', '').split('+')]
            self.assertEqual(left + right, item['answer'], item)
            self.assertLessEqual(left + right, 10, item)
            sums.append(item['question'])
        self.assertEqual(len(set(sums)), 5, sums)
        code, many = self.request('/api/wrong/drill?topic=' + quote('10以内的加法') + '&count=99')
        self.assertEqual((code, many['code']), (400, 'drill_query_invalid'), many)
        code, none = self.request('/api/wrong/drill?topic=' + quote('20以内的退位减法'))
        self.assertEqual((code, none['code']), (409, 'drill_unavailable'), none)


    def test_an_unknown_window_is_a_plain_400(self):
        for bad in ('soon', '0', '99999'):
            code, out = self.request('/api/wrong/topics?days=' + bad)
            self.assertEqual(code, 400, (bad, out))
            self.assertEqual(out['code'], 'topics_query_invalid', (bad, out))
        code, out = self.request('/api/wrong/topics?days=30&child_id=child-1')
        self.assertEqual(code, 400, out)


if __name__ == '__main__':
    unittest.main()

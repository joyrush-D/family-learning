"""Synthetic HTTP workflow for the wrong-question photo review (R14/R18).

Mocks the vision model; no real family data, uploads or external calls.
"""
from http.client import HTTPConnection
import json
import pathlib
import platform
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import quote
import uuid

import app
import family_wrong_questions as fwq

PNG = bytes.fromhex(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4'
    '890000000d49444154789c6360000002000100ffff03000006000557bfab4400'
    '00000049454e44ae426082')
JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 24


def draft(images, subject_hint='', timeout=90, *, data_path=None, evidence=False):
    return {'pages': [
        {'page': 1, 'regions': [
            {'kind': 'layout', 'box': {'x': 10, 'y': 5, 'w': 900, 'h': 70},
             'label': '卷头', 'text': '虚构数学小测', 'answer': '', 'correction': '', 'uncertain': False},
            {'kind': 'wrong_item', 'box': {'x': 30, 'y': 200, 'w': 700, 'h': 120},
             'label': '第2题', 'text': '42 - 17 =', 'answer': '35', 'correction': '25', 'uncertain': False},
        ]},
        {'page': 2, 'regions': [
            {'kind': 'wrong_item', 'box': {'x': 40, 'y': 500, 'w': 400, 'h': 150},
             'label': '第3题', 'text': 'chuāng wài', 'answer': '窗处', 'correction': '窗外', 'uncertain': True},
        ]},
    ], 'uncertainties': ['第2页光线偏暗，题面转写请对照原图']}


# Mac 改识别错处的无界面检查入口（只写进测试临时目录，不进公开树）：与真实 Workspace/WorkspaceAPI 源码一起编译，
# 按家长操作顺序驱动 RecognitionDraft，经 WorkspaceClient 发到同一虚构后台，输出 JSON 回执。不含 main.swift、不建窗口。
NATIVE_RECOGNITION_DRAFT_CHECK = r'''
import Foundation

@main struct RecognitionDraftCheck {
    static func main() async {
        let args = CommandLine.arguments
        let client = WorkspaceClient(origin: ServiceOrigin.parse(args[1])!, ephemeral: true)
        client.token = args[2]
        let cases = (try? JSONSerialization.jsonObject(with: Data(args[3].utf8))) as? [[String: Any]] ?? []
        var failures: [String] = []
        var report: [String: Any] = [:]
        func expect(_ ok: Bool, _ what: String) { if !ok { failures.append(what) } }
        for c in cases {
            let name = c["name"] as? String ?? "", note = c["note"] as? String ?? ""
            let typed = (c["question"] as? String) ?? (c["answer"] as? String) ?? ""
            let base: [String: Any] = ["record_id": c["id"] as? Int ?? 0, "child": c["child"] as? String ?? "", "expected_created": c["created"] as? String ?? ""]
            var d = RecognitionDraft(note: note)
            expect(!d.wholeMode && !d.changed && d.edits == nil, name + ": opens as two clean fields with nothing to send")
            if let q = c["question"] as? String { d.question = q }
            if let a = c["answer"] as? String { d.answer = a }
            guard let first = d.edits else { failures.append(name + ": the field edit is not sent"); continue }
            expect(first.count == 1 && first["whole_note"] == nil, name + ": only the edited field is sent")
            let refused = await client.post("/api/wrong/correct", base.merging(first) { $1 })
            guard case .refused(let status, let message, let code) = refused, code == "whole_note_required" else {
                failures.append(name + ": expected whole_note_required, got \(refused)"); continue
            }
            d.refused(message)
            expect(d.wholeMode && d.whole == note && d.refusal == message, name + ": whole editing starts from the unaltered original")
            expect(d.fieldDrafts.map(\.value) == [typed], name + ": the typed field draft stays readable")
            expect(d.changed && d.edits == nil, name + ": still unsaved (closing asks, no verdict) and an unchanged whole is never sent")
            d.whole = "\n" + note + "\n"
            expect(d.edits == nil, name + ": only blank lines around the original is no change")
            d.whole = c["merged"] as? String ?? ""
            guard let merged = d.edits, merged.count == 1, merged["whole_note"] as? String == d.whole else {
                failures.append(name + ": the hand-merged whole text is not sent alone"); continue
            }
            let saved = await client.post("/api/wrong/correct", base.merging(merged) { $1 })
            guard case .saved(let object) = saved else { failures.append(name + ": the merged correction is not saved: \(saved)"); continue }
            let again = await client.post("/api/wrong/correct", base.merging(merged) { $1 })
            guard case .saved(let replay) = again else { failures.append(name + ": the same request retry is not confirmed: \(again)"); continue }
            report[name] = ["refused_status": status, "note": object["note"] as? String ?? "", "created": object["created"] as? String ?? "",
                            "replayed": replay["replayed"] as? Bool ?? false, "replay_created": replay["created"] as? String ?? ""]
        }
        report["failures"] = failures
        let data = (try? JSONSerialization.data(withJSONObject: report, options: [.sortedKeys])) ?? Data()
        print(String(decoding: data, as: UTF8.self))
        exit(failures.isEmpty ? 0 : 1)
    }
}
'''


class WrongReviewHTTPTest(unittest.TestCase):
    def setUp(self):
        self.ctx = tempfile.TemporaryDirectory(prefix='synthetic-wrong-')
        root = pathlib.Path(self.ctx.name)
        private = root / 'private'
        private.mkdir()
        (root / '家庭运行规则.md').write_text(
            '| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n'
            '| child-2 | 示例乙 | 男 | 13岁 | 初一 |\n')
        self._patches = [
            patch.multiple(app, ROOT=root, DATA=private, DB=private / 'family.sqlite3'),
            patch.object(fwq, 'annotate_pages', side_effect=draft),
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
        assert code == 200 and {c['name'] for c in state['children']} == {'示例甲', '示例乙'}, state.get('children')

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        for p in self._patches:
            p.stop()
        self.ctx.cleanup()

    def request(self, path, obj=None, headers=None, raw=None):
        c = HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            if raw is not None:
                c.request('POST', path, body=raw['body'], headers=raw['headers'])
            else:
                c.request('GET' if obj is None else 'POST', path,
                          None if obj is None else json.dumps(obj),
                          headers or self.headers)
            r = c.getresponse()
            body = r.read()
            return r.status, json.loads(body) if body else {}
        finally:
            c.close()

    def upload(self, name, data):
        headers = {'X-Family-Token': app.TOKEN, 'X-File-Name': quote(name),
                   'Content-Type': 'application/octet-stream'}
        status, out = self.request('/api/upload', raw={'body': data, 'headers': headers})
        self.assertEqual(status, 200, out)
        return out['attachment']['id']

    def test_annotate_forwards_the_evidence_option(self):
        first = self.upload('虚构卷1.png', PNG)
        second = self.upload('虚构卷2.png', PNG)
        seen = {}

        def spy(images, subject_hint='', timeout=90, *, data_path=None, evidence=False):
            seen.update(evidence=evidence)
            return draft(images, subject_hint=subject_hint, timeout=timeout, evidence=evidence)

        with patch.object(fwq, 'annotate_pages', side_effect=spy):
            code, out = self.request('/api/wrong/annotate', {'attachments': [first, second], 'evidence': True})
        self.assertEqual(code, 200, out)
        self.assertIs(seen.get('evidence'), True)
        code, out = self.request('/api/wrong/annotate', {'attachments': [first, second], 'evidence': 'yes'})
        self.assertEqual(code, 400, out)
        self.assertIn('读图证据', out.get('error', ''))

    def test_full_review_flow(self):
        id1 = self.upload('虚构卷1.png', PNG)
        id2 = self.upload('虚构卷2.jpg', JPEG)

        # 标注：模型草稿挂上真实附件信息
        status, out = self.request('/api/wrong/annotate',
                                   dict(child='示例甲', subject_hint='数学', attachments=[id1, id2]))
        self.assertEqual(status, 200, out)
        self.assertEqual([p['attachment']['id'] for p in out['pages']], [id1, id2])
        self.assertEqual(out['pages'][0]['attachment']['url'], '/upload/' + id1)
        self.assertEqual(len(out['uncertainties']), 1)

        # 保存家长核对后的两处错题
        items = [
            dict(attachment=id1, label='第2题', text='42 - 17 =', answer='35', correction='25', note=''),
            dict(attachment=id2, label='第3题', text='chuāng wài', answer='窗处', correction='窗外',
                 note='形近字混淆'),
        ]
        batch = uuid.uuid4().hex
        status, saved = self.request('/api/wrong/save',
                                     dict(child='示例甲', day='2026-09-18', subject='数学',
                                          request_key=batch, items=items))
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved['count'], 2)

        status, state = self.request('/api/state')
        records = [r for r in state['records'] if r['source'] == '错题照片核对']
        self.assertEqual(len(records), 2)
        first = next(r for r in records if '第2题' in r['title'])
        self.assertEqual(first['category'], '学习进展')
        self.assertEqual(first['subject'], '数学')
        self.assertEqual(first['attachments'], [id1])
        self.assertIn('学生原答：35', first['note'])
        self.assertIn('可见订正/正确答案：25', first['note'])
        second = next(r for r in records if '第3题' in r['title'])
        self.assertIn('家长备注：形近字混淆', second['note'])
        self.assertEqual(second['attachments'], [id2])

        # 同批重放幂等，不新增记录
        replay_status, replay = self.request('/api/wrong/save',
                                             dict(child='示例甲', day='2026-09-18', subject='数学',
                                                  request_key=batch, items=items))
        self.assertEqual(replay_status, 200, replay)
        self.assertTrue(all(x['existing'] for x in replay['saved']))
        status, state = self.request('/api/state')
        self.assertEqual(len([r for r in state['records'] if r['source'] == '错题照片核对']), 2)

    def test_confirmed_candidate_tags_saved_as_reviewed_lines(self):
        img = self.upload('虚构标签卷.png', PNG)
        items = [
            dict(attachment=img, label='第1题', text='28 + 14 =', answer='32', correction='42',
                 note='', topic_hint='两位数进位加法', error_hint='进位漏加'),
            dict(attachment=img, label='第2题', text='1+1=', answer='3', correction='2',
                 note='', topic_hint='  ', error_hint=''),
        ]
        status, saved = self.request('/api/wrong/save',
                                     dict(child='示例甲', day='2026-09-18', subject='数学',
                                          request_key=uuid.uuid4().hex, items=items))
        self.assertEqual(status, 200, saved)
        status, state = self.request('/api/state')
        records = [r for r in state['records'] if r['source'] == '错题照片核对']
        first = next(r for r in records if '第1题' in r['title'])
        self.assertIn('知识点（家长核对）：两位数进位加法', first['note'])
        self.assertIn('错误类型（家长核对）：进位漏加', first['note'])
        self.assertIn('题面：28 + 14 =', first['note'])  # 原题面前缀不变
        self.assertIn('可见订正/正确答案：42', first['note'])
        second = next(r for r in records if '第2题' in r['title'])
        self.assertNotIn('知识点（家长核对）', second['note'])  # 清空不写行
        self.assertNotIn('错误类型（家长核对）', second['note'])

        over_topic = [dict(attachment=img, label='第3题', text='x', answer='', correction='',
                           topic_hint='知' * 61, error_hint='')]
        status, out = self.request('/api/wrong/save',
                                   dict(child='示例甲', day='2026-09-18', subject='数学',
                                        request_key=uuid.uuid4().hex, items=over_topic))
        self.assertEqual(status, 400, out)
        over_error = [dict(attachment=img, label='第3题', text='x', answer='', correction='',
                           topic_hint='', error_hint='错' * 41)]
        status, out = self.request('/api/wrong/save',
                                   dict(child='示例甲', day='2026-09-18', subject='数学',
                                        request_key=uuid.uuid4().hex, items=over_error))
        self.assertEqual(status, 400, out)

    def test_manual_wrong_item_stays_with_original_homework(self):
        photo = self.upload('虚构作答.png', PNG)
        another = self.upload('另一张照片.png', PNG)
        task = app.new_task(dict(child='示例甲', title='虚构数学作业', category='homework'))
        feedback = app.save_task_feedback(dict(task_id=task['id'], child='示例甲', day='2026-09-18',
                                               request_key=uuid.uuid4().hex, attachments=[photo]))
        feedback_created = next(r['created'] for r in self.request('/api/state')[1]['records'] if r['id'] == feedback['record_id'])
        item = dict(attachment=photo, label='第2题', text='42 - 17 =', answer='35', correction='25')
        body = dict(child='示例甲', day='2026-09-18', subject='数学', request_key=uuid.uuid4().hex,
                    task_id=task['id'], feedback_record_id=feedback['record_id'], feedback_created=feedback_created, items=[item])
        status, saved = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved['count'], 1)
        status, state = self.request('/api/state')
        wrong = next(r for r in state['records'] if r['source'] == '错题照片核对')
        self.assertEqual(wrong['related_record_id'], feedback['record_id'])
        self.assertEqual(wrong['linked_task_id'], task['id'])
        self.assertEqual(wrong['attachments'], [photo])
        status, replay = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, replay)
        self.assertTrue(replay['saved'][0]['existing'])
        for changed in (body | dict(child='示例乙', request_key=uuid.uuid4().hex),
                        body | dict(feedback_record_id=wrong['id'], request_key=uuid.uuid4().hex),
                        body | dict(items=[item | dict(attachment=another)], request_key=uuid.uuid4().hex)):
            status, _ = self.request('/api/wrong/save', changed)
            self.assertEqual(status, 409)
        self.assertEqual(len([r for r in self.request('/api/state')[1]['records']
                              if r['source'] == '错题照片核对']), 1)
        app.save_task_feedback(dict(task_id=task['id'], child='示例甲', record_id=feedback['record_id'],
                                    expected_created=feedback_created, day='2026-09-18',
                                    note='原作答后来更正', attachments=[photo]))
        status, out = self.request('/api/wrong/save', body | dict(request_key=uuid.uuid4().hex))
        self.assertEqual(status, 409, out)
        self.assertEqual(out['code'], 'wrong_feedback_changed')
        self.assertEqual(self.request('/api/wrong/save', body)[0], 409)
        self.assertEqual(len([r for r in self.request('/api/state')[1]['records']
                              if r['source'] == '错题照片核对']), 1)

    def test_manual_wrong_item_without_photo(self):
        task = app.new_task(dict(child='示例甲', title='虚构听写作业', category='homework'))
        feedback = app.save_task_feedback(dict(task_id=task['id'], child='示例甲', day='2026-09-18',
                                               request_key=uuid.uuid4().hex, note='孩子听写后口头核对'))
        feedback_created = next(r['created'] for r in self.request('/api/state')[1]['records'] if r['id'] == feedback['record_id'])
        body = dict(child='示例甲', day='2026-09-18', subject='语文', request_key=uuid.uuid4().hex,
                    task_id=task['id'], feedback_record_id=feedback['record_id'], feedback_created=feedback_created,
                    items=[dict(attachment='', label='第1个词', answer='窗处', correction='窗外')])
        status, saved = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, saved)
        wrong = next(r for r in self.request('/api/state')[1]['records'] if r['source'] == '错题照片核对')
        self.assertEqual((wrong['attachments'], wrong['linked_task_id'], wrong['related_record_id']),
                         ([], task['id'], feedback['record_id']))
        self.assertEqual(self.request('/api/wrong/save', body)[1]['saved'][0]['existing'], True)
        standalone = body | dict(request_key=uuid.uuid4().hex)
        standalone.pop('task_id'); standalone.pop('feedback_record_id')
        self.assertEqual(self.request('/api/wrong/save', standalone)[0], 400)

    def linked_answer(self):
        """An ordinary saved photo stays ordinary after its explicit task link."""
        photo = self.upload('虚构独立作答.png', PNG)
        task = app.new_task(dict(child='示例甲', title='虚构关联数学作业', category='homework'))
        record_body = dict(child='示例甲', day='2026-09-18', category='学习进展', subject='数学',
                           title='虚构甲卷原作答', note='虚构孩子原话：第2题我写35。',
                           source='试卷 / 作业核对', attachments=[photo],
                           transcript='虚构核对转写：42减17等于35。', transcript_state='已核对')
        status, saved = self.request('/api/record', record_body)
        self.assertEqual(status, 200, saved)
        ident = saved['record_id']
        original = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        status, linked = self.request('/api/record/task-link',
                                      dict(record_id=ident, child='示例甲', task_id=task['id'],
                                           expected_linked_at=original['linked_task_at']))
        self.assertEqual(status, 200, linked)
        answer = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        return task, photo, record_body, original, answer

    def linked_wrong_body(self, task, answer, photo):
        return dict(child='示例甲', day=answer['day'], subject='数学', request_key=uuid.uuid4().hex,
                    task_id=task['id'], feedback_record_id=answer['id'], feedback_created=answer['created'],
                    feedback_linked_at=answer['linked_task_at'],
                    items=[dict(attachment=photo, label='第2题', text='42 - 17 =', answer='35', correction='25')])

    def refused_wrong_without_writes(self, body, *, malformed=False):
        with app.connect() as c:
            before = '\n'.join(c.iterdump())
        status, out = self.request('/api/wrong/save', body)
        if malformed:
            self.assertIn(status, (400, 409), out)
        else:
            self.assertEqual(status, 409, out)
            self.assertEqual(out['code'], 'wrong_feedback_changed')
        with app.connect() as c:
            self.assertEqual('\n'.join(c.iterdump()), before, 'rejection changes no stored row')

    def test_linked_photo_answer_wrong_retry_and_correction_keep_original_task(self):
        task, photo, _, original, answer = self.linked_answer()
        app.save_task(dict(id=task['id'], status='已完成', note='虚构：家长已核对本项完成'))
        before_task = next(t for t in self.request('/api/state')[1]['tasks'] if t['id'] == task['id'])
        body = self.linked_wrong_body(task, answer, photo)
        status, saved = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved['count'], 1)
        wrong_id = saved['saved'][0]['id']
        status, replay = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, replay)
        self.assertEqual(replay['saved'][0]['id'], wrong_id)
        self.assertTrue(replay['saved'][0]['existing'])

        correction_body = dict(child='示例甲', day=answer['day'], category='学习进展', subject='数学',
                               title='虚构第2题订正', note='虚构：孩子独立订正为25，换题复测尚未做。',
                               source='家长观察', related_record_id=wrong_id, followup_kind='订正',
                               request_key=uuid.uuid4().hex)
        status, corrected = self.request('/api/record', correction_body)
        self.assertEqual(status, 200, corrected)
        status, correction_retry = self.request('/api/record', correction_body)
        self.assertEqual(status, 200, correction_retry)
        self.assertEqual(correction_retry['record_id'], corrected['record_id'])
        self.assertTrue(correction_retry['replayed'])

        state = self.request('/api/state')[1]
        current = next(r for r in state['records'] if r['id'] == answer['id'])
        for key in ('id', 'child', 'source', 'note', 'attachments', 'transcript', 'transcript_state', 'created'):
            self.assertEqual(current[key], original[key], key)
        self.assertEqual((current['linked_task_id'], current['linked_task_at']),
                         (task['id'], answer['linked_task_at']))
        wrong = next(r for r in state['records'] if r['id'] == wrong_id)
        correction = next(r for r in state['records'] if r['id'] == corrected['record_id'])
        self.assertEqual((wrong['related_record_id'], wrong['linked_task_id'], wrong['attachments']),
                         (answer['id'], task['id'], [photo]))
        self.assertEqual((correction['related_record_id'], correction['linked_task_id'], correction['followup_kind']),
                         (wrong_id, task['id'], '订正'))
        self.assertEqual(len(state['records']), 3, 'both numbered retries preserve exactly one wrong item and correction')
        after_task = next(t for t in state['tasks'] if t['id'] == task['id'])
        for key in ('update', 'history', 'original_status'):
            self.assertEqual(after_task[key], before_task[key], key)

    def test_linked_answer_wrong_refuses_foreign_unbound_unlinked_and_moved_records(self):
        task, photo, record_body, _, answer = self.linked_answer()
        body = self.linked_wrong_body(task, answer, photo)
        sibling_task = app.new_task(dict(child='示例乙', title='虚构另一孩子作业', category='homework'))
        other_task = app.new_task(dict(child='示例甲', title='虚构同孩另一作业', category='homework'))
        self.refused_wrong_without_writes(body | dict(child='示例乙', task_id=sibling_task['id']))
        self.refused_wrong_without_writes(body | dict(task_id=other_task['id']))
        missing_version = dict(body)
        missing_version.pop('feedback_linked_at')
        self.refused_wrong_without_writes(missing_version, malformed=True)

        unbound_photo = self.upload('虚构未关联作答.png', PNG)
        status, unbound_saved = self.request('/api/record',
                                             record_body | dict(title='虚构未关联原作答', attachments=[unbound_photo]))
        self.assertEqual(status, 200, unbound_saved)
        unbound = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == unbound_saved['record_id'])
        self.refused_wrong_without_writes(self.linked_wrong_body(task, unbound, unbound_photo))
        self.refused_wrong_without_writes(body | dict(items=[body['items'][0] | dict(attachment=unbound_photo)]))

        status, removed = self.request('/api/record/task-link',
                                       dict(record_id=answer['id'], child='示例甲', task_id='',
                                            expected_linked_at=answer['linked_task_at']))
        self.assertEqual(status, 200, removed)
        self.refused_wrong_without_writes(body)
        status, moved = self.request('/api/record/task-link',
                                     dict(record_id=answer['id'], child='示例甲', task_id=other_task['id'],
                                          expected_linked_at=removed['link']['linked_at']))
        self.assertEqual(status, 200, moved)
        self.refused_wrong_without_writes(body)
        self.assertEqual(len(self.request('/api/state')[1]['records']), 2)

    def test_linked_answer_wrong_rejects_old_link_after_return_and_old_created_after_correction(self):
        task, photo, record_body, _, answer = self.linked_answer()
        body = self.linked_wrong_body(task, answer, photo)
        other_task = app.new_task(dict(child='示例甲', title='虚构暂改关联作业', category='homework'))
        status, moved = self.request('/api/record/task-link',
                                     dict(record_id=answer['id'], child='示例甲', task_id=other_task['id'],
                                          expected_linked_at=answer['linked_task_at']))
        self.assertEqual(status, 200, moved)
        status, returned = self.request('/api/record/task-link',
                                        dict(record_id=answer['id'], child='示例甲', task_id=task['id'],
                                             expected_linked_at=moved['link']['linked_at']))
        self.assertEqual(status, 200, returned)
        current = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == answer['id'])
        self.assertEqual(current['created'], answer['created'], 'link decisions do not rewrite the original answer')
        self.assertNotEqual(current['linked_task_at'], answer['linked_task_at'])
        self.refused_wrong_without_writes(body)
        fresh_body = body | dict(request_key=uuid.uuid4().hex, feedback_linked_at=returned['link']['linked_at'])
        status, saved = self.request('/api/wrong/save', fresh_body)
        self.assertEqual(status, 200, saved)

        status, corrected = self.request('/api/record',
                                         record_body | dict(id=answer['id'], note='虚构孩子补充：我现在写成25。'))
        self.assertEqual(status, 200, corrected)
        changed = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == answer['id'])
        self.assertNotEqual(changed['created'], current['created'])
        self.assertEqual(changed['linked_task_at'], current['linked_task_at'])
        self.refused_wrong_without_writes(fresh_body | dict(request_key=uuid.uuid4().hex))
        self.refused_wrong_without_writes(fresh_body)
        self.assertEqual(len([r for r in self.request('/api/state')[1]['records']
                              if r['source'] == '错题照片核对']), 1)

    def test_linked_check_wrong_and_correction_are_not_new_answers(self):
        task, photo, _, _, answer = self.linked_answer()
        status, saved = self.request('/api/wrong/save', self.linked_wrong_body(task, answer, photo))
        self.assertEqual(status, 200, saved)
        wrong_id = saved['saved'][0]['id']
        derivative_ids = [wrong_id]
        for kind, parent in (('作业检查', answer['id']), ('订正', wrong_id)):
            status, derivative = self.request('/api/record',
                                              dict(child='示例甲', day=answer['day'], category='学习进展', subject='数学',
                                                   title='虚构已保存' + kind, note='虚构家长核对记录，原作答另存。',
                                                   source='家长观察', attachments=[photo], related_record_id=parent,
                                                   followup_kind=kind, request_key=uuid.uuid4().hex))
            self.assertEqual(status, 200, derivative)
            derivative_ids.append(derivative['record_id'])
        records = self.request('/api/state')[1]['records']
        for ident in derivative_ids:
            with self.subTest(record_id=ident):
                derived = next(r for r in records if r['id'] == ident)
                self.assertEqual(derived['linked_task_id'], task['id'])
                self.refused_wrong_without_writes(self.linked_wrong_body(task, derived, photo))

    def test_overlong_second_item_rejects_whole_batch_and_can_retry(self):
        img = self.upload('synthetic-long.png', PNG)
        first = dict(attachment=img, label='第1题', text='28+14=', answer='32', correction='42',
                     topic_hint='进位加法', error_hint='进位漏加')
        second = dict(attachment=img, label='第2题', text='Q' * 2000, answer='A' * 1000,
                      correction='C' * 1000, topic_hint='候选', error_hint='待核对')
        payload = dict(child='示例甲', day='2026-09-18', subject='数学',
                       request_key=uuid.uuid4().hex, items=[first, second])
        status, out = self.request('/api/wrong/save', payload)
        self.assertEqual(status, 400, out)
        self.assertIn('第2条错题总内容超过4000字', out['error'])
        self.assertEqual(self.request('/api/state')[1]['records'], [])
        second.update(text='3×4=', answer='7', correction='12')
        status, out = self.request('/api/wrong/save', payload)
        self.assertEqual(status, 200, out)
        records = self.request('/api/state')[1]['records']
        self.assertEqual(len(records), 2)
        self.assertTrue(any('错误类型（家长核对）：进位漏加' in r['note'] for r in records))
        self.assertTrue(any('可见订正/正确答案：12' in r['note'] for r in records))

    def test_rejections(self):
        img = self.upload('a.png', PNG)
        doc = self.upload('note.txt', b'not an image')
        cases = [
            ('/api/wrong/annotate', dict(child='示例甲', attachments=[]), 400),
            ('/api/wrong/annotate', dict(child='示例甲', attachments=[img] * 4), 400),
            ('/api/wrong/annotate', dict(child='示例甲', attachments=[img, img]), 400),
            ('/api/wrong/annotate', dict(child='示例甲', attachments=[doc]), 400),
            ('/api/wrong/annotate', dict(child='不存在的孩子', attachments=[img]), 400),
            ('/api/wrong/annotate', dict(child='示例甲', attachments=['x' * 32]), 400),
            ('/api/wrong/save', dict(child='示例甲', day='2026-09-18', request_key=uuid.uuid4().hex,
                                     items=[dict(attachment=img, label='', text='', answer='', correction='')]), 400),
            ('/api/wrong/save', dict(child='示例甲', day='18-09-2026', request_key=uuid.uuid4().hex,
                                     items=[dict(attachment=img, label='第1题', text='x')]), 400),
            ('/api/wrong/save', dict(child='示例甲', day='2026-09-18', request_key='short',
                                     items=[dict(attachment=img, label='第1题', text='x')]), 400),
        ]
        for path, obj, expected in cases:
            status, out = self.request(path, obj)
            self.assertEqual(status, expected, (path, out))
            self.assertIn('error', out)

    def stored(self):
        with app.connect() as c:
            return '\n'.join(c.iterdump())

    def direct_refused(self, body, status, code=None):
        before = self.stored()
        got, out = self.request('/api/wrong/save', body)
        self.assertEqual(got, status, (body, out))
        self.assertIn('error', out)
        if code:
            self.assertEqual(out.get('code'), code, out)
        self.assertEqual(self.stored(), before, 'refusal writes nothing')

    def test_direct_wrong_from_homework_without_feedback_replays_and_keeps_task(self):
        """P3后端：同孩原作业没有已保存反馈，也能直接保存手记文字或已上传整图错题；不造占位反馈。"""
        task = app.new_task(dict(child='示例甲', title='虚构直接口算作业', category='homework'))
        other = app.new_task(dict(child='示例甲', title='虚构另一份口算作业', category='homework'))
        sibling = app.new_task(dict(child='示例乙', title='虚构直接口算作业', category='homework'))
        app.save_task(dict(id=task['id'], status='已完成', note='虚构：家长确认本项已做完'))
        photo = self.upload('虚构直接整页.png', PNG)
        state = self.request('/api/state')[1]
        self.assertEqual(state['records'], [])
        before_tasks = {t['id']: t for t in state['tasks']}
        items = [dict(attachment='', label='第4题', text='63 - 28 =', answer='45'),
                 dict(attachment=photo, label='第7题')]
        body = dict(child='示例甲', day='2026-11-02', subject='数学', request_key=uuid.uuid4().hex,
                    task_id=task['id'], items=items)
        status, saved = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, saved)
        self.assertEqual([s['existing'] for s in saved['saved']], [False, False])
        ids = [s['id'] for s in saved['saved']]
        state = self.request('/api/state')[1]
        self.assertEqual(sorted(r['id'] for r in state['records']), sorted(ids), 'no placeholder feedback')
        for ident, attachments in zip(ids, ([], [photo])):
            record = next(r for r in state['records'] if r['id'] == ident)
            self.assertEqual((record['source'], record['category'], record['linked_task_id'],
                              record['related_record_id'], record['followup_kind'], record['attachments']),
                             ('错题照片核对', '学习进展', task['id'], None, '', attachments))
            self.assertIn('未对照已保存的作答反馈', record['note'])
            self.assertFalse(record.get('wrong_region'))
            self.assertFalse(app.homework_answer_record(record, task['id']), 'a hand-noted wrong item is not a new answer')
        self.assertNotIn('可见订正/正确答案', next(r for r in state['records'] if r['id'] == ids[0])['note'])

        status, replay = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, replay)
        self.assertEqual([(s['id'], s['existing']) for s in replay['saved']], [(i, True) for i in ids])
        self.direct_refused(body | dict(items=[items[0] | dict(answer='35'), items[1]]), 409, 'request_conflict')
        self.direct_refused(body | dict(task_id=other['id']), 409, 'request_conflict')
        self.direct_refused(body | dict(child='示例乙', task_id=sibling['id']), 409, 'request_conflict')
        self.direct_refused(body | dict(child='示例乙'), 409, 'wrong_task_changed')

        correction_body = dict(child='示例甲', day='2026-11-02', category='学习进展', subject='数学',
                               title='虚构第4题订正', note='虚构：孩子订正为35，复测尚未做。', source='家长观察',
                               related_record_id=ids[0], followup_kind='订正', request_key=uuid.uuid4().hex)
        status, corrected = self.request('/api/record', correction_body)
        self.assertEqual(status, 200, corrected)
        status, again = self.request('/api/record', correction_body)
        self.assertEqual((status, again['record_id'], again['replayed']), (200, corrected['record_id'], True))
        state = self.request('/api/state')[1]
        self.assertEqual(len(state['records']), 3, 'retries keep two wrong items and one correction')
        correction = next(r for r in state['records'] if r['id'] == corrected['record_id'])
        self.assertEqual((correction['related_record_id'], correction['linked_task_id'], correction['followup_kind']),
                         (ids[0], task['id'], '订正'))
        self.assertFalse(app.homework_answer_record(correction, task['id']))
        for ident in ids:
            self.assertEqual(next(r for r in state['records'] if r['id'] == ident)['linked_task_id'], task['id'])
        for t in state['tasks']:
            if t['id'] in before_tasks:
                for key in ('child', 'title', 'original_status', 'update', 'history'):
                    self.assertEqual(t.get(key), before_tasks[t['id']].get(key), (t['id'], key))

    def test_direct_wrong_refuses_foreign_non_homework_missing_and_explicit_feedback_context(self):
        mine = app.new_task(dict(child='示例甲', title='虚构同名作业', category='homework'))
        theirs = app.new_task(dict(child='示例乙', title='虚构同名作业', category='homework'))
        notice = app.new_task(dict(child='示例甲', title='虚构同名作业', category='todo'))
        gone = app.new_task(dict(child='示例甲', title='虚构同名作业', category='homework'))
        with app.connect() as c:
            c.execute('DELETE FROM manual_tasks WHERE id=?', (gone['id'],))
        photo = self.upload('虚构同名作业.png', PNG)
        doc = self.upload('虚构说明.txt', b'synthetic text')
        self.request('/api/state')

        def body(**extra):
            return dict(child='示例甲', day='2026-11-02', subject='语文', request_key=uuid.uuid4().hex,
                        task_id=mine['id'], items=[dict(attachment='', label='第1个词', answer='窗处')]) | extra
        for task_id in (theirs['id'], notice['id'], gone['id'], 'MANUAL-' + '0' * 20):
            self.direct_refused(body(task_id=task_id), 409, 'wrong_task_changed')
        self.direct_refused(body(child='示例乙'), 409, 'wrong_task_changed')
        for extra in (dict(feedback_record_id=None), dict(feedback_created='2026-11-02T08:00:00'),
                      dict(feedback_linked_at='2026-11-02T08:00:00'), dict(feedback_created=''),
                      dict(feedback_record_id=0, feedback_created='2026-11-02T08:00:00'),
                      dict(feedback_record_id=99)):
            self.direct_refused(body(**extra), 400)
        self.direct_refused(body(feedback_record_id=99, feedback_created='2026-11-02T08:00:00'),
                            409, 'wrong_feedback_changed')
        region = dict(x=0.1, y=0.1, width=0.5, height=0.5, natural_width=1, natural_height=1)
        for item in (dict(attachment=photo, label='第1题', region=region),
                     dict(attachment='f' * 32, label='第1题'), dict(attachment=doc, label='第1题')):
            self.direct_refused(body(items=[item]), 400)
        self.assertEqual(self.request('/api/state')[1]['records'], [])
        status, out = self.request('/api/wrong/save', body())
        self.assertEqual(status, 200, out)
        records = self.request('/api/state')[1]['records']
        self.assertEqual([(r['linked_task_id'], r['related_record_id'], r['attachments']) for r in records],
                         [(mine['id'], None, [])])

    def test_direct_wrong_batch_rolls_back_when_a_later_item_fails(self):
        task = app.new_task(dict(child='示例甲', title='虚构整批作业', category='homework'))
        body = dict(child='示例甲', day='2026-11-02', subject='数学', request_key=uuid.uuid4().hex, task_id=task['id'],
                    items=[dict(attachment='', label='第1题', answer='12'), dict(attachment='', label='第2题', answer='9')])
        self.request('/api/state')
        original = app.save_record
        calls = []

        def flaky(record, **kwargs):
            calls.append(record['request_key'])
            if len(calls) == 2:
                raise app.RecordError('虚构：第二条写入失败', 409, 'synthetic_failure')
            return original(record, **kwargs)
        before = self.stored()
        with patch.object(app, 'save_record', side_effect=flaky):
            status, out = self.request('/api/wrong/save', body)
        self.assertEqual((status, out.get('code')), (409, 'synthetic_failure'), out)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.stored(), before, 'the first item written in the same transaction is rolled back')
        status, out = self.request('/api/wrong/save', body)
        self.assertEqual((status, out.get('count')), (200, 2), out)

    def test_direct_wrong_with_keyed_photo_upload_survives_lost_receipts(self):
        """网页直接分支的原样请求：照片带 P2 X-Request-Key，回执丢失后同 key 重传仍是同一原件；同 key 错题重放只存一条。"""
        task = app.new_task(dict(child='示例甲', title='虚构整页错题作业', category='homework'))
        headers = {'X-Family-Token': app.TOKEN, 'X-File-Name': quote('虚构整页.png'), 'X-Request-Key': uuid.uuid4().hex,
                   'Content-Type': 'application/octet-stream'}
        ids = []
        for _ in range(2):
            status, out = self.request('/api/upload', raw={'body': PNG, 'headers': headers})
            self.assertEqual(status, 200, out)
            ids.append(out['attachment']['id'])
        self.assertEqual(ids[0], ids[1], 'a retried keyed upload returns the one saved original')
        body = dict(child='示例甲', day='2026-11-02', subject='', task_id=task['id'], request_key=uuid.uuid4().hex,
                    items=[dict(attachment=ids[0], label='第5题', text='', answer='', correction='', note='')])
        for existing in (False, True):
            status, saved = self.request('/api/wrong/save', body)
            self.assertEqual((status, saved['saved'][0]['existing']), (200, existing), saved)
        state = self.request('/api/state')[1]
        self.assertEqual([(r['linked_task_id'], r['related_record_id'], r['attachments']) for r in state['records']],
                         [(task['id'], None, [ids[0]])])
        self.assertEqual(len([u for u in state['uploads'] if u['name'] == '虚构整页.png']), 1)

    def test_direct_wrong_correction_evidence_reaches_the_day_projection(self):
        """原生同项重开读日视图投影：直接错题的订正保原帮助/练习关系字段，未选保空，不推断。"""
        today = app.dt.datetime.now(app.dt.timezone(app.dt.timedelta(hours=8))).date().isoformat()
        task = app.new_task(dict(child='示例甲', title='虚构直接订正作业', category='homework', due=today))
        status, saved = self.request('/api/wrong/save', dict(child='示例甲', day=today, subject='数学', request_key=uuid.uuid4().hex,
                                                             task_id=task['id'], items=[dict(attachment='', label='第2题', answer='35')]))
        self.assertEqual(status, 200, saved)
        wrong_id = saved['saved'][0]['id']
        for assistance, relation in (('少量提示', '同一道题或同一片段'), ('', '')):
            status, out = self.request('/api/record', dict(child='示例甲', day=today, category='学习进展', subject='数学',
                                                           title='订正：虚构第2题', note='虚构：订正为25。', related_record_id=wrong_id,
                                                           followup_kind='订正', assistance=assistance, practice_relation=relation,
                                                           request_key=uuid.uuid4().hex))
            self.assertEqual(status, 200, out)
        view = app.day_view('child-1', today)
        items = [i for g in view['groups'] + view['closed'] for i in g['items'] if i.get('task_id') == task['id']]
        self.assertTrue(items, 'the homework is on its own day')
        rows = {r['id']: (r['assistance'], r['practice_relation']) for i in items for r in i['records'] if r['related_record_id'] == wrong_id}
        self.assertEqual(sorted(rows.values()), [('', ''), ('少量提示', '同一道题或同一片段')])
        self.assertEqual({w['id'] for i in items for w in i['wrong']}, {wrong_id})

    def test_requires_parent_token(self):
        status, _ = self.request('/api/wrong/annotate',
                                 dict(child='示例甲', attachments=[]),
                                 headers={'Content-Type': 'application/json'})
        self.assertEqual(status, 403)




WAV = b'RIFF' + (36).to_bytes(4, 'little') + b'WAVEfmt ' + (16).to_bytes(4, 'little') + \
    bytes.fromhex('01000100401f0000803e000002001000') + b'data' + (0).to_bytes(4, 'little')


class ManualEntryTest(unittest.TestCase):
    """AC13 虚构开发例。只借原夹具，不继承原测试，避免重复运行充数。"""
    setUp = WrongReviewHTTPTest.setUp
    tearDown = WrongReviewHTTPTest.tearDown
    request = WrongReviewHTTPTest.request
    upload = WrongReviewHTTPTest.upload

    def manual(self):
        return [r for r in self.request('/api/state')[1]['records'] if r['source'] == '错题照片核对']

    def learning(self, name):
        child = next(c for c in self.request('/api/state')[1]['children'] if c['name'] == name)
        status, out = self.request('/api/day?child_id=%s&day=2026-12-03' % child['id'])
        self.assertEqual(status, 200, out)
        return out['learning']['subjects']

    def revisions(self, ident):
        import sqlite3
        with sqlite3.connect(app.DB) as c:
            return c.execute('SELECT COUNT(*) FROM revisions WHERE record_id=?', (ident,)).fetchone()[0]

    def test_text_only_wrong_question_saves_without_task_or_photo(self):
        key = uuid.uuid4().hex
        body = dict(child='示例甲', day='2026-12-01', subject='', request_key=key,
                    items=[{'text': '5－2', 'answer': '3'}])
        status, out = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, out)
        first = next(r for r in self.manual() if r['id'] == out['saved'][0]['id'])
        self.assertIn('学生原答：3', first['note'])
        self.assertIn('家长人工记录（无原作业/照片），未经模型', first['note'])
        self.assertEqual((first['attachments'], first['subject'], first['day']), ([], '', '2026-12-01'))
        self.assertFalse(first.get('linked_task_id'))
        status, again = self.request('/api/wrong/save', body)
        self.assertEqual((status, again['saved'][0]['id'], again['saved'][0]['existing']), (200, first['id'], True))
        status, conflict = self.request('/api/wrong/save', dict(body, items=[{'text': '5＋2', 'answer': '3'}]))
        self.assertEqual(status, 409, conflict)
        self.assertEqual(len(self.manual()), 1)

    def test_progress_note_is_ordinary_learning_record_not_a_wrong_question(self):
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='', request_key=uuid.uuid4().hex,
            items=[{'note': '今天分数应用题在提示后能解释单位1'}]))
        self.assertEqual(status, 400, out)
        self.assertEqual(self.manual(), [])
        audio = self.upload('虚构口述.wav', WAV)
        status, saved = self.request('/api/record', dict(
            child='示例甲', day='2026-12-01', category='学习进展', subject='数学', title='分数应用题观察',
            note='今天分数应用题在提示后能解释单位1', attachments=[audio], request_key=uuid.uuid4().hex))
        self.assertEqual(status, 200, saved)
        subjects = self.learning('示例甲')
        math = next(s for s in subjects if s['subject'] == '数学')
        self.assertEqual([e['record_id'] for e in math['progress']], [saved['record_id']])
        self.assertEqual(math['evidence'], [])
        self.assertEqual(self.manual(), [])

    def test_pending_reason_visible_and_not_counted_as_wrong(self):
        status, out = self.request('/api/wrong/save', dict(
            child='示例乙', day='2026-12-02', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5 ? 2', 'answer': '3', 'unknown_reason': '运算符号模糊，无法判定加减',
                    'topic_hint': '整数加减'}]))
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        record = next(r for r in self.manual() if r['id'] == ident)
        self.assertTrue(record['title'].startswith('【待核】'))
        entry = next(e for s in self.learning('示例乙') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual(entry['state'], '待核')
        self.assertIn('运算符号模糊，无法判定加减', entry['next'])
        status, topics = self.request('/api/wrong/topics?days=all')
        self.assertEqual(status, 200, topics)
        self.assertNotIn('整数加减', json.dumps(topics, ensure_ascii=False))
        import sqlite3
        with sqlite3.connect(app.DB) as c:
            have = c.execute("SELECT name FROM sqlite_master WHERE name='wrong_topics'").fetchone()
            rows = c.execute('SELECT * FROM wrong_topics WHERE record_id=?', (ident,)).fetchall() if have else []
        self.assertEqual(rows, [])

    def test_spoken_wrong_question_keeps_original_audio_and_rejects_non_audio(self):
        audio = self.upload('虚构口述.wav', WAV)
        photo = self.upload('虚构卷.png', PNG)
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-03', subject='语文', request_key=uuid.uuid4().hex,
            items=[{'text': '口述：窗外的窗写错', 'answer': '窗处', 'audio': audio}]))
        self.assertEqual(status, 200, out)
        self.assertEqual(next(r for r in self.manual() if r['id'] == out['saved'][0]['id'])['attachments'], [audio])
        status, bad = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-03', subject='语文', request_key=uuid.uuid4().hex,
            items=[{'text': '口述', 'audio': photo}]))
        self.assertEqual(status, 400, bad)
        self.assertEqual(len(self.manual()), 1)

    def test_independent_entry_still_rejects_region_unknown_child_and_empty(self):
        photo = self.upload('虚构卷.png', PNG)
        region = dict(x=0, y=0, width=1, height=1, natural_width=1, natural_height=1)
        for items, child in (([{'text': '5－2', 'attachment': photo, 'region': region}], '示例甲'),
                             ([{'text': '5－2'}], '不存在的孩子'),
                             ([{'note': ''}], '示例甲')):
            status, out = self.request('/api/wrong/save', dict(
                child=child, day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex, items=items))
            self.assertEqual(status, 400, out)
        self.assertEqual(self.manual(), [])

    def test_merge_never_drops_unlabeled_text(self):
        import family_wrong_review as fwr
        frozen = '题面：5−2=\n学生原答：3\n另有未加标签的老师要求/备注\n家长人工记录；原件按原样保留。'
        with self.assertRaises(fwr.WrongReviewError) as caught:
            fwr.merge_note(frozen, answer='4')
        self.assertEqual(caught.exception.code, 'whole_note_required')
        self.assertEqual(fwr.merge_note(frozen, question='5－2='),
                         frozen.replace('题面：5−2=', '题面：5－2='))
        with self.assertRaises(fwr.WrongReviewError):
            fwr.merge_note('题面：1\n学生原答：2', answer='3\n另起一行')

    def test_correct_question_or_answer_separately_on_the_same_record(self):
        photo = self.upload('虚构卷.png', PNG)
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5＋2', 'answer': '3', 'note': '家长先记', 'attachment': photo}]))
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        rec = next(r for r in self.manual() if r['id'] == ident)
        body = dict(record_id=ident, child='示例甲', expected_created=rec['created'], question='5－2')
        status, fixed = self.request('/api/wrong/correct', body)
        self.assertEqual(status, 200, fixed)
        now = next(r for r in self.manual() if r['id'] == ident)
        for line in ('题面：5－2', '学生原答：3', '家长备注：家长先记'):
            self.assertIn(line, now['note'])
        self.assertEqual((now['attachments'], self.revisions(ident)), ([photo], 1))
        app.dt.datetime.fromisoformat(fixed['created'])
        status, again = self.request('/api/wrong/correct', body)
        self.assertEqual((status, again['replayed'], again['created'], self.revisions(ident)),
                         (200, True, fixed['created'], 1))
        status, stale = self.request('/api/wrong/correct', dict(body, question='5×2'))
        self.assertEqual((status, stale.get('code')), (409, 'record_changed'), stale)
        self.assertEqual(next(r for r in self.manual() if r['id'] == ident)['note'], now['note'])
        status, ans = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲',
                                   expected_created=fixed['created'], answer='7'))
        self.assertEqual(status, 200, ans)
        self.assertIn('题面：5－2', ans['note'])
        self.assertIn('学生原答：7', ans['note'])
        self.assertEqual(self.revisions(ident), 2)
        status, other = self.request('/api/wrong/correct', dict(record_id=ident, child='示例乙',
                                     expected_created=ans['created'], answer='9'))
        self.assertEqual((status, self.revisions(ident)), (404, 2))

    def test_unlabeled_tail_requires_whole_edit_over_http(self):
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5−2=', 'answer': '3'}]))
        ident = out['saved'][0]['id']
        rec = next(r for r in self.manual() if r['id'] == ident)
        lines = rec['note'].split('\n')
        whole = '\n'.join(lines[:2] + ['另有未加标签的老师要求/备注'] + lines[2:])
        status, done = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲',
                                    expected_created=rec['created'], whole_note=whole))
        self.assertEqual(status, 200, done)
        status, err = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲',
                                   expected_created=done['created'], answer='4'))
        self.assertEqual((status, err.get('code')), (409, 'whole_note_required'), err)
        # 整段编辑也是识别更正：原文一字不少地保留在前，只追加“识别已更正/待核”标注；随后的 409 不再改动。
        self.assertEqual(next(r for r in self.manual() if r['id'] == ident)['note'], done['note'])
        self.assertTrue(done['note'].startswith(whole + '\n识别已更正（家长）：'), done['note'])

    def test_unsplittable_question_and_multiline_answer_refuse_with_zero_writes_and_no_op_whole_is_not_saved(self):
        """AC13 改识别错处：合法正文里题面后紧跟家长原样记下的未标注原话（两行原题），孩子原答“3”。单改题面 409、
        把原答改成多行 400（同一 whole_note_required 零写守卫，另一条独立记录）；与原文相同的整段/去空白后相同的原答
        400 nothing_changed，零写、不补“识别已更正”、不清家长核定；家长亲手合并的整段才写同一记录，同一请求重放不重复写。"""
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5＋2\n老师写的未标记原话', 'answer': '3'}]))
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        rec = next(r for r in self.manual() if r['id'] == ident)
        self.assertTrue(rec['note'].startswith('题面：5＋2\n老师写的未标记原话\n学生原答：3\n'), rec['note'])
        status, judged = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲',
                                      expected_created=rec['created'], verdict='wrong'))
        self.assertEqual(status, 200, judged)
        base = dict(record_id=ident, child='示例甲', expected_created=judged['created'])
        before, revs = self.snapshot(), self.revisions(ident)
        for edit, want in ((dict(question='5－2'), (409, 'whole_note_required')),
                           (dict(whole_note=judged['note']), (400, 'nothing_changed')),
                           (dict(whole_note='\n' + judged['note'] + '\n'), (400, 'nothing_changed')),
                           (dict(answer=' 3 '), (400, 'nothing_changed'))):
            status, err = self.request('/api/wrong/correct', dict(base, **edit))
            self.assertEqual((status, err.get('code')), want, (edit, err))
            self.assertEqual((self.snapshot(), self.revisions(ident)), (before, revs), edit)
        self.assertIn('家长核定：', next(r for r in self.manual() if r['id'] == ident)['note'])
        merged = judged['note'].replace('题面：5＋2', '题面：5－2')
        status, done = self.request('/api/wrong/correct', dict(base, whole_note=merged))
        self.assertEqual(status, 200, done)
        now = next(r for r in self.manual() if r['id'] == ident)
        self.assertEqual((now['id'], now['attachments'], self.revisions(ident)), (ident, rec['attachments'], revs + 1))
        self.assertTrue(now['note'].startswith('题面：5－2\n老师写的未标记原话\n学生原答：3\n'), now['note'])
        status, again = self.request('/api/wrong/correct', dict(base, whole_note=merged))
        self.assertEqual((status, again.get('replayed'), again.get('created'), self.revisions(ident)),
                         (200, True, done['created'], revs + 1), again)
        # 400 的独立记录：标注可无损拆分，只是新原答是多行。
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '7−1', 'answer': '8'}]))
        other = out['saved'][0]['id']
        rec2 = next(r for r in self.manual() if r['id'] == other)
        before = self.snapshot()
        status, err = self.request('/api/wrong/correct', dict(record_id=other, child='示例甲',
                                   expected_created=rec2['created'], answer='8\n另起一行'))
        self.assertEqual((status, err.get('code')), (400, 'whole_note_required'), err)
        self.assertEqual((self.snapshot(), self.revisions(other)), (before, 0))

    @unittest.skipUnless(shutil.which('xcrun'), '需要 macOS 系统 swiftc')
    def test_native_recognition_draft_keeps_refused_drafts_against_the_same_server(self):
        """Mac 改识别错处：用系统 swiftc 编译真实的 RecognitionDraft（RecognitionSheet 同一份规则）与 WorkspaceClient，
        不含 Sources/main.swift，不建 NSApplication、窗口或浏览器，只连本测试起的虚构后台。独立的 409（题面后有未标注原话）
        与 400（多行原答）两条：拒绝后草稿只读留着、整段从原正文起、未改的整段与只差首尾空行的整段都不发；亲手合并的整段
        才写同一记录，同一请求重试只确认、不重复写。不能代替可见原生点击验收。"""
        cases = []
        for name, text, answer, edit, old, new in (
                ('unlabeled_question_tail_409', '5＋2\n老师写的未标记原话', '3', {'question': '5－2'}, '题面：5＋2', '题面：5－2'),
                ('multiline_answer_400', '9−4', '6', {'answer': '6\n5'}, '学生原答：6', '学生原答：6\n5')):
            status, out = self.request('/api/wrong/save', dict(
                child='示例甲', day='2026-12-02', subject='数学', request_key=uuid.uuid4().hex,
                items=[{'text': text, 'answer': answer}]))
            self.assertEqual(status, 200, out)
            rec = next(r for r in self.manual() if r['id'] == out['saved'][0]['id'])
            cases.append(dict(edit, name=name, id=rec['id'], child='示例甲', created=rec['created'], note=rec['note'],
                              merged=rec['note'].replace(old, new, 1)))
        arch = 'arm64' if platform.machine() == 'arm64' else 'x86_64'
        sources = pathlib.Path(__file__).resolve().parent / 'packaging' / 'macos' / 'Sources'
        with tempfile.TemporaryDirectory(prefix='synthetic-recognition-draft-') as tmp:
            main, binary = pathlib.Path(tmp) / 'check.swift', pathlib.Path(tmp) / 'recognition-draft-check'
            main.write_text(NATIVE_RECOGNITION_DRAFT_CHECK)
            build = subprocess.run(['xcrun', 'swiftc', '-swift-version', '5', '-parse-as-library', '-target', arch + '-apple-macos13.0',
                                    *(str(sources / n) for n in ('DesktopPolicy.swift', 'WorkspaceAPI.swift', 'Workspace.swift')),
                                    str(main), '-o', str(binary)], capture_output=True, text=True, timeout=900)
            self.assertEqual(build.returncode, 0, build.stderr[-4000:])
            run = subprocess.run([str(binary), 'http://127.0.0.1:%d' % self.server.server_port, app.TOKEN, json.dumps(cases, ensure_ascii=False)],
                                 capture_output=True, text=True, timeout=120)
        report = json.loads(run.stdout) if run.stdout.strip().startswith('{') else {}
        self.assertEqual((report.get('failures'), run.returncode), ([], 0), run.stdout[-4000:] + run.stderr[-2000:])
        for case in cases:
            got, now = report[case['name']], next(r for r in self.manual() if r['id'] == case['id'])
            self.assertEqual((got['replayed'], got['replay_created'], got['created']), (True, now['created'], now['created']), got)
            self.assertEqual(self.revisions(case['id']), 1, case['name'])  # 只有亲手合并的那一次写入
            self.assertTrue(now['note'].startswith(case['merged'] + '\n识别已更正（家长）：'), now['note'])
        self.assertEqual(report['unlabeled_question_tail_409']['refused_status'], 409)
        self.assertEqual(report['multiline_answer_400']['refused_status'], 400)


    def test_web_panel_reads_learning_without_a_day_parameter(self):
        child = next(c for c in self.request('/api/state')[1]['children'] if c['name'] == '示例甲')
        status, out = self.request('/api/day?child_id=' + child['id'])
        self.assertEqual(status, 200, out)
        self.assertTrue(out['today'])
        self.assertIn('subjects', out['learning'])


    def snapshot(self):
        import sqlite3
        with sqlite3.connect(app.DB) as c:
            return '\n'.join(c.iterdump())

    def test_stale_page_is_not_a_replay_when_another_session_changed_the_basis(self):
        """Root 复现：旧页面带 v1 再发同一更正，而另一会话已合法改了日期和题面 → 409 零写；真正自重放仍 200。"""
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5＋2', 'answer': '3'}]))
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        v1 = next(r for r in self.manual() if r['id'] == ident)
        status, other = self.request('/api/record', dict(
            id=ident, child='示例甲', day='2026-12-02', category=v1['category'], subject=v1['subject'], title=v1['title'],
            note=v1['note'].replace('题面：5＋2', '题面：5−2'), source=v1['source'], attachments=v1['attachments'],
            expected_created=v1['created']))  # 另一会话的合法编辑带它读到的版本（错题通用编辑现须带版本）
        self.assertEqual(status, 200, other)
        v2 = next(r for r in self.manual() if r['id'] == ident)
        self.assertEqual((v2['day'], v2['note'].split('\n')[0]), ('2026-12-02', '题面：5−2'))
        before, revs = self.snapshot(), self.revisions(ident)
        status, stale = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲',
                                     expected_created=v1['created'], question='5−2'))
        self.assertEqual((status, stale.get('code')), (409, 'record_changed'), stale)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.revisions(ident), revs)
        # 对照：真正自己的更正与同一请求重放
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5＋2', 'answer': '3'}]))
        mine = out['saved'][0]['id']
        w1 = next(r for r in self.manual() if r['id'] == mine)
        body = dict(record_id=mine, child='示例甲', expected_created=w1['created'], question='5−2')
        status, first = self.request('/api/wrong/correct', body)
        self.assertEqual((status, first['replayed']), (200, False), first)
        before = self.snapshot()
        status, again = self.request('/api/wrong/correct', body)
        self.assertEqual((status, again['replayed'], again['record_id'], again['created']), (200, True, mine, first['created']))
        self.assertEqual((self.snapshot(), self.revisions(mine)), (before, 1))


    def test_batch_style_note_answer_edit_and_learning_entry_has_originals(self):
        import family_wrong_review as fwr
        note = '题面：5＋2\n学生原答：3\n参考答案：3\n判断依据：减法\n原图：本卷第1页；照片批次第1版\n判断来源：AI判断'
        self.assertEqual(fwr.merge_note(note, answer='7'), note.replace('学生原答：3', '学生原答：7'))
        photo = self.upload('虚构卷.png', PNG)
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5＋2', 'answer': '3', 'attachment': photo, 'note': '长备注' * 300}]))
        self.assertEqual(status, 200, out)
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == out['saved'][0]['id'])
        self.assertEqual(entry['attachments'], [photo])
        self.assertTrue(entry['note_truncated'])
        self.assertIn('长备注' * 300, entry['full_note'])

    def test_topic_link_becomes_history_after_recognition_correction(self):
        import sqlite3
        import family_taxonomy
        status, out = self.request('/api/wrong/save', dict(
            child='示例甲', day='2026-12-01', subject='数学', request_key=uuid.uuid4().hex,
            items=[{'text': '5＋2', 'answer': '3'}]))
        ident = out['saved'][0]['id']
        child = next(c for c in self.request('/api/state')[1]['children'] if c['name'] == '示例甲')
        with sqlite3.connect(app.DB) as c:
            c.row_factory = sqlite3.Row
            family_taxonomy.ensure_schema(c)
            record = family_taxonomy.wrong_record(app, c, child['id'], ident)
            family_taxonomy._link_write(c, child['id'], record, 'cnm_010', 'confirmed', 'synthetic-link-1')
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual([t['basis'] for t in entry['topics']], ['current'])
        rec = next(r for r in self.manual() if r['id'] == ident)
        status, fixed = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲',
                                     expected_created=rec['created'], question='5－2'))
        self.assertEqual(status, 200, fixed)
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual([t['basis'] for t in entry['topics']], ['history'])
        self.assertTrue(any('只作历史' in ' '.join(line) for line in entry['lines']))


    def day(self, name):
        child = next(c for c in self.request('/api/state')[1]['children'] if c['name'] == name)
        status, out = self.request('/api/day?child_id=%s&day=2026-12-03' % child['id'])
        self.assertEqual(status, 200, out)
        return out

    def states(self, name, ident):
        out = self.day(name)
        wrong = next(r for g in out['wrong'] for r in g['items'] if r['id'] == ident)
        learn = next(e for s in out['learning']['subjects'] for e in s['evidence'] if e['record_id'] == ident)
        return wrong['state'], learn['state']

    def test_photo_recognition_correction_stops_counting_the_old_wrong(self):
        """Root 002：原图5−2/原答3，固定回执识别成5＋2（知识点候选加法）→保存→只改题面；不再计当前答错/待订正/知识点。"""
        photo = self.upload('虚构5减2.png', PNG)
        fake = {'pages': [{'page': 1, 'regions': [{'kind': 'wrong_item', 'box': {'x': 10, 'y': 10, 'w': 500, 'h': 120},
                 'label': '第1题', 'text': '5＋2=', 'answer': '3', 'correction': '', 'uncertain': False, 'topic_hint': '加法'}]}],
                'uncertainties': []}
        with patch.object(fwq, 'annotate_pages', return_value=fake) as model:
            status, drafted = self.request('/api/wrong/annotate', dict(child='示例甲', attachments=[photo]))
        self.assertEqual((status, model.call_count), (200, 1), drafted)
        status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-02', subject='数学', request_key=uuid.uuid4().hex,
                                   items=[{'attachment': photo, 'label': '第1题', 'text': '5＋2=', 'answer': '3', 'topic_hint': '加法'}]))
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        # 普通仍错对照：未更正的同类错题照常计数
        status, plain = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-02', subject='数学', request_key=uuid.uuid4().hex,
                                     items=[{'text': '9−4=', 'answer': '6', 'topic_hint': '减法'}]))
        plain_id = plain['saved'][0]['id']
        # 普通待核对照
        status, unknown = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-02', subject='数学', request_key=uuid.uuid4().hex,
                                       items=[{'text': '5 ? 2', 'answer': '3', 'unknown_reason': '运算符号模糊', 'topic_hint': '乘法'}]))
        unknown_id = unknown['saved'][0]['id']
        self.assertEqual(self.states('示例甲', ident), ('待订正', '待订正'))
        topics = json.dumps(self.request('/api/wrong/topics?days=all')[1], ensure_ascii=False)
        self.assertIn('加法', topics)
        rec = next(r for r in self.manual() if r['id'] == ident)
        status, fixed = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=rec['created'], question='5−2='))
        self.assertEqual(status, 200, fixed)
        self.assertIn('学生原答：3', fixed['note'])
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        self.assertEqual(self.states('示例甲', plain_id), ('待订正', '待订正'))
        self.assertEqual(self.states('示例甲', unknown_id), ('待核', '待核'))
        topics = json.dumps(self.request('/api/wrong/topics?days=all')[1], ensure_ascii=False)
        self.assertNotIn('加法', topics)
        self.assertNotIn('乘法', topics)
        self.assertIn('减法', topics)
        after = next(r for r in self.manual() if r['id'] == ident)
        self.assertEqual((after['attachments'], after['day']), ([photo], '2026-12-02'))
        self.assertEqual(self.revisions(ident), 1)
        # 家长核定：仍是错题 → 回到待订正，但旧“加法”提示不复用；识别误差 → 不算错，不计数
        status, still = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=fixed['created'], verdict='wrong'))
        self.assertEqual(status, 200, still)
        self.assertEqual(self.states('示例甲', ident), ('待订正', '待订正'))
        self.assertNotIn('加法', json.dumps(self.request('/api/wrong/topics?days=all')[1], ensure_ascii=False))
        status, again = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=fixed['created'], verdict='wrong'))
        self.assertEqual((status, again['replayed'], self.revisions(ident)), (200, True, 2))
        status, ok = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=still['created'], verdict='not_wrong'))
        self.assertEqual(status, 200, ok)
        self.assertEqual(self.states('示例甲', ident), ('不算错', '不算错'))
        status, bad = self.request('/api/wrong/correct', dict(record_id=unknown_id, child='示例甲',
                                   expected_created=next(r for r in self.manual() if r['id'] == unknown_id)['created'], verdict='maybe'))
        self.assertEqual(status, 400, bad)
        self.assertEqual(self.states('示例甲', unknown_id), ('待核', '待核'))


    def test_manual_photo_question_keeps_its_region_and_reopens_the_same_record(self):
        """AC13：没有原作业的人工照片题，框出一道题、分别写题面/原答；重放同号、换框409；改题面后重开仍是同一记录与同一范围。"""
        import struct, zlib

        def png(w, h):
            raw = b''.join(b'\x00' + b'\xff\xff\xff' * w for _ in range(h))
            chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
            return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                    + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
        photo = self.upload('虚构题图.png', png(120, 90))
        region = dict(x=0.1, y=0.2, width=0.5, height=0.4, natural_width=120, natural_height=90)
        body = dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                    items=[{'attachment': photo, 'region': region, 'text': '5＋2', 'answer': '3'}])
        status, out = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        rec = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        self.assertEqual((rec['attachments'], rec['wrong_region']['upload_id'], rec['wrong_region']['current'], rec['wrong_region']['x']),
                         ([photo], photo, True, 0.1))
        status, again = self.request('/api/wrong/save', body)
        self.assertEqual((status, again['saved'][0]['id'], again['saved'][0]['existing']), (200, ident, True))
        status, moved = self.request('/api/wrong/save', dict(body, items=[dict(body['items'][0], region=dict(region, x=0.2))]))
        self.assertEqual((status, moved.get('code')), (409, 'request_conflict'), moved)
        status, fixed = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=rec['created'], question='5−2'))
        self.assertEqual(status, 200, fixed)
        now = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        self.assertIn('学生原答：3', now['note'])
        self.assertIn('题面：5−2', now['note'])
        self.assertEqual((now['wrong_region']['current'], now['wrong_region']['x'], now['attachments']), (True, 0.1, [photo]))
        self.assertEqual(len(self.manual()), 1)


    def test_learning_header_and_state_follow_the_current_basis_even_after_an_old_correction(self):
        """首行与状态同一派生：识别更正后首行即待核；有旧订正的题更正原依据后也是待核（旧订正只作历史），核定不算错亦然。"""
        status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                                   items=[{'text': '5＋2', 'answer': '3'}]))
        ident = out['saved'][0]['id']
        rec = next(r for r in self.manual() if r['id'] == ident)
        status, follow = self.request('/api/record', dict(child='示例甲', day='2026-12-03', category='学习进展', subject='数学',
                                      title='虚构订正', note='孩子重新算了一遍', related_record_id=ident, followup_kind='订正',
                                      request_key=uuid.uuid4().hex))
        self.assertEqual(status, 200, follow)
        self.assertEqual(self.states('示例甲', ident), ('已订正', '已订正'))
        rec = next(r for r in self.manual() if r['id'] == ident)
        status, fixed = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=rec['created'], question='5−2'))
        self.assertEqual(status, 200, fixed)
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual(entry['lines'][0], ['原错题', '2026-12-03 · 待核'])
        self.assertIn('之前的订正/复测只作历史', entry['next'])
        status, ok = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=fixed['created'], verdict='not_wrong'))
        self.assertEqual(status, 200, ok)
        self.assertEqual(self.states('示例甲', ident), ('不算错', '不算错'))
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual(entry['lines'][0], ['原错题', '2026-12-03 · 不算错'])
        status, still = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=ok['created'], verdict='wrong'))
        self.assertEqual(status, 200, still)
        # 题面已由5＋2改成5−2：旧订正是旧题面下的，核定仍错后也只作历史（仍在跟进历史里），当前要先订正；之后新记的订正照常算。
        self.assertEqual(self.states('示例甲', ident), ('待订正', '待订正'))
        row = next(r for g in self.day('示例甲')['wrong'] for r in g['items'] if r['id'] == ident)
        self.assertEqual([f['id'] for f in row['followups']], [follow['record_id']])
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual(entry['lines'][0], ['原错题', '2026-12-03 · 待订正'])
        self.assertIn('之前的订正/复测只作历史', entry['next'])
        status, again = self.request('/api/record', dict(child='示例甲', day='2026-12-03', category='学习进展', subject='数学',
                                     title='虚构订正（更正后）', note='按5−2重新订正', related_record_id=ident, followup_kind='订正',
                                     request_key=uuid.uuid4().hex))
        self.assertEqual(status, 200, again)
        self.assertEqual(self.states('示例甲', ident), ('已订正', '已订正'))

    def _save(self, name, **item):
        status, out = self.request('/api/wrong/save', dict(child=name, day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex, items=[item]))
        self.assertEqual(status, 200, out)
        return out['saved'][0]['id']

    def _follow(self, name, ident, kind, note='虚构跟进'):
        status, out = self.request('/api/record', dict(child=name, day='2026-12-03', category='学习进展', subject='数学', title='虚构' + kind,
                                   note=note, related_record_id=ident, followup_kind=kind, request_key=uuid.uuid4().hex))
        self.assertEqual(status, 200, out)
        return out['record_id']

    def _record(self, ident):
        return next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)

    def _correct(self, ident, **edit):
        status, out = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=self._record(ident)['created'], **edit))
        self.assertEqual(status, 200, out)
        return out

    def _raw(self, ident):
        import sqlite3
        with sqlite3.connect(app.DB) as c:
            return c.execute('SELECT * FROM records WHERE id=?', (ident,)).fetchone()

    def test_recheck_before_an_original_correction_stays_history_after_still_wrong(self):
        """AC08/AC13照片错题：先有独立复测，家长把原题(-9)+4改成(-9)+5并核定仍错，没有新复测：错题本与学习进展同为待订正；旧复测原行、
        关联与原图字节不变且仍在跟进历史；同一版本反复读、核定重放不写、不调模型或DeepTutor。改旧复测的文字不让它变新；更正之后新记的
        复测照常推进，核定往返与改标题不改依据；改回原题也是一次更正。未更正的题、另一个孩子不受影响。"""
        import hashlib
        import family_deeptutor
        photo = self.upload('虚构错题原图.png', PNG)
        ident = self._save('示例甲', text='(-9)+4=?', answer='-14', attachment=photo)
        old = self._follow('示例甲', ident, '复测', '虚构：旧题相近的新题独立尝试通过')
        plain, fixed_only, open_only = (self._save('示例甲', text=t, answer=a) for t, a in (('7-9=?', '2'), ('3×4=?', '7'), ('8÷2=?', '3')))
        self._follow('示例甲', plain, '复测')
        self._follow('示例甲', fixed_only, '订正')
        other = self._save('示例乙', text='(-9)+4=?', answer='-14')
        self._follow('示例乙', other, '复测')
        self.assertEqual(self.states('示例甲', ident), ('已复测', '已复测'))
        old_row = self._raw(old)
        fixed = self._correct(ident, question='(-9)+5=?')
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        self._correct(ident, verdict='wrong')
        saved = self._raw(ident)
        with patch.object(family_deeptutor, 'call', side_effect=AssertionError('读取不调DeepTutor')), \
                patch.object(fwq, 'annotate_pages', side_effect=AssertionError('读取不调模型')):
            for _ in range(2):
                self.assertEqual(self.states('示例甲', ident), ('待订正', '待订正'))
            state = self.request('/api/state')[1]
            status, again = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=fixed['created'], verdict='wrong'))
        self.assertEqual((status, again.get('replayed'), self.revisions(ident)), (200, True, 2))
        kid = next(c['id'] for c in state['children'] if c['name'] == '示例甲')
        self.assertEqual(next(r for g in state['today_view'][kid]['wrong'] for r in g['items'] if r['id'] == ident)['state'], '待订正')
        self.assertEqual((self._raw(ident), self._raw(old)), (saved, old_row))
        row = next(r for g in self.day('示例甲')['wrong'] for r in g['items'] if r['id'] == ident)
        self.assertEqual((row['attachments'], [f['id'] for f in row['followups']]), ([photo], [old]))
        self.assertIn('题面：(-9)+5=?', row['note'])
        entry = next(e for s in self.learning('示例甲') for e in s['evidence'] if e['record_id'] == ident)
        self.assertEqual(entry['lines'][0], ['原错题', '2026-12-03 · 待订正'])
        self.assertIn('之前的订正/复测只作历史', entry['next'])
        c = HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            c.request('GET', '/upload/' + photo, headers={'X-Family-Token': app.TOKEN})
            self.assertEqual(hashlib.sha256(c.getresponse().read()).hexdigest(), hashlib.sha256(PNG).hexdigest())
        finally:
            c.close()
        # 改旧复测的文字：它的版本时间变新，但仍是更正之前做的，不当更正之后的复测
        o = self._record(old)
        status, edited = self.request('/api/record', dict({k: o[k] for k in ('id', 'child', 'day', 'category', 'subject', 'title', 'source')},
                                      note=o['note'] + '（家长补记）'))
        self.assertEqual(status, 200, edited)
        self.assertEqual(self.states('示例甲', ident), ('待订正', '待订正'))
        # 更正之后才记的复测在当前依据下，照常推进；核定往返、改标题是管理性修改，不改依据
        new = self._follow('示例甲', ident, '复测', '虚构：按(-9)+5重新独立复测')
        self.assertEqual(self.states('示例甲', ident), ('已复测', '已复测'))
        self._correct(ident, verdict='not_wrong')
        self.assertEqual(self.states('示例甲', ident), ('不算错', '不算错'))
        self._correct(ident, verdict='wrong')
        self.assertEqual(self.states('示例甲', ident), ('已复测', '已复测'))
        cur = self._record(ident)
        status, meta = self.request('/api/record', dict({k: cur[k] for k in ('id', 'child', 'day', 'category', 'subject', 'title', 'note', 'source')},
                                    title=cur['title'] + '（家长改题号）', expected_created=cur['created']))
        self.assertEqual(status, 200, meta)
        self.assertEqual(self.states('示例甲', ident), ('已复测', '已复测'))
        # 改回原题也是一次识别更正：之前的复测（含更正后的那次）都只作历史
        self._correct(ident, question='(-9)+4=?')
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        self._correct(ident, verdict='wrong')
        self.assertEqual(self.states('示例甲', ident), ('待订正', '待订正'))
        row = next(r for g in self.day('示例甲')['wrong'] for r in g['items'] if r['id'] == ident)
        self.assertEqual((row['attachments'], sorted(f['id'] for f in row['followups'])), ([photo], sorted([old, new])))
        self.assertEqual(self.states('示例甲', plain), ('已复测', '已复测'))
        self.assertEqual(self.states('示例甲', fixed_only), ('已订正', '已订正'))
        self.assertEqual(self.states('示例甲', open_only), ('待订正', '待订正'))
        self.assertEqual(self.states('示例乙', other), ('已复测', '已复测'))
        self.assertNotIn(other, [r['id'] for g in self.day('示例甲')['wrong'] for r in g['items']])

    def test_parent_verdict_keeps_the_basis_but_a_problem_change_does_not(self):
        """家长核定是管理性核对，不改依据：原本待核的题先记订正，核定仍错后订正照算；改题面之前的订正只作历史，改题面之后（待核期间）
        才记的复测在核定仍错后照算；待核期间一律待核。"""
        pending = self._save('示例甲', text='5 ? 2', answer='3', unknown_reason='运算符号模糊')
        self._follow('示例甲', pending, '订正')
        self.assertEqual(self.states('示例甲', pending), ('待核', '待核'))
        self._correct(pending, verdict='wrong')
        self.assertEqual((self.states('示例甲', pending), self.revisions(pending)), (('已订正', '已订正'), 1))
        ident = self._save('示例甲', text='6+1=?', answer='8')
        before = self._follow('示例甲', ident, '订正')
        self._correct(ident, question='6+2=?')
        after = self._follow('示例甲', ident, '复测', '虚构：更正后待核期间的独立复测')
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        self._correct(ident, verdict='wrong')
        self.assertEqual(self.states('示例甲', ident), ('已复测', '已复测'))
        row = next(r for g in self.day('示例甲')['wrong'] for r in g['items'] if r['id'] == ident)
        self.assertEqual([f['id'] for f in row['followups']], [before, after])


    def test_framed_photo_without_text_saves_as_pending_with_honest_provenance(self):
        """人工选图并框出一道、不写题面/原答：存为待核（不造题面、不判对错）；来源写家长人工选图、未经模型；不框整张图零文字拒绝。"""
        import struct, zlib

        def png(w, h):
            raw = b''.join(b'\x00' + b'\xff\xff\xff' * w for _ in range(h))
            chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
            return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                    + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
        photo = self.upload('虚构整页.png', png(160, 120))
        region = dict(x=0.1, y=0.1, width=0.4, height=0.3, natural_width=160, natural_height=120)
        status, bad = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                                   manual=True, items=[{'attachment': photo}]))
        self.assertEqual(status, 400, bad)
        self.assertIn('框出', bad['error'])
        body = dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex, manual=True,
                    items=[{'attachment': photo, 'region': region}])
        status, out = self.request('/api/wrong/save', body)
        self.assertEqual(status, 200, out)
        ident = out['saved'][0]['id']
        rec = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        self.assertNotIn('题面：', rec['note'])
        self.assertNotIn('学生原答：', rec['note'])
        self.assertIn('家长人工选图记录（可框题），未经模型', rec['note'])
        self.assertNotIn('由照片标注生成', rec['note'])
        self.assertEqual((rec['wrong_region']['current'], rec['wrong_region']['x'], rec['day'], rec['subject']), (True, 0.1, '2026-12-03', '数学'))
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        status, again = self.request('/api/wrong/save', body)
        self.assertEqual((status, again['saved'][0]['id'], again['saved'][0]['existing']), (200, ident, True))
        self.assertEqual(len(self.manual()), 1)
        status, bad = self.request('/api/wrong/save', dict(body, request_key=uuid.uuid4().hex, manual='yes'))
        self.assertEqual(status, 400, bad)


    def test_progress_originals_and_full_note_reopen_from_the_learning_card(self):
        """人工进展附照片与原音：同一原记录在学习进展条目里带回原件（真实类型）与完整原话；原件字节一致；不串孩子、不当错题。"""
        import hashlib
        audio = self.upload('虚构口述.wav', WAV)
        photo = self.upload('虚构进展.png', PNG)
        long = '今天分数应用题在提示后能解释单位1。' + '孩子自己又讲了一遍。' * 80
        status, saved = self.request('/api/record', dict(child='示例甲', day='2026-12-02', category='学习进展', subject='数学',
                                     title='分数应用题观察', note=long, attachments=[photo, audio], request_key=uuid.uuid4().hex))
        self.assertEqual(status, 200, saved)
        entry = next(e for s in self.learning('示例甲') for e in (s.get('progress') or []) if e['record_id'] == saved['record_id'])
        self.assertEqual((entry['attachments'], entry['day'], entry['full_note']), ([photo, audio], '2026-12-02', long))
        self.assertEqual([(o['id'], o['mime']) for o in entry['originals']], [(photo, 'image/png'), (audio, 'audio/wav')])
        c = HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        try:
            c.request('GET', '/upload/' + audio, headers={'X-Family-Token': app.TOKEN})
            body = c.getresponse().read()
        finally:
            c.close()
        self.assertEqual(hashlib.sha256(body).hexdigest(), hashlib.sha256(WAV).hexdigest())
        self.assertFalse(any(e['record_id'] == saved['record_id'] for s in self.learning('示例乙') for e in (s.get('progress') or [])))
        self.assertEqual(self.manual(), [])


    def test_day_projection_carries_the_saved_region_of_a_manual_photo_question(self):
        """原生重开读回同一框：/api/day 的错题行带服务端同一守卫读出的 wrong_region；未框的记录不带；原件不变。"""
        import struct, zlib

        def png(w, h):
            raw = b''.join(b'\x00' + b'\xff\xff\xff' * w for _ in range(h))
            chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
            return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                    + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
        photo = self.upload('虚构框题.png', png(400, 300))
        region = dict(x=0.1, y=0.2, width=0.5, height=0.5, natural_width=400, natural_height=300)
        status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                                   manual=True, items=[{'attachment': photo, 'region': region}]))
        self.assertEqual(status, 200, out)
        framed = out['saved'][0]['id']
        status, plain = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                                     items=[{'text': '9−4', 'answer': '6'}]))
        rows = {r['id']: r for g in self.day('示例甲')['wrong'] for r in g['items']}
        got = rows[framed]['wrong_region']
        self.assertEqual((got['upload_id'], got['current'], got['x'], got['y'], got['width'], got['height'], got['natural_width'], got['natural_height']),
                         (photo, True, 0.1, 0.2, 0.5, 0.5, 400, 300))
        self.assertEqual(rows[framed]['attachments'], [photo])
        self.assertNotIn('wrong_region', rows[plain['saved'][0]['id']])


    def test_topic_items_keep_only_current_basis_records(self):
        """同知识点下：识别更正过的旧题（待核、再核定仍错也一样）不进当前知识点样题/建议/变式；独立的当前同知识点题照常计入。"""
        def save(label):
            status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                                       items=[{'label': label, 'text': '5＋2=', 'answer': '3', 'topic_hint': '加法'}]))
            self.assertEqual(status, 200, out)
            return out['saved'][0]['id']
        corrected, current = save('第1题'), save('第2题')
        before = json.dumps(self.request('/api/wrong/topic?name=' + quote('加法'))[1], ensure_ascii=False)
        self.assertIn('第1题', before)
        self.assertIn('第2题', before)
        rec = next(r for r in self.manual() if r['id'] == corrected)
        status, fixed = self.request('/api/wrong/correct', dict(record_id=corrected, child='示例甲', expected_created=rec['created'], question='5−2='))
        self.assertEqual(status, 200, fixed)
        after = json.dumps(self.request('/api/wrong/topic?name=' + quote('加法'))[1], ensure_ascii=False)
        self.assertNotIn('第1题', after)
        self.assertIn('第2题', after)
        status, still = self.request('/api/wrong/correct', dict(record_id=corrected, child='示例甲', expected_created=fixed['created'], verdict='wrong'))
        self.assertEqual(status, 200, still)
        again = json.dumps(self.request('/api/wrong/topic?name=' + quote('加法'))[1], ensure_ascii=False)
        self.assertNotIn('第1题', again)
        self.assertIn('第2题', again)
        # 旧知识点文字仍留在原记录（只作历史，不删），旧 OCR 题面在修订历史里
        self.assertIn('知识点（家长核对）：加法', next(r for r in self.manual() if r['id'] == corrected)['note'])
        self.assertGreaterEqual(self.revisions(corrected), 1)


    def test_generic_record_edit_cannot_overwrite_a_newer_wrong_correction(self):
        """旧通用表单在专用更正之后保存：409 全库零写；新读版本的元信息修改照常保存；新读版本改正文仍按识别更正回到待核；不能换孩子或来源。"""
        status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-03', subject='数学', request_key=uuid.uuid4().hex,
                                   items=[{'label': '第1题', 'text': '5＋2=', 'answer': '3', 'topic_hint': '加法'}]))
        ident = out['saved'][0]['id']
        old = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        status, fixed = self.request('/api/wrong/correct', dict(record_id=ident, child='示例甲', expected_created=old['created'], question='5−2='))
        self.assertEqual(status, 200, fixed)
        form = {k: old[k] for k in ('id', 'child', 'day', 'category', 'subject', 'title', 'note', 'source')}
        before = self.snapshot()
        for body in (form, dict(form, expected_created=old['created'])):
            status, err = self.request('/api/record', body)
            self.assertEqual((status, err.get('code')), (409, 'record_changed'), err)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.states('示例甲', ident), ('待核', '待核'))
        cur = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        fresh = dict({k: cur[k] for k in ('id', 'child', 'day', 'category', 'subject', 'title', 'note', 'source')}, expected_created=cur['created'])
        for loophole in (dict(fresh, source='家长网页记录'), dict(fresh, child='示例乙', expected_created='旧版本')):
            status, err = self.request('/api/record', loophole)
            self.assertEqual(status, 409, err)
        self.assertEqual(self.snapshot(), before)
        status, meta = self.request('/api/record', dict(fresh, day='2026-12-02', title='数学错题：第1题（家长改题号）'))
        self.assertEqual(status, 200, meta)
        cur = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        self.assertEqual((cur['day'], cur['title'], cur['note']), ('2026-12-02', '数学错题：第1题（家长改题号）', fresh['note']))
        status, text = self.request('/api/record', dict({k: cur[k] for k in ('id', 'child', 'day', 'category', 'subject', 'title', 'source')},
                                    note=cur['note'].replace('学生原答：3', '学生原答：4').split('\n待核')[0].split('\n识别已更正')[0],
                                    expected_created=cur['created']))
        self.assertEqual(status, 200, text)
        cur = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)
        self.assertIn('学生原答：4', cur['note'])
        self.assertIn('识别已更正（家长）', cur['note'])
        self.assertEqual(self.states('示例甲', ident)[0], '待核')
        self.assertNotIn('第1题', json.dumps(self.request('/api/wrong/topic?name=' + quote('加法'))[1], ensure_ascii=False))
        status, plain = self.request('/api/record', dict(child='示例甲', day='2026-12-03', category='学习进展', subject='数学', title='普通进展',
                                     note='普通记录', request_key=uuid.uuid4().hex))
        p = next(r for r in self.request('/api/state')[1]['records'] if r['id'] == plain['record_id'])
        status, edited = self.request('/api/record', dict(id=p['id'], child='示例甲', day=p['day'], category=p['category'], subject=p['subject'],
                                      title='普通进展（改）', note=p['note'], source=p['source']))
        self.assertEqual(status, 200, edited)


class FollowupBasisTest(unittest.TestCase):
    """family_taxonomy.followup_history/followup_state 的旧数据边界：内存库、虚构行，不读写家庭数据、不调模型。"""

    def test_legacy_or_unreadable_history_never_revives_an_older_attempt(self):
        import sqlite3
        import family_taxonomy as ft
        c = sqlite3.connect(':memory:')
        now = '题面：(-9)+5=?\n学生原答：-14\n' + ft.CORRECTED_PREFIX + '旧识别只作历史\n' + ft.VERDICT_PREFIX + ft.STILL_WRONG + '（家长核对）'
        wrong = dict(id=1, source=ft.WRONG_SOURCE, note=now, created='2026-12-03T10:00:00')
        early = dict(id=2, related_record_id=1, followup_kind='复测', created='2026-12-03T09:00:00')
        late = dict(id=3, related_record_id=1, followup_kind='订正', created='2026-12-03T11:00:00')
        rows = [wrong, early, late]
        # 旧库没有修订表或没有修订：最早可见的一版已是更正后的，它之前的跟进不能证明在更正之后
        self.assertEqual(ft.followup_history(c, rows), {2})
        c.execute('CREATE TABLE revisions (id INTEGER PRIMARY KEY, record_id INTEGER, previous TEXT, changed TEXT)')
        self.assertEqual(ft.followup_history(c, rows), {2})
        # 旧版读不出：那次修订按改了依据算
        c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (1,?,?)', ('{坏', '2026-12-03T10:30:00'))
        self.assertEqual(ft.followup_history(c, rows), {2})
        # 只有日期的旧修订时间按当天最晚算：同一天的跟进都不能证明在后
        first = dict(wrong, note='题面：(-9)+4=?\n学生原答：-14', created='2026-12-02T08:00:00')
        c.execute('DELETE FROM revisions')
        c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (1,?,?)', (json.dumps(first, ensure_ascii=False), '2026-12-03'))
        self.assertEqual(ft.followup_history(c, rows), {2, 3})
        # 改过的跟进按它最初一版的保存时间；那一版读不出也不能证明
        c.execute('DELETE FROM revisions')
        c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (1,?,?)', (json.dumps(first, ensure_ascii=False), '2026-12-03T09:30:00'))
        self.assertEqual(ft.followup_history(c, rows), {2})
        c.execute('INSERT INTO revisions (record_id,previous,changed) VALUES (3,?,?)', (json.dumps(dict(late, created='2026-12-03T09:10:00')), '2026-12-03T11:00:00'))
        self.assertEqual(ft.followup_history(c, rows), {2, 3})
        c.execute('UPDATE revisions SET previous=? WHERE record_id=3', ('[]',))
        self.assertEqual(ft.followup_history(c, rows), {2, 3})
        # 改题面那次之后只有家长核定（去掉待核、写上仍错）：核定不改依据，两次之间记的跟进照算
        c.execute('DELETE FROM revisions')
        pending = dict(wrong, note='题面：(-9)+5=?\n学生原答：-14\n' + ft.CORRECTED_PREFIX + '旧识别只作历史\n' + ft.PENDING_PREFIX + '识别已更正',
                       created='2026-12-03T08:30:00')
        c.executemany('INSERT INTO revisions (record_id,previous,changed) VALUES (1,?,?)',
                      [(json.dumps(dict(first, created='2026-12-03T08:00:00')), '2026-12-03T08:30:00'), (json.dumps(pending), '2026-12-03T10:00:00')])
        self.assertEqual(ft.followup_history(c, [wrong, dict(early, created='2026-12-03T08:10:00'), dict(late, created='2026-12-03T09:00:00')]), {2})
        # 从未识别更正的错题：不看修订，订正/复测照旧算当前
        plain = dict(id=4, source=ft.WRONG_SOURCE, note='题面：1+1=?\n学生原答：3\n' + ft.VERDICT_PREFIX + ft.STILL_WRONG, created='2026-12-03T12:00:00')
        self.assertEqual(ft.followup_history(c, [plain, dict(early, id=5, related_record_id=4)]), set())
        # 依据正文只看题面/原答等原文，不看管理标注与空白
        self.assertEqual(ft.basis_text(now), ft.basis_text(' 题面：(-9)+5=?\n\n学生原答：-14 \n' + ft.PENDING_PREFIX + '待核'))
        self.assertNotEqual(ft.basis_text(now), ft.basis_text(first['note']))
        # 同一状态派生：待核、不算错优先；history 不算当前
        self.assertEqual(ft.followup_state(now, [dict(early, followup_basis='history')]), '待订正')
        self.assertEqual(ft.followup_state(now, [dict(early, followup_basis='history'), late]), '已订正')
        self.assertEqual(ft.followup_state(now, [late, early]), '已复测')
        self.assertEqual(ft.followup_state(ft.PENDING_PREFIX + '待核原因', [late]), '待核')
        self.assertEqual(ft.followup_state(ft.VERDICT_PREFIX + ft.NOT_WRONG, [late]), '不算错')


if __name__ == '__main__':
    unittest.main()

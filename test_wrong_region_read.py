"""记一笔框出的一道题：家长明确点“读这道题”才读一次，题面/孩子原答/批改分开成可改草稿（AC13）。

全虚构：原图是程序生成的纯色小图，模型一律是固定假回执（不发出任何请求），不读家庭资料。
"""
import base64
import hashlib
import json
import sqlite3
import struct
import unittest
import uuid
from unittest.mock import patch

import app
import family_llm
import family_wrong_questions as fwq
import test_wrong_review as base
from test_wrong_regions import png


def exif(orientation, order=b'MM'):
    """只含方向标记（0x0112）的最小 TIFF 块。"""
    end = '>' if order == b'MM' else '<'
    return (order + struct.pack(end + 'HI', 42, 8) + struct.pack(end + 'H', 1)
            + struct.pack(end + 'HHI', 0x0112, 3, 1) + struct.pack(end + 'H', orientation) + b'\x00\x00' + struct.pack(end + 'I', 0))


def jpeg(width, height, orientation=None):
    """只有文件头、可选 Exif 方向段和尺寸段的虚构 JPEG（不解码，只供原件核对与假回执）。"""
    app1 = b''
    if orientation is not None:
        body = b'Exif\x00\x00' + exif(orientation, b'II')
        app1 = b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body
    sof = b'\xff\xc0' + struct.pack('>HBHHB', 17, 8, height, width, 3) + b'\x01\x22\x00\x02\x11\x01\x03\x11\x01'
    return b'\xff\xd8' + app1 + sof + b'\xff\xd9'


def png_exif(width, height, orientation):
    data = png(width, height)
    body = exif(orientation)
    import zlib
    chunk = struct.pack('>I', len(body)) + b'eXIf' + body + struct.pack('>I', zlib.crc32(b'eXIf' + body) & 0xffffffff)
    return data[:33] + chunk + data[33:]  # 紧跟 IHDR 之后


def receipt(question='', answer='', marks='', q_unclear='', a_unclear=''):
    return dict(question=dict(text=question, unclear=q_unclear), answer=dict(text=answer, unclear=a_unclear), marks=marks)


class Capture:
    def __init__(self, result):
        self.result, self.calls = result, []

    def __call__(self, messages, schema, name, timeout=60, *, data_path=None):
        self.calls.append(dict(messages=messages, schema=schema, name=name, timeout=timeout))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class RegionReadModelTest(unittest.TestCase):
    """读图草稿的结构：一次既有产品模型请求（这里是假回执），三处分开，不判对错。"""
    image = dict(data=png(200, 100), mime='image/png')
    box = dict(x=100, y=200, w=500, h=400)

    def call(self, result, box=None):
        capture = Capture(result)
        with patch.object(family_llm, 'configuration', return_value=('http://example.invalid/v1/chat/completions', 'synthetic')), \
                patch.object(family_llm, '_chat_json', capture):
            out = fwq.read_region(self.image, box or self.box)
        return out, capture

    def test_reads_printed_question_child_answer_and_marks_apart_in_one_call(self):
        out, capture = self.call(receipt('5＋2', '3', '算式旁有红叉'))
        self.assertEqual(out, receipt('5＋2', '3', '算式旁有红叉'))
        self.assertEqual(len(capture.calls), 1)
        call = capture.calls[0]
        self.assertEqual(call['name'], 'family_wrong_region_read')
        self.assertEqual(call['schema']['required'], ['question', 'answer', 'marks'])
        system = call['messages'][0]['content']
        for phrase in ('印刷', '孩子自己写', '批改', '1000', '不要判断对错', '□'):
            self.assertIn(phrase, system)
        parts = call['messages'][1]['content']
        images = [p for p in parts if p['type'] == 'image_url']
        self.assertEqual([p['image_url']['url'] for p in images],
                         ['data:image/png;base64,' + base64.b64encode(self.image['data']).decode('ascii')])
        self.assertTrue(any(p['type'] == 'text' and json.dumps(dict(box=self.box)) in p['text'] for p in parts))

    def test_a_placeholder_for_an_unclear_symbol_is_always_flagged(self):
        out, _ = self.call(receipt('5□2', '3'))
        self.assertEqual(out['question']['text'], '5□2')
        self.assertTrue(out['question']['unclear'])
        self.assertEqual(out['answer'], dict(text='3', unclear=''))

    def test_malformed_receipt_or_box_never_becomes_a_draft(self):
        for bad in (dict(receipt('5＋2', '3'), correct='7'), dict(question=dict(text='5＋2'), answer=dict(text='3', unclear=''), marks=''),
                    receipt('5＋2\x00', '3')):
            with self.assertRaises(family_llm.LLMDraftError):
                self.call(bad)
        capture = Capture(receipt('1', '2'))
        with patch.object(family_llm, 'configuration', return_value=('http://example.invalid/v1/chat/completions', 'synthetic')), \
                patch.object(family_llm, '_chat_json', capture):
            for box in (dict(x=0, y=0, w=0, h=10), dict(x=900, y=0, w=200, h=10), dict(x=0, y=0, w=10, h=10.5), dict(x=0, y=0, w=10)):
                with self.assertRaises(ValueError):
                    fwq.read_region(self.image, box)
        self.assertEqual(capture.calls, [])


class RegionReadHTTPTest(unittest.TestCase):
    setUp = base.WrongReviewHTTPTest.setUp
    tearDown = base.WrongReviewHTTPTest.tearDown
    request = base.WrongReviewHTTPTest.request
    upload = base.WrongReviewHTTPTest.upload

    def reader(self, result):
        calls = []

        def fake(image, box, timeout=90, *, data_path=None):
            calls.append(dict(sha=hashlib.sha256(image['data']).hexdigest(), mime=image['mime'], box=box))
            if isinstance(result, Exception):
                raise result
            return result
        return calls, patch.object(fwq, 'read_region', side_effect=fake)

    def counts(self):
        with sqlite3.connect(app.DB) as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return (c.execute('SELECT count(*) FROM records').fetchone()[0], c.execute('SELECT count(*) FROM uploads').fetchone()[0],
                    'wrong_regions' in tables)

    def wrong(self, ident):
        return next(r for r in self.request('/api/state')[1]['records'] if r['id'] == ident)

    def entry(self, ident, name='示例甲'):
        child = next(c for c in self.request('/api/state')[1]['children'] if c['name'] == name)
        status, out = self.request('/api/day?child_id=%s&day=2026-12-04' % child['id'])
        self.assertEqual(status, 200, out)
        return next(e for s in out['learning']['subjects'] for e in s['evidence'] if e['record_id'] == ident)

    @staticmethod
    def region(w, h, **change):
        return dict(dict(x=0.1, y=0.2, width=0.5, height=0.4, natural_width=w, natural_height=h), **change)

    def save(self, photo, region, key=None, **item):
        body = dict(child='示例甲', day='2026-12-04', subject='数学', request_key=key or uuid.uuid4().hex, manual=True,
                    items=[dict(dict(attachment=photo, region=region, region_read=True), **item)])
        return self.request('/api/wrong/save', body)

    def test_misread_minus_is_corrected_in_the_question_only(self):
        """原图 5−2、孩子写 3；假回执读成 5＋2/3。只改题面，原答 3、原图和范围原样；读取本身零写入。"""
        image = png(200, 100)
        photo = self.upload('虚构题图.png', image)
        before = self.counts()
        calls, fake = self.reader(receipt('5＋2', '3', '算式旁有红叉'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(200, 100)))
        self.assertEqual(status, 200, out)
        self.assertEqual((out['question'], out['answer'], out['marks']), (dict(text='5＋2', unclear=''), dict(text='3', unclear=''), '算式旁有红叉'))
        self.assertEqual((out['attachment'], out['region']), (photo, self.region(200, 100)))
        self.assertEqual(calls, [dict(sha=hashlib.sha256(image).hexdigest(), mime='image/png', box=dict(x=100, y=200, w=500, h=400))])
        self.assertEqual(self.counts(), before)  # 读取不建记录、不另存原件、不建框表
        key = uuid.uuid4().hex
        status, saved = self.save(photo, self.region(200, 100), key, text='5－2', answer=out['answer']['text'])
        self.assertEqual(status, 200, saved)
        ident = saved['saved'][0]['id']
        rec = self.wrong(ident)
        lines = rec['note'].split('\n')
        self.assertIn('题面：5－2', lines)
        self.assertIn('学生原答：3', lines)
        self.assertNotIn('红叉', rec['note'])  # 批改痕迹不混进题面或原答
        self.assertTrue(any(l.startswith('家长人工选图记录') and '读图草稿' in l for l in lines), rec['note'])
        self.assertNotIn('未经模型', rec['note'])
        self.assertEqual(rec['attachments'], [photo])
        self.assertEqual(rec['wrong_region'], dict(self.region(200, 100), upload_id=photo, feedback_record_id=0, task_id='', current=True))
        self.assertEqual((app.DATA / 'uploads' / photo).read_bytes(), image)
        self.assertEqual(self.entry(ident)['state'], '待订正')
        status, again = self.save(photo, self.region(200, 100), key, text='5－2', answer='3')
        self.assertEqual((status, again['saved'][0]['id'], again['saved'][0]['existing']), (200, ident, True))
        self.assertEqual(len(calls), 1)

    def test_answer_only_misread_keeps_the_printed_question(self):
        image = jpeg(300, 200, orientation=1)  # 带 Exif 但方向不旋转：与显示方向相同，可以读
        photo = self.upload('虚构题图.jpg', image)
        calls, fake = self.reader(receipt('5－2', '8'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(300, 200)))
        self.assertEqual(status, 200, out)
        status, saved = self.save(photo, self.region(300, 200), text=out['question']['text'], answer='3')
        self.assertEqual(status, 200, saved)
        lines = self.wrong(saved['saved'][0]['id'])['note'].split('\n')
        self.assertIn('题面：5－2', lines)
        self.assertIn('学生原答：3', lines)
        self.assertEqual(calls[0]['mime'], 'image/jpeg')

    def test_ambiguous_symbol_is_saved_as_pending_with_its_reason(self):
        photo = self.upload('虚构题图.png', png(200, 100))
        calls, fake = self.reader(receipt('5□2', '3', q_unclear='运算符被笔画盖住，看不清是＋还是－'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(200, 100)))
        self.assertEqual(status, 200, out)
        reason = '题面：' + out['question']['unclear']
        status, saved = self.save(photo, self.region(200, 100), text=out['question']['text'], answer='3', unknown_reason=reason)
        self.assertEqual(status, 200, saved)
        entry = self.entry(saved['saved'][0]['id'])
        self.assertEqual(entry['state'], '待核')
        self.assertIn('运算符被笔画盖住', entry['next'])

    def test_identity_format_and_direction_guards_refuse_before_any_model_call(self):
        ok = self.upload('虚构题图.png', png(200, 100))
        sideways = self.upload('虚构横拍.jpg', jpeg(300, 200, orientation=6))
        flipped = self.upload('虚构倒置.png', png_exif(200, 100, 3))
        webp = self.upload('虚构.webp', b'RIFF\x24\x00\x00\x00WEBPVP8 ' + b'\x00' * 24)
        audio = self.upload('虚构口述.wav', b'RIFF\x24\x00\x00\x00WAVEfmt ' + b'\x10\x00\x00\x00\x01\x00\x01\x00@\x1f\x00\x00\x80>\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00')
        other = self.upload('虚构另一孩.png', png(200, 100))
        app.save_record(dict(child='示例乙', day='2026-12-03', category='学习进展', title='虚构乙作答', attachments=[other]))
        calls, fake = self.reader(receipt('1', '2'))
        good = dict(child='示例甲', attachment=ok, region=self.region(200, 100))
        with fake:
            for body, code in ((dict(good, child='示例丙'), 400),
                               (dict(good, subject_hint='数学'), 400),
                               (dict(good, region=None), 400),
                               (dict(good, region=self.region(200, 100, width=0.95)), 400),
                               (dict(good, attachment=audio), 400),
                               (dict(good, attachment=webp, region=self.region(200, 100)), 409),
                               (dict(good, region=self.region(100, 200)), 409),
                               (dict(good, attachment=sideways, region=self.region(300, 200)), 409),
                               (dict(good, attachment=sideways, region=self.region(200, 300)), 409),
                               (dict(good, attachment=flipped), 409),
                               (dict(good, attachment=other), 409)):
                status, out = self.request('/api/wrong/read', body)
                self.assertEqual(status, code, (body, out))
                self.assertTrue(out.get('error'), out)
        self.assertEqual(calls, [])

    def test_model_failure_is_reported_once_and_writes_nothing(self):
        photo = self.upload('虚构题图.png', png(200, 100))
        before = self.counts()
        calls, fake = self.reader(family_llm.LLMDraftError('模型服务连接失败或超时；原件未改动，请重试或手动记录'))
        with fake:
            status, out = self.request('/api/wrong/read', dict(child='示例甲', attachment=photo, region=self.region(200, 100)))
        self.assertEqual(status, 503, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.counts(), before)

    def test_read_draft_provenance_needs_this_manual_photo(self):
        photo = self.upload('虚构题图.png', png(200, 100))
        for item in (dict(text='5－2', region_read=True), dict(attachment=photo, text='5－2', region_read='yes')):
            status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-04', subject='', manual=True,
                                                               request_key=uuid.uuid4().hex, items=[item]))
            self.assertEqual(status, 400, out)
        status, out = self.request('/api/wrong/save', dict(child='示例甲', day='2026-12-04', subject='', manual=True,
                                                           request_key=uuid.uuid4().hex, items=[dict(attachment=photo, text='5－2')]))
        self.assertEqual(status, 200, out)
        self.assertIn('未经模型', self.wrong(out['saved'][0]['id'])['note'])  # 不读就保存：独立手填原样


if __name__ == '__main__':
    unittest.main()

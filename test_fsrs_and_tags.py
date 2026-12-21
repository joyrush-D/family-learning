"""Regression tests for FSRS dynamic spaced-repetition scheduling & Chinese/English structured tags.

Purely synthetic data in an isolated temporary directory; never reads or mutates household data.
"""
import datetime as dt
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app
import family_diagnosis
import family_fsrs
import family_llm
import family_subject_tags
import family_taxonomy
import family_wrong_review


class FsrsAndTagsUnitTest(unittest.TestCase):
    def test_fsrs_progression_honors_independence_and_lapses(self):
        rec = dict(day='2026-10-01', note='题面：27+8=？ 学生原答：34')
        p0 = family_fsrs.schedule_wrong(rec, [], [], '2026-10-02')
        self.assertIsNotNone(p0)
        self.assertEqual(p0['recommended_days'], 1)
        self.assertTrue(p0['due_now'])
        self.assertEqual(p0['stage_label'], '待首次订正')

        # Correction alone advances modestly (not long-term mastery).
        fu1 = [dict(day='2026-10-02', followup_kind='订正', assistance='', practice_relation='', note='订正完成')]
        p1 = family_fsrs.schedule_wrong(rec, fu1, [], '2026-10-02')
        self.assertGreaterEqual(p1['recommended_days'], 2)
        self.assertLessEqual(p1['recommended_days'], 5)
        self.assertEqual(p1['independent_passes'], 0)

        # Helped retest stays conservative and never counts as independent pass.
        fu_help = fu1 + [dict(day='2026-10-05', followup_kind='复测', assistance='看过讲解或答案', practice_relation='相近的新题或新片段', note='看完讲解做对')]
        p_help = family_fsrs.schedule_wrong(rec, fu_help, [], '2026-10-05')
        self.assertEqual(p_help['independent_passes'], 0)
        self.assertLessEqual(p_help['recommended_days'], 5)

        # Independent new-item verification advances intervals cleanly across spaced repetitions.
        fu2 = fu1 + [dict(day='2026-10-05', followup_kind='复测', assistance='独立尝试', practice_relation='相近的新题或新片段', note='新题做对')]
        p2 = family_fsrs.schedule_wrong(rec, fu2, [], '2026-10-05')
        self.assertEqual(p2['independent_passes'], 1)
        self.assertGreater(p2['recommended_days'], p1['recommended_days'])

        fu3 = fu2 + [dict(day='2026-10-12', followup_kind='复测', assistance='独立尝试', practice_relation='相近的新题或新片段', note='再次独立做对')]
        p3 = family_fsrs.schedule_wrong(rec, fu3, [], '2026-10-12')
        self.assertEqual(p3['independent_passes'], 2)
        self.assertGreater(p3['recommended_days'], p2['recommended_days'])

        # Lapse pulls the interval right back down.
        fu4 = fu3 + [dict(day='2026-10-25', followup_kind='复测', assistance='独立尝试', practice_relation='相近的新题或新片段', note='换题还是错')]
        p4 = family_fsrs.schedule_wrong(rec, fu4, [], '2026-10-25')
        self.assertEqual(p4['independent_passes'], 0)
        self.assertLessEqual(p4['recommended_days'], 2)
        self.assertGreaterEqual(p4['urgency'], 70)

        # No percentages or mastery claims anywhere in serialized plans.
        blob = json.dumps([p0, p1, p_help, p2, p3, p4], ensure_ascii=False)
        self.assertNotIn('%', blob)
        self.assertNotIn('已掌握', blob)

    def test_fsrs_ignores_pending_not_wrong_and_stale_history(self):
        pending = dict(day='2026-10-01', note=family_taxonomy.PENDING_PREFIX + '照片模糊')
        self.assertIsNone(family_fsrs.schedule_wrong(pending, [], [], '2026-10-05'))

        not_wrong = dict(day='2026-10-01', note=family_taxonomy.VERDICT_PREFIX + family_taxonomy.NOT_WRONG + '（老师批错了）')
        self.assertIsNone(family_fsrs.schedule_wrong(not_wrong, [], [], '2026-10-05'))

        rec = dict(day='2026-10-01', note='题面：35+9=？ 学生原答：43')
        stale = [dict(day='2026-10-02', followup_kind='复测', assistance='独立尝试',
                      practice_relation='相近的新题或新片段', note='做对', followup_basis='history')]
        plan = family_fsrs.schedule_wrong(rec, stale, [], '2026-10-04')
        self.assertEqual(plan['stage_label'], '待首次订正')
        self.assertEqual(plan['independent_passes'], 0)

    def test_subject_tags_catalog_and_extraction(self):
        self.assertGreaterEqual(len(family_subject_tags.catalog_for('语文')), 5)
        self.assertGreaterEqual(len(family_subject_tags.catalog_for('英语')), 5)
        self.assertGreaterEqual(len(family_subject_tags.catalog_for('数学')), 5)

        cn = family_subject_tags.extract_tags('语文', '错题：生字听写', '把“辩论”写成“辨论”，形近字混淆')
        self.assertEqual(cn[0]['name'], '字词与同音形近字')

        en = family_subject_tags.extract_tags('英语', '错题：动词过去式', '一般过去时漏加 ed，时态错误')
        self.assertEqual(en[0]['name'], '时态与核心句型')

        # Parent-verified lines take strict priority over keyword clues.
        parent = family_subject_tags.extract_tags(
            '英语', '错题：阅读题', '知识点（家长核对）：一般将来时疑问句\n错误类型（家长核对）：助动词遗漏')
        self.assertEqual([t['name'] for t in parent], ['一般将来时疑问句', '助动词遗漏'])
        self.assertTrue(all(t['source'] == 'parent' for t in parent))


class FsrsAndTagsIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self._prev = (app.ROOT, app.DATA, app.DB)
        app.ROOT, app.DATA, app.DB = root, root / 'private', root / 'private' / 'family.sqlite3'
        app.DATA.mkdir(parents=True)
        (root / '家庭运行规则.md').write_text('| child-1 | 示例甲 | 女 | 10岁 | 四年级 |\n', encoding='utf-8')
        app._clear_projection_cache()
        for k in ('ROOT', 'DATA', 'DB'):
            self.addCleanup((lambda kk: (lambda: setattr(app, kk, dict(zip(('ROOT', 'DATA', 'DB'), self._prev))[kk])))(k))
        self.addCleanup(app._clear_projection_cache)

    def test_day_view_snapshot_parity_read_only_and_priority_focus(self):
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
        d_old = (today - dt.timedelta(days=5)).isoformat()
        d_recent = (today - dt.timedelta(days=1)).isoformat()

        # 1. Older uncorrected Chinese wrong question (should rank #1 in priority_focus)
        w_cn = app.save_record(dict(
            child='示例甲', day=d_old, category='学习进展', subject='语文',
            title='错题：古诗默写', note='题面：默写《静夜思》\n学生原答：错字2处',
            source=family_wrong_review.SOURCE))['record_id']
        # 2. English wrong question corrected yesterday with independent new-item retest today
        w_en = app.save_record(dict(
            child='示例甲', day=d_recent, category='学习进展', subject='英语',
            title='错题：名词复数', note='题面：two box___\n学生原答：boxs（名词单复数漏加 es）',
            source=family_wrong_review.SOURCE))['record_id']
        app.save_record(dict(
            child='示例甲', day=today.isoformat(), category='学习进展', subject='英语',
            title='复测：名词复数', note='换新题 watches 独立做对',
            source='家长网页记录', related_record_id=w_en, followup_kind='复测',
            assistance='独立尝试', practice_relation='相近的新题或新片段'))

        snap = app.snapshot()
        before = hashlib.sha256(Path(app.DB).read_bytes()).hexdigest()
        view = app.day_view('child-1', snap['today'])
        snap2 = app.snapshot()
        self.assertEqual(hashlib.sha256(Path(app.DB).read_bytes()).hexdigest(), before)

        # Snapshot and day_view match byte-for-byte on learning and wrong.
        for key in ('wrong', 'learning'):
            self.assertEqual(
                json.dumps(snap2['today_view']['child-1'][key], sort_keys=True, ensure_ascii=False),
                json.dumps(view[key], sort_keys=True, ensure_ascii=False),
                key,
            )

        learning = view['learning']
        blob = json.dumps(learning, ensure_ascii=False)
        self.assertNotIn('%', blob)
        self.assertNotIn('已掌握', blob)

        # Priority focus surfaces the uncorrected older Chinese item first, not the just-passed English item.
        pf = learning.get('priority_focus') or []
        self.assertTrue(pf)
        self.assertEqual(pf[0]['record_id'], w_cn)
        self.assertIn('古诗文与课文背默', pf[0]['tags'])

        # Subject tag summary aggregates both Chinese & English cleanly.
        tsum = learning.get('tag_summary') or {}
        self.assertEqual(tsum['语文'][0]['name'], '古诗文与课文背默')
        self.assertEqual(tsum['英语'][0]['name'], '词形变化与单复数')

        # Wrong-book items also receive synced FSRS review_plan.
        wrong_by_id = {w['id']: w for g in view['wrong'] for w in g['items']}
        self.assertIn('review_plan', wrong_by_id[w_cn])
        self.assertIn('review_plan', wrong_by_id[w_en])
        self.assertGreater(wrong_by_id[w_en]['review_plan']['recommended_days'], wrong_by_id[w_cn]['review_plan']['recommended_days'])

    def test_diagnosis_passes_reference_tags_for_chinese_and_english(self):
        app.save_record(dict(
            child='示例甲', day='2026-10-10', category='学习进展', subject='英语',
            title='错题：一般过去时', note='题面：He go to school yesterday.',
            source=family_wrong_review.SOURCE))
        captured = []

        def fake_chat(msgs, *args, **kwargs):
            captured.append(json.loads(msgs[1]['content']))
            ev = family_diagnosis.evidence(SimpleNamespace(connect=app.connect, profiles=app.profiles, DATA=app.DATA), 'child-1', '英语')
            return dict(
                knowledge_components=[dict(
                    name='一般过去时动词变形', error_type='时态与核心句型', misconception='动词未改过去式',
                    status='有支持', evidence=[ev[0]['ref']], suggestion='换3个日常动词做过去式造句')],
                summary='先巩固一般过去时常见不规则动词', uncertainties=[])

        with patch.object(family_llm, '_chat_json', side_effect=fake_chat):
            out = family_diagnosis.diagnose(SimpleNamespace(connect=app.connect, profiles=app.profiles, DATA=app.DATA), 'child-1', '英语')
        self.assertTrue(out['ok'])
        self.assertEqual(captured[0]['reference_error_tags'], family_subject_tags.prompt_tags('英语'))


if __name__ == '__main__':
    unittest.main()

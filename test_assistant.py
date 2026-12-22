"""Unit & integration tests for M3 Interactive Assistant, Implicit Temperament, and Subject Micro-Scaffolds (AC15).

Strictly synthetic / fictitious data only.
"""
import datetime as dt
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import family_assistant
import family_motivation


class TestAssistantAndImplicitAdaptation(unittest.TestCase):
    def test_english_multisensory_word_card(self):
        c1 = family_assistant.english_word_card('library')
        self.assertEqual(c1['word'], 'library')
        self.assertEqual(c1['syllables'], 'li · brar · y')
        self.assertEqual(c1['tts_lang'], 'en-US')
        self.assertIn('library', c1['sentence'])

        # Fallback splitter works cleanly for uncurated multi-syllable words
        c2 = family_assistant.english_word_card('notebook')
        self.assertEqual(c2['word'], 'notebook')
        self.assertIn('·', c2['syllables'])

    def test_math_prerequisite_step_back(self):
        card = family_assistant.math_concept_card('数学退位减法听不懂怎么讲')
        self.assertEqual(card['kind'], 'math_concept')
        self.assertIn('退位减', card['concept'])
        self.assertIn('1个十', card['prereq_name'])
        self.assertTrue(card['life_analogy'])
        self.assertTrue(card['micro_step'])

        # Generic unknown concept still returns constructive step-back
        card2 = family_assistant.math_concept_card('角度度量有点糊涂')
        self.assertEqual(card2['kind'], 'math_concept')
        self.assertTrue(card2['life_analogy'])

    def test_parent_utterance_intents_and_read_only(self):
        child = {'id': 'child-1', 'name': '示例甲', 'grade': '四年级'}
        today = '2026-12-22'

        # 1. Wrong question capture
        r_wrong = family_assistant.parent_reply(child, '数学 42-15 算成 37 了，忘退位', today, [])
        self.assertEqual(r_wrong['intent'], 'record_wrong')
        self.assertEqual(r_wrong['confirm_action']['action'], 'save_wrong')
        self.assertEqual(r_wrong['confirm_action']['payload']['subject'], '数学')

        # 2. Positive progress + process praise script
        r_prog = family_assistant.parent_reply(child, '今天自己主动背完了古诗《静夜思》，全对', today, [])
        self.assertEqual(r_prog['intent'], 'record_progress')
        self.assertEqual(r_prog['confirm_action']['action'], 'save_progress')
        self.assertIn('praise_script', r_prog['card'])
        self.assertNotIn('真聪明', r_prog['card']['praise_script'])

        # 3. English word memory card
        r_en = family_assistant.parent_reply(child, '英语单词 library 和 because 总是记不住', today, [])
        self.assertEqual(r_en['intent'], 'english_memory')
        self.assertEqual(len(r_en['card']['words']), 2)
        self.assertEqual(r_en['confirm_action']['action'], 'save_wrong')

        # 4. Math concept step-back
        r_math = family_assistant.parent_reply(child, '有余数除法概念听不懂怎么讲', today, [])
        self.assertEqual(r_math['intent'], 'math_concept')
        self.assertIn('余数', r_math['card']['concept'])

        # 5. Evening load lightening with due reviews (including colloquial starter phrasing)
        for phrase in ('今晚太累了，帮我减点量', '今晚孩子有点累，帮我减点量', '写不完想少做点，推迟到明天'):
            r_light = family_assistant.parent_reply(
                child, phrase, today, [],
                due_reviews=[{'id': 'ev1', 'title': '家庭复习：英语单词'}],
            )
            self.assertEqual(r_light['intent'], 'lighten_load', phrase)
            self.assertEqual(r_light['confirm_action']['action'], 'defer_due_reviews', phrase)
            self.assertEqual(r_light['confirm_action']['payload']['event_ids'], ['ev1'], phrase)

        # Every fallback example must route to a concrete intent (never loop back to clarify)
        clarify = family_assistant.parent_reply(child, '你好', today, [])
        self.assertEqual(clarify['intent'], 'clarify')
        for ex in clarify['card']['examples']:
            res = family_assistant.parent_reply(child, ex, today, [], due_reviews=[{'id': 'ev1', 'title': '复习'}])
            self.assertNotEqual(res['intent'], 'clarify', ex)

    def test_child_helper_is_safe_and_isolated(self):
        r_en = family_assistant.child_helper_reply('beautiful')
        self.assertEqual(r_en['intent'], 'english_word')
        self.assertEqual(r_en['card']['syllables'], 'beau · ti · ful')

        r_math = family_assistant.child_helper_reply('周长和面积老弄混')
        self.assertEqual(r_math['intent'], 'math_concept')
        self.assertIn('栅栏', r_math['card']['life_analogy'])
        blob = json.dumps([r_en, r_math], ensure_ascii=False)
        self.assertNotIn('家长私密', blob)
        self.assertNotIn('已掌握', blob)

    def test_implicit_temperament_inference_without_questionnaire(self):
        import sqlite3
        c = sqlite3.connect(':memory:')
        c.row_factory = sqlite3.Row
        # 3 days of ready mood and 0 tired/stuck -> implicitly relaxes to steady!
        for d in ('2026-12-18', '2026-12-19', '2026-12-21'):
            family_motivation.record_child_event(c, 'c1', d, {'kind': 'mood', 'mood': 'ready', 'request_key': 'r-' + d})
        st = family_motivation.read_state(c, 'c1', '2026-12-22')
        eff, hint = family_motivation.resolve_implicit_adaptation(st['profile'], st['recent'])
        self.assertEqual(eff['sensitivity_care'], 'steady')
        self.assertIn('稳步', hint)

        # Frequent pause/tired -> silently enforces gentle_start!
        for i, d in enumerate(('2026-12-20', '2026-12-21')):
            family_motivation.record_child_event(c, 'c2', d, {'kind': 'mood', 'mood': 'tired', 'request_key': f't-{i}'})
            family_motivation.record_child_event(c, 'c2', d, {'kind': 'pause', 'text': '歇一会', 'request_key': f'p-{i}'})
        st2 = family_motivation.read_state(c, 'c2', '2026-12-22')
        eff2, hint2 = family_motivation.resolve_implicit_adaptation(st2['profile'], st2['recent'])
        self.assertEqual(eff2['sensitivity_care'], 'gentle_start')
        self.assertIn('每次只看 1 件事', hint2)

    def test_app_assistant_ask_confirm_and_child_helper_roundtrip(self):
        import app
        import family_calendar
        import family_child

        with tempfile.TemporaryDirectory(prefix='family-asst-test-') as tmp:
            root = Path(tmp).resolve()
            old_root, old_data, old_db = app.ROOT, app.DATA, app.DB
            try:
                app.ROOT = root
                app.DATA = root / 'private'
                app.DB = app.DATA / 'family.sqlite3'
                app.DATA.mkdir(parents=True)
                (root / '家庭运行规则.md').write_text('| child-1 | 示例甲 | 女 | 10岁 | 四年级 |\n', encoding='utf-8')
                app._clear_projection_cache()
                app.connect().close()

                # 1. Ask is strictly read-only (0-DDL)
                before_sha = hashlib.sha256(app.DB.read_bytes()).hexdigest()
                ask_res = app.assistant_ask({'child_id': 'child-1', 'text': '英语单词 library 记不住'})
                self.assertEqual(hashlib.sha256(app.DB.read_bytes()).hexdigest(), before_sha)
                self.assertEqual(ask_res['intent'], 'english_memory')

                # 2. Confirm saves record idempotently
                conf = app.assistant_confirm({
                    'action': ask_res['confirm_action']['action'],
                    'payload': ask_res['confirm_action']['payload'],
                    'request_key': 'asst-req-00000001',
                })
                self.assertTrue(conf['ok'])
                self.assertIsNotNone(conf['record_id'])

                # 3. Ask + confirm progress record
                ask_p = app.assistant_ask({'child_id': 'child-1', 'text': '今天独立背完了古诗《望庐山瀑布》'})
                conf_p = app.assistant_confirm({
                    'action': ask_p['confirm_action']['action'],
                    'payload': ask_p['confirm_action']['payload'],
                    'request_key': 'asst-req-00000002',
                })
                self.assertTrue(conf_p['ok'])

                # 4. Ask + confirm defer due review
                today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
                cal = family_calendar.Store(app.connect, app.profiles, app.DATA)
                with app.connect() as conn:
                    rec = dict(conn.execute('SELECT * FROM records WHERE id=?', (conf['record_id'],)).fetchone())
                basis = app.record_basis_hash(rec, 'child-1')
                cal.save(dict(
                    id='c' * 32, version=0, child_ids=['child-1'],
                    title='家庭复习：英语单词 library', category='study', day=today,
                    start_time='19:00', end_time='19:10', location='', note='FSRS',
                    status='confirmed', repeat='none', until='',
                    review=dict(child_id='child-1', record_id=conf['record_id'], topic_id='', task_id='', basis=basis),
                ), review_check=app.calendar_review_check)

                ask_l = app.assistant_ask({'child_id': 'child-1', 'text': '今晚太累了帮我减量'})
                self.assertEqual(ask_l['confirm_action']['action'], 'defer_due_reviews')
                conf_l = app.assistant_confirm({
                    'action': 'defer_due_reviews',
                    'payload': ask_l['confirm_action']['payload'],
                    'request_key': 'asst-req-00000003',
                })
                self.assertTrue(conf_l['ok'])
                self.assertEqual(conf_l['deferred'], 1)

                # 5. Child helper endpoint via family_child._child_helper
                ns = SimpleNamespace(**vars(app))
                secret = 'B' * 43
                with family_child._db(ns) as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    conn.execute(
                        'INSERT INTO child_sessions VALUES (?,?,?)',
                        (family_child._digest(secret), 'child-1', int(dt.datetime.now().timestamp()) + 3600),
                    )
                ch = family_child._child_helper(ns, secret, {'text': '分数加减听不懂'})
                self.assertTrue(ch['ok'])
                self.assertEqual(ch['intent'], 'math_concept')
            finally:
                app.ROOT, app.DATA, app.DB = old_root, old_data, old_db
                app._clear_projection_cache()


if __name__ == '__main__':
    unittest.main()

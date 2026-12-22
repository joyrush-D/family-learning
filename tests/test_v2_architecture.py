"""Comprehensive v2 Architecture & M4 End-to-End Test Suite.

Strictly synthetic / fictitious data only (示例甲 / 示例乙).
Covers:
1. 48-table SQLite backward compatibility + exact parent_sessions auth + strict 0-DDL read-only SHA-256 check
2. M4 Dual-Input Closed Loop: Photo upload + Voice/Text -> Wrong + 2-3 Progressive Practice -> 1-Click Assign -> Child Hint/Submit -> Victory Wall + FSRS
3. Strict Child Privacy Isolation (0 leakage of parent_reference, 家长私密备注, 示例乙, %, 已掌握)
4. English multisensory word card + Math prereq step-back + Process praise + Evening lighten-load defer
5. WeChat / QQ NapCat collector plan + ingest idempotency + automatic QQ staleness alert + worker extraction
6. Verified Backup & Restore roundtrip
"""
import datetime as dt
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from family_learning.core import auth, backup, config, db, storage
from family_learning.domains.assistant import math_verifier, practice_gen, router as assistant
from family_learning.domains.growth import camp, motivation
from family_learning.domains.inbox import agenda, store as inbox_store, worker
from family_learning.domains.learning import calendar as cal_mod, records as rec_mod


# Minimal valid 1x1 PNG bytes for synthetic photo upload test
TINY_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0'
    b'\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
)


class TestV2CleanArchitecture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='family-v2-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.data = self.root / 'private'
        self.data.mkdir(parents=True)
        (self.root / '家庭运行规则.md').write_text(
            '| child-1 | 示例甲 | 女 | 9岁 | 三年级 |\n'
            '| child-2 | 示例乙 | 男 | 11岁 | 五年级 |\n',
            encoding='utf-8',
        )
        (self.root / '跟踪台账.md').write_text(
            '| T01 | 示例甲 | 数学：练习册第18页 | 2026-12-21 | 待跟进 | 虚构群通知 | 完成第1-6题 |\n',
            encoding='utf-8',
        )
        (self.root / '学习与成长.md').write_text('# 学习与成长\n', encoding='utf-8')
        (self.root / '消息来源.md').write_text('# 消息来源\n', encoding='utf-8')
        self.cfg = config.RuntimeConfig(root=self.root, data=self.data)
        with db.tx(self.cfg.db_path, immediate=True) as conn:
            db.ensure_schema(conn)

    def test_01_read_only_zero_ddl_and_parent_session_compat(self):
        # Verify parent_sessions compatibility with auth.make_config
        acfg = auth.make_config('https://example.invalid/family/', 'parent', 'a-very-strong-test-passphrase-123')
        config.atomic_write_json(self.data / 'access.json', acfg)
        loaded = auth.read_config(self.data)
        self.assertEqual(loaded['username'], 'parent')

        secret = 'A' * 43
        with db.tx(self.cfg.db_path, immediate=True) as conn:
            conn.execute(
                'INSERT INTO parent_sessions VALUES (?,?,?)',
                (auth._digest(secret), int(dt.datetime.now().timestamp()) + 3600, auth._fingerprint(loaded)),
            )

        # Capture exact DB SHA-256 before read-only endpoints
        before = hashlib.sha256(self.cfg.db_path.read_bytes()).hexdigest()
        snap = agenda.parent_day_snapshot(self.cfg, 'child-1')
        self.assertTrue(snap['ok'])
        self.assertEqual(len(snap['children']), 2)
        self.assertEqual(snap['child']['name'], '示例甲')

        ask_res = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '数学 42-15 算成 37 了，忘退位'})
        self.assertEqual(ask_res['intent'], 'wrong_and_practice')
        self.assertGreaterEqual(len(ask_res['card']['practice_items']), 2)

        ch_snap = camp.child_snapshot(self.cfg, {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'})
        self.assertTrue(ch_snap['ok'])

        after = hashlib.sha256(self.cfg.db_path.read_bytes()).hexdigest()
        self.assertEqual(before, after, 'Read-only operations must NEVER mutate DB bytes')

    def test_02_m4_photo_voice_practice_assign_to_child_closed_loop(self):
        # 1. Parent uploads a test-paper photo
        up = storage.save_upload(self.cfg, TINY_PNG, 'math-test-p3.png', request_key='up-m4-0001')
        self.assertEqual(up['mime'], 'image/png')
        self.assertEqual(storage.save_upload(self.cfg, TINY_PNG, 'math-test-p3.png', request_key='up-m4-0001')['id'], up['id'])

        # 2. Parent describes mistake alongside photo
        ask_res = assistant.ask(self.cfg, {
            'child_id': 'child-1',
            'text': '第3题 42-15 算成 37 了，十位忘退位',
            'attachments': [up['id']],
        })
        self.assertEqual(ask_res['intent'], 'wrong_and_practice')
        self.assertEqual(ask_res['confirm_action']['action'], 'save_and_assign_practice')
        items = ask_res['card']['practice_items']
        self.assertGreaterEqual(len(items), 2)
        self.assertTrue(all(it.get('parent_reference') for it in items))

        # 3. Parent clicks 1-click "Save Wrong + Assign Practice to Child"
        conf = assistant.confirm(self.cfg, {
            'action': 'save_and_assign_practice',
            'payload': ask_res['confirm_action']['payload'],
            'request_key': 'm4-confirm-0001',
        })
        self.assertTrue(conf['ok'])
        self.assertTrue(conf['record_id'])
        self.assertTrue(conf['practice_set_id'])

        # Seed a sibling record & private parent note to test strict child isolation
        rec_mod.save_record(self.cfg, {'id': 'child-2', 'name': '示例乙'}, {
            'title': '示例乙的秘密英语', 'note': '仅属于示例乙', 'subject': '英语',
        })
        rec_mod.save_record(self.cfg, {'id': 'child-1', 'name': '示例甲'}, {
            'title': '错题：测隐私 参考答案：99', 'note': '家长私密备注：写前有点急', 'subject': '数学',
            'source': rec_mod.WRONG_SOURCE,
        })

        # 4. Child redeems invite & inspects Growth Camp
        inv = camp.create_invite(self.cfg, 'child-1')
        sess = camp.redeem_invite(self.cfg, inv['invite'])
        child = camp.resolve_session(self.cfg, sess['secret'])
        self.assertEqual(child['id'], 'child-1')

        ch_snap = camp.child_snapshot(self.cfg, child)
        blob = json.dumps(ch_snap, ensure_ascii=False)
        # Strict privacy & pedagogy assertions
        for forbidden in ('parent_reference', '家长私密备注', '参考答案', '示例乙', '已掌握', '%'):
            self.assertNotIn(forbidden, blob, f'Child payload leaked forbidden token: {forbidden}')

        self.assertEqual(len(ch_snap['practices']), 1)
        pset = ch_snap['practices'][0]
        self.assertEqual(pset['done_count'], 0)
        self.assertEqual(pset['total_count'], len(items))

        # 5. Child asks for a Socratic micro-hint, then completes all questions
        first_q = pset['items'][0]['id']
        after_hint = camp.practice_request_hint(self.cfg, child, pset['id'], first_q)
        self.assertEqual(len(after_hint['practices'][0]['items'][0]['revealed_hints']), 1)

        final_snap = None
        for it in pset['items']:
            final_snap = camp.practice_submit_answer(self.cfg, child, pset['id'], it['id'], '我先拆开1捆十再算')
        self.assertTrue(final_snap['just_completed_set'])
        self.assertEqual(final_snap['practices'][0]['status'], 'completed')

        # Completing the practice set automatically lights up Victory Wall!
        self.assertTrue(len(final_snap['motivation']['victories']) >= 1)

    def test_03_english_math_progress_and_lighten_load_defer(self):
        # English word card + practice
        en = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '英语单词 library 记不住'})
        self.assertEqual(en['intent'], 'english_memory')
        self.assertEqual(en['card']['words'][0]['syllables'], 'li · brar · y')
        self.assertGreaterEqual(len(en['card']['practice_items']), 2)

        # Math concept card
        ma = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '数学退位减法听不懂怎么讲'})
        self.assertEqual(ma['intent'], 'math_concept')
        self.assertIn('1个十', ma['card']['prereq_name'])

        # Positive progress + process praise (no 真聪明)
        pr = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '今天自己主动背完了古诗'})
        self.assertEqual(pr['intent'], 'record_progress')
        self.assertNotIn('真聪明', pr['card']['praise_script'])

        # Evening lighten-load with 1 due family review
        saved = rec_mod.save_record(self.cfg, {'id': 'child-1', 'name': '示例甲'}, {
            'title': '错题：古诗默写', 'note': '错一字', 'subject': '语文', 'source': rec_mod.WRONG_SOURCE,
        })
        cal = cal_mod.Store(lambda: db.open_rw(self.cfg.db_path), lambda: [{'id': 'child-1', 'name': '示例甲'}], self.data)
        cal.save(dict(
            id='a' * 32, version=0, child_ids=['child-1'],
            title='家庭复习：古诗默写', category='study', day=self.cfg.today(),
            start_time='19:00', end_time='19:10', location='', note='FSRS',
            status='confirmed', repeat='none', until='',
            review=dict(child_id='child-1', record_id=saved['record_id'], topic_id='', task_id='', basis='0' * 64),
        ), review_check=lambda c, r: None)

        li = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '今晚孩子有点累，帮我减点量'})
        self.assertEqual(li['intent'], 'lighten_load')
        self.assertEqual(li['confirm_action']['action'], 'defer_due_reviews')
        conf_l = assistant.confirm(self.cfg, {'action': 'defer_due_reviews', 'payload': li['confirm_action']['payload']})
        self.assertEqual(conf_l['deferred'], 1)

        # After defer, 0 due reviews remain today
        li2 = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '今晚孩子有点累，帮我减点量'})
        self.assertEqual(li2['card']['due_review_count'], 0)
        self.assertIsNone(li2['confirm_action'])

        # Every clarify fallback example routes cleanly
        cl = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '你好'})
        self.assertEqual(cl['intent'], 'clarify')
        for ex in cl['card']['examples']:
            r = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': ex})
            self.assertNotEqual(r['intent'], 'clarify', ex)

    def test_04_wechat_qq_ingest_staleness_alert_and_worker(self):
        # Configure 1 WeChat group + 1 QQ group in private/agent.json
        config.atomic_write_json(self.data / 'agent.json', {
            'enabled': True,
            'sources': [
                {'id': '10001@chatroom', 'platform': 'wechat', 'child_id': 'child-1', 'name': '三年级一班微信群', 'enabled': True, 'cursor': '0'},
                {'id': 'qq:500001', 'platform': 'qq', 'child_id': 'child-1', 'name': '数学通知QQ群', 'enabled': True, 'cursor': ''},
            ],
        })

        plan = inbox_store.collector_plan(self.cfg)
        self.assertTrue(plan['enabled'])
        self.assertEqual(len(plan['sources']), 2)
        qq_plan = inbox_store.collector_plan(self.cfg, fragment=True)
        self.assertEqual([s['id'] for s in qq_plan['sources']], ['qq:500001'])

        # Ingest 1 real-style WeChat teacher message
        now = self.cfg.now_iso()
        ing = inbox_store.ingest(self.cfg, {
            'source_id': '10001@chatroom',
            'expected_cursor': '0',
            'cursor': '101',
            'checked_at': now,
            'last_message_time': now,
            'messages': [{
                'id': '101', 'time': now, 'kind': 'text', 'sender': '王老师',
                'text': '今日数学作业：请完成练习册第22页第1-5题，明天带回检查。', 'unread': True,
            }],
            'error': '',
        })
        self.assertEqual(ing['inserted'], 1)
        self.assertEqual(ing['cursor'], '101')

        # Simulate QQ endpoint disconnected error -> surfaces automatic staleness alert!
        ing_qq = inbox_store.ingest(self.cfg, {
            'source_id': 'qq:500001',
            'expected_cursor': '',
            'cursor': '',
            'checked_at': now,
            'last_message_time': '',
            'messages': [],
            'error': 'qq_endpoint_disconnected',
        })
        self.assertEqual(ing_qq['inserted'], 0)

        # Worker extracts notice cleanly
        wres = worker.run_once(self.cfg)
        self.assertEqual(wres['state'], 'ok')
        self.assertEqual(wres['processed'], 1)
        self.assertEqual(wres['created'], 1)

        snap = agenda.parent_day_snapshot(self.cfg, 'child-1')
        self.assertEqual(len(snap['notices']), 1)
        self.assertEqual(len(snap['recent_messages']), 1)
        self.assertGreaterEqual(len(snap['digest']['highlights']), 1)
        self.assertEqual(snap['digest']['today_message_count'], 1)
        self.assertTrue(any('QQ' in a for a in snap['sources_health']['alerts']))

        # Assistant inbox_summary intent summarizes WeChat & QQ notices cleanly (0-DDL)
        sum_res = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '汇总今天微信和QQ群通知'})
        self.assertEqual(sum_res['intent'], 'inbox_summary')
        self.assertGreaterEqual(len(sum_res['card']['highlights']), 1)

        # Parent accepts notice -> turns into open task
        nid = snap['notices'][0]['id']
        inbox_store.act_on_notice(self.cfg, nid, 'accept')
        snap2 = agenda.parent_day_snapshot(self.cfg, 'child-1')
        self.assertEqual(len(snap2['notices']), 0)
        self.assertTrue(any('练习册第22页' in t['title'] for t in snap2['tasks']['open']))

    def test_05_backup_create_and_isolated_restore(self):
        bdir = self.data / 'backups'
        bdir.mkdir(exist_ok=True)
        archive = bdir / 'test-v2.zip'
        backup.create(self.root, archive)
        self.assertTrue(archive.is_file())
        restore_dir = self.root / 'restored'
        backup.restore(archive, restore_dir)
        self.assertTrue((restore_dir / 'private' / 'family.sqlite3').is_file())

    def test_06_oss_upgrades_math_verifier_unseen_dedup_socratic_coach_and_reflection(self):
        # 1. Deterministic math verifier catches LLM arithmetic slips & verifies fractions
        self.assertEqual(math_verifier.verify_equation_claim('参考结果：52 - 17 = 35；1/4 + 2/4 = 3/4'), [])
        slips = math_verifier.verify_equation_claim('参考结果：52 - 17 = 45')
        self.assertEqual(len(slips), 1)
        self.assertIn('35', slips[0])

        # 2. Optional local cn-math-taxonomy prerequisite pack lookup (read-only)
        kdir = self.root / 'knowledge'
        kdir.mkdir()
        (kdir / 'topics.json').write_text(json.dumps([
            {'id': 't_base', 'name': '20以内进退位口算'},
            {'id': 't_sub', 'name': '两位数退位减法'},
        ], ensure_ascii=False), encoding='utf-8')
        (kdir / 'dependencies.json').write_text(json.dumps([
            {'source': 't_base', 'target': 't_sub'},
        ], ensure_ascii=False), encoding='utf-8')
        tax = math_verifier.lookup_local_taxonomy_prereqs(self.root, '孩子两位数退位减法老卡住')
        self.assertEqual(tax['prereqs'], ['20以内进退位口算'])

        # 3. DeepTutor-style unseen variant deduplication rotates fresh numbers
        child = {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'}
        g1 = practice_gen.generate_practice(self.cfg, child, '数学', '42-15 忘退位')
        seen = [it['prompt'] for it in g1['items']]
        g2 = practice_gen.generate_practice(self.cfg, child, '数学', '42-15 忘退位', seen_prompts=seen)
        self.assertNotEqual(g1['items'][1]['prompt'], g2['items'][1]['prompt'])
        self.assertTrue(all(it.get('verified') for it in g2['items']))

        # 4. Socratic coach + Mahara child reflection saved to Victory Wall without leaking parent_reference
        pset = camp.assign_practice_set(
            self.cfg, child, record_id=None, subject='数学',
            title='错题：两位数退位减法', day=self.cfg.today(), items=g1['items'],
        )
        coach = camp.practice_socratic_coach(self.cfg, child, pset['practice_set_id'], g1['items'][0]['id'], '我觉得要把十位拆开')
        self.assertTrue(coach['ok'])
        self.assertTrue(coach['nudge'])
        self.assertTrue(coach['question'])
        self.assertNotIn('parent_reference', json.dumps(coach, ensure_ascii=False))
        self.assertNotIn('参考结果', json.dumps(coach, ensure_ascii=False))

        for idx, it in enumerate(g1['items']):
            refl = '拆开1捆十就好算多了' if idx == len(g1['items']) - 1 else ''
            snap = camp.practice_submit_answer(self.cfg, child, pset['practice_set_id'], it['id'], '35', reflection=refl)
        self.assertTrue(snap['just_completed_set'])
        wall_blob = json.dumps(snap['motivation']['victories'], ensure_ascii=False)
        self.assertIn('拆开1捆十就好算多了', wall_blob)


if __name__ == '__main__':
    unittest.main()

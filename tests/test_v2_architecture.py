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
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from family_learning import server as srv_mod
from family_learning.core import auth, backup, config, db, storage, tls
from family_learning.domains.assistant import math_verifier, practice_gen, router as assistant, scaffolds
from family_learning.domains.growth import camp, motivation
from family_learning.domains.inbox import agenda, store as inbox_store, worker
from family_learning.domains.learning import calendar as cal_mod, fsrs, records as rec_mod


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

        # 2. M7 Step 1: Photo upload MUST verbatim-transcribe first BEFORE judging or generating practice
        tr_res = assistant.ask(self.cfg, {
            'child_id': 'child-1',
            'text': '第3题 42-15 算成 37 了，十位忘退位',
            'attachments': [up['id']],
        })
        self.assertEqual(tr_res['intent'], 'photo_transcribe_preview')
        self.assertEqual(tr_res['card']['kind'], 'photo_transcribe')
        self.assertIsNone(tr_res['confirm_action'])
        self.assertNotIn('practice_items', tr_res['card'])

        # 2b. Parent confirms/edits verbatim handwriting -> now judges & generates 15-min coached practice
        ask_res = assistant.ask(self.cfg, {
            'child_id': 'child-1',
            'text': '第3题 42-15 算成 37 了，十位忘退位',
            'attachments': [up['id']],
            'confirmed_transcript': [{
                'item_no': '第3题',
                'subject': '数学',
                'question_text': '42 - 15 = ?',
                'child_written': '37（十位忘退位）',
            }],
        })
        self.assertEqual(ask_res['intent'], 'wrong_and_practice')
        self.assertEqual(ask_res['confirm_action']['action'], 'save_and_assign_practice')
        items = ask_res['card']['practice_items']
        self.assertGreaterEqual(len(items), 2)
        self.assertTrue(all(it.get('parent_reference') and it.get('coach_question') for it in items))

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
        self.cfg.child_public_url = 'https://family.example.invalid/family/child/'
        inv_pub = camp.create_invite(self.cfg, 'child-1')
        self.assertEqual(inv_pub['share_url'], f'https://family.example.invalid/family/child/#invite={inv_pub["invite"]}')
        self.cfg.child_public_url = ''
        inv = camp.create_invite(self.cfg, 'child-1')
        # Share URL must never leak proxy/TUN 198.18.x.x addresses
        self.assertNotIn('198.18.', inv.get('share_url', ''))
        sess = camp.redeem_invite(self.cfg, inv['invite'])
        child = camp.resolve_session(self.cfg, sess['secret'])
        self.assertEqual(child['id'], 'child-1')

        ch_snap = camp.child_snapshot(self.cfg, child)
        blob = json.dumps(ch_snap, ensure_ascii=False)
        # Strict privacy & pedagogy assertions (including M7 coach_question & stage_title never leaking to child!)
        for forbidden in ('parent_reference', 'coach_question', 'stage_title', '家长私密备注', '参考答案', '示例乙', '已掌握', '%'):
            self.assertNotIn(forbidden, blob, f'Child payload leaked forbidden token: {forbidden}')

        self.assertEqual(len(ch_snap['practices']), 1)
        pset = ch_snap['practices'][0]
        self.assertEqual(pset['done_count'], 0)
        self.assertEqual(pset['total_count'], len(items))

        # 5. Child asks for a Socratic micro-hint, tests wrong answer rejection, then submits true answers
        first_q = pset['items'][0]['id']
        after_hint = camp.practice_request_hint(self.cfg, child, pset['id'], first_q)
        self.assertEqual(len(after_hint['practices'][0]['items'][0]['revealed_hints']), 1)

        # Wrong numeric guess on objective warmup MUST NOT mark done or poison FSRS!
        wrong_try = camp.practice_submit_answer(self.cfg, child, pset['id'], first_q, '999')
        self.assertIs(wrong_try['verified_correct'], False)
        self.assertFalse(wrong_try['practices'][0]['items'][0]['done'])

        # Submit true answers matching the generated 52-17 set (warmup=12, variant=35, transfer=open)
        expected_answers = ['12', '35', '25本，因为拆了1个十给个位所以十位少1']
        final_snap = None
        for idx, it in enumerate(pset['items']):
            ans = expected_answers[idx] if idx < len(expected_answers) else '我算明白了'
            final_snap = camp.practice_submit_answer(self.cfg, child, pset['id'], it['id'], ans)
        # Because item 3 is open-ended Feynman explanation, set enters 'submitted' awaiting parent 1-click check
        self.assertEqual(final_snap['practices'][0]['status'], 'submitted')
        self.assertTrue(final_snap['submitted_for_parent'])

        # Parent 1-click review closes the loop -> status='completed' & lights up Victory Wall
        rev = camp.parent_review_practice(self.cfg, child, pset['id'], 'independent_pass', note='讲得很清楚', oral_explained=True)
        self.assertEqual(rev['status'], 'completed')
        after_rev = camp.child_snapshot(self.cfg, child)
        self.assertEqual(after_rev['practices'][0]['status'], 'completed')
        self.assertTrue(len(after_rev['motivation']['victories']) >= 1)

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
        daily_res = backup.daily(self.root)
        self.assertEqual(daily_res['status'], 'created')
        self.assertTrue(Path(daily_res['path']).is_file())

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

        # Submit true answers (g1 is 52-17: warmup=12, variant=35, transfer=open)
        true_ans = ['12', '35', '25本，十位借了1个十给个位']
        for idx, it in enumerate(g1['items']):
            refl = '拆开1捆十就好算多了' if idx == len(g1['items']) - 1 else ''
            snap = camp.practice_submit_answer(self.cfg, child, pset['practice_set_id'], it['id'], true_ans[idx], reflection=refl)
        self.assertTrue(snap['submitted_for_parent'] or snap['just_completed_set'])
        wall_blob = json.dumps(snap['motivation']['victories'], ensure_ascii=False)
        self.assertIn('拆开1捆十就好算多了', wall_blob)

    def test_07_m5_fsrs5_contract_projection_and_non_core_subject(self):
        child = {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'}
        yesterday = (dt.date.fromisoformat(self.cfg.today()) - dt.timedelta(days=2)).isoformat()
        r1 = rec_mod.save_record(self.cfg, child, {
            'day': yesterday, 'subject': '科学', 'title': '错题：电路串联并联',
            'note': '开关位置混淆', 'source': rec_mod.WRONG_SOURCE,
        })
        # Same-day HARD correction should schedule +1 day overnight consolidation (not +3 days!)
        plan_same_day_hard = fsrs.schedule_wrong(
            {'day': self.cfg.today(), 'note': ''},
            followups=[{'day': self.cfg.today(), 'followup_kind': '订正', 'note': '[核定:提示懂]'}],
            today=self.cfg.today(),
        )
        self.assertEqual(plan_same_day_hard['recommended_days'], 1)

        # Positive sentence mentioning '上次答错' must NOT trigger AGAIN false positive
        ev = fsrs._event_from_followup({'day': self.cfg.today(), 'followup_kind': '独立复测', 'assistance': '独立尝试', 'practice_relation': '相近的新题或新片段', 'note': '上次答错的这次全对了'})
        self.assertEqual(ev[1], fsrs.GOOD)

        # Unverified '待家长核对' must NOT advance FSRS
        self.assertIsNone(fsrs._event_from_followup({'day': self.cfg.today(), 'followup_kind': '待家长核对', 'note': '已提交'}))

        snap = agenda.parent_day_snapshot(self.cfg, 'child-1')
        L = snap['learning']
        self.assertEqual(L['wrong'][0]['subject'], '科学')  # non-core subject preserved (not blank!)
        self.assertTrue(L['wrong'][0]['review_plan']['due_now'])
        self.assertGreater(L['wrong'][0]['review_plan']['urgency'], 50)
        self.assertEqual(L['counts']['due_priority'], 1)
        self.assertEqual(len(snap['due_fsrs']), 1)
        self.assertEqual(snap['due_fsrs'][0]['record_id'], r1['record_id'])

    def test_08_m5_math_verifier_boundaries_and_chinese_helper(self):
        # Zero false positives on valid remainder, decimal, negative, and multi-step equations
        valid_text = '11 ÷ 3 = 3 …… 2；23 ÷ 4 = 5 余 3；2.5 + 1 = 3.5；-3 + 5 = 2；10 - 3 + 2 = 9；(12 + 8) × 3 = 60'
        self.assertEqual(math_verifier.verify_equation_claim(valid_text), [])

        # Catch real slips on decimals, parentheses, and invalid remainders
        self.assertEqual(len(math_verifier.verify_equation_claim('3.5 + 1.2 = 9.9')), 1)
        self.assertEqual(len(math_verifier.verify_equation_claim('(12 + 8) × 3 = 50')), 1)
        self.assertEqual(len(math_verifier.verify_equation_claim('23 ÷ 4 = 5 …… 5')), 1)

        # Deterministic child answer checking (equivalent fractions/decimals & remainders)
        self.assertTrue(math_verifier.check_child_answer('0.5', '1/2', 'math')['correct'])
        self.assertTrue(math_verifier.check_child_answer('52 - 17 = 35', '35', 'math')['correct'])
        self.assertFalse(math_verifier.check_child_answer('45', '35', 'math')['correct'])
        self.assertTrue(math_verifier.check_child_answer('3盘余2颗', '3余2', 'remainder')['correct'])
        self.assertTrue(math_verifier.check_child_answer('Library', 'library', 'english_spell')['correct'])
        self.assertFalse(math_verifier.check_child_answer('libary', 'library', 'english_spell')['correct'])

        # Silent-e syllable fix
        self.assertEqual(scaffolds.split_syllables('before'), 'be · fore')

        # Child Chinese helper routes to Chinese scaffold (NEVER小学数学积木!)
        cn = assistant.child_helper_reply('形近字戴和带怎么分', grade='五年级')
        self.assertEqual(cn['intent'], 'chinese_scaffold')
        self.assertNotIn('积木', json.dumps(cn, ensure_ascii=False))

    def test_09_m5_tx_atomicity_heic_worker_zero_drop_and_child_safety(self):
        # 1. ensure_schema inside tx(immediate=True) MUST preserve open transaction (NO implicit COMMIT!)
        with db.tx(self.cfg.db_path, immediate=True) as conn:
            db.ensure_schema(conn)
            self.assertTrue(conn.in_transaction)
            conn.execute('INSERT INTO task_updates(id, status, note, updated) VALUES (?,?,?,?)', ('t-rollback', '已完成', '', '2026-12-23'))
            conn.rollback()
        with db.tx(self.cfg.db_path, immediate=True) as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM task_updates WHERE id='t-rollback'").fetchone())

        # 2. Concurrent SQLite writes succeed without database is locked
        errs = []
        child = {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'}

        def _writer(i):
            try:
                rec_mod.save_record(self.cfg, child, {'title': f'并发进展 {i}', 'note': 'ok', 'subject': '数学', 'request_key': f'conc-{i}'})
            except Exception as e:
                errs.append(e)

        threads = [threading.Thread(target=_writer, args=(i,)) for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errs, [])

        # 3. iPhone HEIC magic bytes are NOT misclassified as audio/mp4
        heic_head = b'\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic'
        self.assertEqual(storage.sniff_mime(heic_head, 'IMG_001.HEIC'), 'image/heic')
        m4a_head = b'\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00M4A mp42'
        self.assertEqual(storage.sniff_mime(m4a_head, 'voice.m4a'), 'audio/mp4')

        # 4. Worker handles 30 messages without silently dropping #26-#30 + filters sticker/chatter noise
        config.atomic_write_json(self.data / 'agent.json', {
            'enabled': True,
            'sources': [{'id': 'wx1@chatroom', 'platform': 'wechat', 'child_id': 'child-1', 'name': '三班', 'enabled': True, 'cursor': '0'}],
        })
        now = self.cfg.now_iso()
        msgs = []
        for i in range(1, 31):
            if i == 2:
                msgs.append({'id': str(i), 'time': now, 'kind': 'sticker', 'sender': '家长A', 'text': '[sticker：内容未读取，仅保留消息说明]', 'unread': True})
            elif i == 3:
                msgs.append({'id': str(i), 'time': now, 'kind': 'text', 'sender': '家长B', 'text': '#接龙 已打卡 收到谢谢老师', 'unread': True})
            else:
                msgs.append({'id': str(i), 'time': now, 'kind': 'text', 'sender': '李老师', 'text': f'第{i}条数学作业通知：请完成第{i}页练习并明天带回。', 'unread': True})
        inbox_store.ingest(self.cfg, {
            'source_id': 'wx1@chatroom', 'expected_cursor': '0', 'cursor': '30',
            'checked_at': now, 'last_message_time': now, 'messages': msgs, 'error': '',
        })
        w1 = worker.run_once(self.cfg)
        self.assertEqual(w1['processed'], 20)
        w2 = worker.run_once(self.cfg)
        self.assertEqual(w2['processed'], 10)  # remaining #21-#30 processed cleanly, 0 lost!

        # Digest filters out sticker placeholder and chatter
        snap = agenda.parent_day_snapshot(self.cfg, 'child-1')
        hl_blob = json.dumps(snap['digest']['highlights'], ensure_ascii=False)
        self.assertNotIn('[sticker', hl_blob)
        self.assertNotIn('#接龙', hl_blob)

        # 5. Child text sanitizer strips multi-line answers, percentages, and parental venting
        cleaned = motivation.sanitize_child_text('数学又粗心扣分 85% 错题\n参考答案：\n1. 35\n2. 48')
        self.assertNotIn('35', cleaned)
        self.assertNotIn('48', cleaned)
        self.assertNotIn('粗心', cleaned)
        self.assertNotIn('85', cleaned)
        self.assertNotIn('%', cleaned)
        self.assertNotIn('％', cleaned)

        # 6. Coach distress de-escalation + turn limit + revoke access
        pset = camp.assign_practice_set(
            self.cfg, child, record_id=None, subject='数学', title='错题：退位', day=self.cfg.today(),
            items=[{'id': 'q1', 'role': 'warmup', 'role_label': '热身', 'prompt': '算 12-5', 'hints': ['先拆10'], 'parent_reference': '7', 'answer_type': 'math', 'expected_answer': '7'}],
        )
        distress = camp.practice_socratic_coach(self.cfg, child, pset['practice_set_id'], 'q1', '我好笨不想学了')
        self.assertTrue(distress.get('deescalated'))
        self.assertNotIn('我好笨', distress['nudge'])
        for _ in range(4):
            camp.practice_socratic_coach(self.cfg, child, pset['practice_set_id'], 'q1', '先算10-5')
        with self.assertRaises(camp.CampError) as cm:
            camp.practice_socratic_coach(self.cfg, child, pset['practice_set_id'], 'q1', '再来一次')
        self.assertEqual(cm.exception.status, 429)

        inv = camp.create_invite(self.cfg, 'child-1')
        # Share URL must never leak proxy/TUN 198.18.x.x addresses
        self.assertNotIn('198.18.', inv.get('share_url', ''))
        sess = camp.redeem_invite(self.cfg, inv['invite'])
        self.assertIsNotNone(camp.resolve_session(self.cfg, sess['secret']))
        camp.revoke_child_access(self.cfg, 'child-1')
        self.assertIsNone(camp.resolve_session(self.cfg, sess['secret']))

    def test_10_m5_real_http_security_host_lan_cookie_and_ca_route(self):
        # Simulate LAN HTTP with child_secure=True enabled (must NOT emit ; Secure on plain HTTP!)
        self.cfg.child_secure = True
        server = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f'http://127.0.0.1:{port}'

        # 1. Invalid Host rejected (DNS rebinding guard)
        req_bad_host = Request(f'{base}/api/health', headers={'Host': 'evil.attacker.example'})
        with self.assertRaises(HTTPError) as cm:
            urlopen(req_bad_host, timeout=5)
        self.assertEqual(cm.exception.code, 403)

        # 2. Fetch CSRF token via /api/day and test /api/motivation/profile with whitelisted fields
        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            day_data = json.loads(r.read())
        token = day_data['token']

        # Clean profile save -> 200 OK
        req_prof = Request(
            f'{base}/api/motivation/profile',
            data=json.dumps({'child_id': 'child-1', 'sensitivity_care': 'steady'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Family-Token': token},
            method='POST',
        )
        with urlopen(req_prof, timeout=5) as r:
            self.assertEqual(r.status, 200)

        # 3. Child invite redeem over plain HTTP omits `; Secure` even when child_secure=True
        inv = camp.create_invite(self.cfg, 'child-1')
        req_red = Request(
            f'{base}/child/api/redeem',
            data=json.dumps({'invite': inv['invite']}).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urlopen(req_red, timeout=5) as r:
            cookie_hdr = r.headers.get('Set-Cookie') or ''
            self.assertIn('family_child_session=', cookie_hdr)
            self.assertNotIn('; Secure', cookie_hdr)

        # 4. /family-ca.crt returns 404 before issue, 200 after tls.issue
        with self.assertRaises(HTTPError) as cm2:
            urlopen(f'{base}/family-ca.crt', timeout=5)
        self.assertEqual(cm2.exception.code, 404)
        tls.issue(self.data, ['192.168.3.20'])
        with urlopen(f'{base}/family-ca.crt', timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertIn(b'BEGIN CERTIFICATE', r.read())

    def test_11_m6_multi_mistake_editable_batch_and_char_diffs(self):
        # 1. Single input containing 3 multi-subject mistakes splits cleanly into 3 editable cards
        ask_res = assistant.ask(self.cfg, {
            'child_id': 'child-1',
            'text': '1. 数学 42-15 算成 37 了忘退位；2. 英语单词 February 拼错；3. 语文古诗「床前明月光」默错',
        })
        self.assertEqual(ask_res['intent'], 'wrong_and_practice')
        mistakes = ask_res['card']['mistakes']
        self.assertEqual(len(mistakes), 3)
        self.assertEqual([m['subject'] for m in mistakes], ['数学', '英语', '语文'])
        self.assertTrue(all(m.get('error_cause_label') for m in mistakes))
        # Math carries inline lab_spec, English carries audio_text, Chinese carries chinese_exact
        self.assertEqual(mistakes[0]['practice_items'][0]['lab_spec']['type'], 'borrow')
        self.assertEqual(mistakes[1]['practice_items'][0]['audio_text'], 'February')
        self.assertEqual(mistakes[2]['practice_items'][1]['answer_type'], 'chinese_exact')

        # 2. Uncheck mistake #3, edit mistake #1 title, and batch-confirm the 2 selected mistakes
        edited = [dict(m) for m in mistakes]
        edited[0]['title'] = '错题：两位数退位减法（家长微调）'
        edited[2]['selected'] = False
        conf = assistant.confirm(self.cfg, {
            'action': 'save_multi_and_assign',
            'payload': {'child_id': 'child-1', 'day': self.cfg.today(), 'attachments': [], 'mistakes': edited},
            'request_key': 'm6-multi-001',
        })
        self.assertEqual(len(conf['record_ids']), 2)
        self.assertEqual(len(conf['practice_set_ids']), 2)

        # 3. Child camp receives lab_spec & audio_text, NEVER expected_answer or parent_reference
        inv = camp.create_invite(self.cfg, 'child-1')
        sess = camp.redeem_invite(self.cfg, inv['invite'])
        child = camp.resolve_session(self.cfg, sess['secret'])
        csnap = camp.child_snapshot(self.cfg, child)
        blob = json.dumps(csnap, ensure_ascii=False)
        for forbidden in ('expected_answer', 'parent_reference', '参考答案'):
            self.assertNotIn(forbidden, blob)
        self.assertIn('lab_spec', blob)
        self.assertIn('audio_text', blob)

        # 4. Character/letter diff feedback for Chinese exact & English spelling
        en_bad = math_verifier.check_child_answer('Febuary', 'February', 'english_spell')
        self.assertFalse(en_bad['correct'])
        self.assertIn('_', en_bad['diff_pattern'])
        cn_bad = math_verifier.check_child_answer('床前民月光', '床前明月光', 'chinese_exact')
        self.assertFalse(cn_bad['correct'])
        self.assertEqual(cn_bad['diff_pattern'], '床前□月光')
        cn_ok = math_verifier.check_child_answer('床前明月光！', '床前明月光', 'chinese_exact')
        self.assertTrue(cn_ok['correct'])

    def test_12_m6_paper_screen_roundtrip_spoken_code_and_photo_grade(self):
        # Assign a practice set first
        child = {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'}
        rec = rec_mod.save_record(self.cfg, child, {'subject': '数学', 'title': '错题：周长与面积', 'note': '混淆', 'source': rec_mod.WRONG_SOURCE})
        gen = practice_gen.generate_practice(self.cfg, child, '数学', '周长面积搞混了')
        pset = camp.assign_practice_set(self.cfg, child, record_id=rec['record_id'], subject='数学', title='错题：周长与面积', day=self.cfg.today(), items=gen['items'])
        code = camp.short_code_for_pset(pset['practice_set_id'])
        self.assertTrue(code.startswith('#P'))

        # 1. Spoken return with short code matches exact practice set & requires oral_explained for independent_pass
        ask_ret = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': f'打印卷 {code} 孩子做完了，独立全对'})
        self.assertEqual(ask_ret['intent'], 'review_practice')
        self.assertEqual(ask_ret['card']['practice_set_id'], pset['practice_set_id'])
        self.assertEqual(ask_ret['card']['verdict'], 'independent_pass')
        with self.assertRaises(camp.CampError) as cm_oral:
            assistant.confirm(self.cfg, {
                'action': 'review_practice_set',
                'payload': ask_ret['confirm_action']['payload'],
            })
        self.assertEqual(cm_oral.exception.code, 'oral_check_required')
        conf_ret = assistant.confirm(self.cfg, {
            'action': 'review_practice_set',
            'payload': dict(ask_ret['confirm_action']['payload'], oral_explained=True),
        })
        self.assertEqual(conf_ret['status'], 'completed')

        # 2. Photographed paper return via HTTP /api/practice/review-photo NEVER creates duplicate wrong records
        # and in offline/unreadable mode NEVER preselects independent_pass!
        server = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f'http://127.0.0.1:{port}'

        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            d0 = json.loads(r.read())
        token = d0['token']
        wrong_before = d0['learning']['counts']['wrong']
        up = storage.save_upload(self.cfg, TINY_PNG, 'graded.png')

        req_photo = Request(
            f'{base}/api/practice/review-photo',
            data=json.dumps({'child_id': 'child-1', 'practice_set_id': pset['practice_set_id'], 'attachments': [up['id']], 'note': '全做对了'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Family-Token': token},
            method='POST',
        )
        with urlopen(req_photo, timeout=5) as r:
            gp = json.loads(r.read())
        self.assertTrue(gp['ok'])
        self.assertEqual(gp['verdict'], '')
        self.assertEqual(len(gp['item_results']), len(gen['items']))

        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            d1 = json.loads(r.read())
        self.assertEqual(d1['learning']['counts']['wrong'], wrong_before, 'Paper photo grading must NEVER create duplicate wrong question')

    def test_13_m6_subject_depth_english_grammar_chinese_tracks_and_math_labs(self):
        child = {'id': 'child-2', 'name': '示例乙', 'grade': '六年级'}
        # English grammar track (not word clapping!)
        en_g = practice_gen.generate_practice(self.cfg, child, '英语', '一般现在时第三人称单数老忘加s')
        self.assertIn('信号词', en_g['items'][0]['role_label'])
        self.assertEqual(en_g['items'][1]['expected_answer'], 'reads')

        # Chinese 4 tracks
        cn_r = practice_gen.generate_practice(self.cfg, child, '语文', '阅读理解修辞赏析总漏点')
        self.assertIn('定位', cn_r['items'][0]['role_label'])
        cn_t = practice_gen.generate_practice(self.cfg, child, '语文', '形近字戴和带总是写串')
        self.assertIn('戴', cn_t['items'][0]['prompt'])
        cn_w = practice_gen.generate_practice(self.cfg, child, '语文', '修改病句经常缺主语')
        self.assertIn('主干', cn_w['items'][0]['role_label'])

        # Math parameterized labs
        m_nl = practice_gen.generate_practice(self.cfg, child, '数学', '正负数加减 -3+5 符号搞错')
        self.assertEqual(m_nl['items'][0]['lab_spec']['type'], 'number_line')
        m_ar = practice_gen.generate_practice(self.cfg, child, '数学', '长方形周长和面积混淆')
        self.assertEqual(m_ar['items'][0]['lab_spec']['type'], 'area')
        m_dv = practice_gen.generate_practice(self.cfg, child, '数学', '有余数的除法余数写太大')
        self.assertEqual(m_dv['items'][0]['lab_spec']['type'], 'div_remainder')

    def test_14_m6_inbox_stratified_digest_media_flag_and_refresh_endpoint(self):
        config.atomic_write_json(self.data / 'agent.json', {
            'enabled': True,
            'sources': [{'id': 'wx2@chatroom', 'platform': 'wechat', 'child_id': 'child-1', 'name': '三班群', 'enabled': True, 'cursor': '0'}],
        })
        now = self.cfg.now_iso()
        inbox_store.ingest(self.cfg, {
            'source_id': 'wx2@chatroom', 'expected_cursor': '0', 'cursor': '3',
            'checked_at': now, 'last_message_time': now,
            'messages': [
                {'id': '1', 'time': now, 'kind': 'text', 'sender': '张老师', 'text': '本周五背诵古诗两首，请家长周末检查。', 'unread': True},
                {'id': '2', 'time': now, 'kind': 'text', 'sender': '王老师', 'text': '紧急通知：明天带回数学试卷并请家长签字！', 'unread': True},
                {'id': '3', 'time': now, 'kind': 'image', 'sender': '王老师', 'text': '[图片：内容未读取，仅保留消息说明]', 'unread': True},
            ],
            'error': '',
        })
        server = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = server.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f'http://127.0.0.1:{port}'

        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            token = json.loads(r.read())['token']

        # Real POST /api/inbox/refresh processes all 3 messages
        req_ref = Request(f'{base}/api/inbox/refresh', data=b'{}', headers={'Content-Type': 'application/json', 'X-Family-Token': token}, method='POST')
        with urlopen(req_ref, timeout=5) as r:
            rf = json.loads(r.read())
        self.assertTrue(rf['ok'])
        self.assertEqual(rf['processed'], 3)
        self.assertGreaterEqual(rf['created'], 2)

        # Urgent item sorts BEFORE week item, and unread media image is flagged cleanly!
        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            snap = json.loads(r.read())
        hls = snap['digest']['highlights']
        self.assertEqual(hls[0]['urgency'], 'urgent')
        self.assertGreaterEqual(snap['digest']['unread_media_count'], 1)

        # Child transcribe endpoint rejects unauthenticated requests cleanly (401)
        req_unauth = Request(f'{base}/child/api/transcribe', data=b'RIFF0000WAVE', headers={'Content-Type': 'audio/wav'}, method='POST')
        with self.assertRaises(HTTPError) as cm:
            urlopen(req_unauth, timeout=5)
        self.assertEqual(cm.exception.code, 401)

    def test_15_m62_restart_safe_csrf_auto_cache_bust_and_casual_routing(self):
        from family_learning import VERSION
        import os, stat, zipfile

        # 1. Server #1 -> fetch CSRF token -> shut down -> Server #2 on same data dir keeps token valid!
        s1 = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        p1 = s1.server_address[1]
        t1 = threading.Thread(target=s1.serve_forever, daemon=True)
        t1.start()
        try:
            with urlopen(f'http://127.0.0.1:{p1}/api/day?child_id=child-1', timeout=5) as r:
                tok1 = json.loads(r.read())['token']
            # All 3 HTML entrypoints automatically carry subpath-safe ?v={VERSION} cache-busters
            for url_path, expected_asset in (
                ('/', f'./parent.js?v={VERSION}'),
                ('/', f'./parent.css?v={VERSION}'),
                ('/child/', f'./child.js?v={VERSION}'),
                ('/child/', f'./child.css?v={VERSION}'),
                ('/login', f'./login.js?v={VERSION}'),
            ):
                with urlopen(f'http://127.0.0.1:{p1}{url_path}', timeout=5) as r:
                    html = r.read().decode('utf-8')
                    self.assertIn(expected_asset, html, f'{url_path} missing {expected_asset}')
        finally:
            s1.shutdown()
            s1.server_close()

        # Verify .csrf_token is 0o600 and excluded from backups
        tok_file = self.data / '.csrf_token'
        self.assertTrue(tok_file.is_file())
        if os.name != 'nt':
            self.assertEqual(stat.S_IMODE(tok_file.stat().st_mode), 0o600)
        bdir = self.data / 'backups'
        bdir.mkdir(exist_ok=True)
        zpath = bdir / 'check-no-csrf.zip'
        backup.create(self.root, zpath)
        with zipfile.ZipFile(zpath) as zf:
            self.assertFalse(any('.csrf_token' in n for n in zf.namelist()))

        # Server #2 accepts tok1 seamlessly (zero breakage on unrefreshed browser tabs!)
        s2 = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        p2 = s2.server_address[1]
        t2 = threading.Thread(target=s2.serve_forever, daemon=True)
        t2.start()
        self.addCleanup(s2.shutdown)
        self.addCleanup(s2.server_close)
        req_after_restart = Request(
            f'http://127.0.0.1:{p2}/api/assistant/ask',
            data=json.dumps({'child_id': 'child-1', 'text': '汇总今天微信和QQ群通知'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Family-Token': tok1},
            method='POST',
        )
        with urlopen(req_after_restart, timeout=5) as r:
            ans = json.loads(r.read())
        self.assertTrue(ans['ok'])
        self.assertEqual(ans['intent'], 'inbox_summary')

        # 2. Casual parent natural-language notice/homework questions NEVER misroute into fake wrong-questions!
        for casual_q in (
            '今天数学作业是什么',
            '语文老师说了什么',
            '今天作业有哪些',
            '看看微信通知',
            '英语听写什么时候',
            '帮我看下今天有什么通知',
        ):
            r = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': casual_q})
            self.assertEqual(r['intent'], 'inbox_summary', f'Misrouted casual query: {casual_q} -> {r["intent"]}')

        # Genuine mistake mentioning homework still routes cleanly to wrong_and_practice
        real_wrong = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '今天数学作业第3题 42-15 算成 37 了'})
        self.assertEqual(real_wrong['intent'], 'wrong_and_practice')

    def test_16_m63_url_submission_subpath_cookie_and_llm_401_alert(self):
        from urllib.request import HTTPRedirectHandler, build_opener
        from family_learning.core import llm

        # 1. URLs NEVER become English spelling words in scaffolds, parent router, or child helper
        self.assertEqual(scaffolds.extract_english_words('https://mp.weixin.qq.com/s/AbCdEf12345'), [])
        self.assertEqual(scaffolds.extract_english_words('复习 library https://example.invalid/doc'), ['library'])

        # 2. External link submission returns link_capture (NOT english_memory!) and saves cleanly to today's tasks
        long_url = 'https://example.invalid/homework/sheet?' + ('param=' + 'a' * 100 + '&') * 9
        self.assertGreater(len(long_url), 900)
        lk = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': f'本周数学拓展资料 {long_url}'})
        self.assertEqual(lk['intent'], 'link_capture')
        self.assertEqual(lk['card']['kind'], 'link_note')
        self.assertEqual(lk['confirm_action']['action'], 'save_link_task')
        conf = assistant.confirm(self.cfg, {
            'action': 'save_link_task',
            'payload': lk['confirm_action']['payload'],
            'request_key': 'link-task-001',
        })
        self.assertTrue(conf['ok'])
        snap = agenda.parent_day_snapshot(self.cfg, 'child-1')
        self.assertTrue(any('本周数学拓展资料' in t['title'] for t in snap['tasks']['open']))

        # 3. Mistake + URL routes to real math wrong_and_practice (NEVER English!) and preserves link in note
        mw = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '数学 42-15 算成 37 忘退位 https://example.invalid/q1'})
        self.assertEqual(mw['intent'], 'wrong_and_practice')
        self.assertEqual(mw['card']['subject'], '数学')
        self.assertIn('https://example.invalid/q1', mw['card']['mistakes'][0]['note'])

        # 4. Self child-invite URL pasted into assistant gets friendly guidance
        inv_ask = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': 'http://192.168.3.20:8765/child/#invite=abc123xyz987'})
        self.assertEqual(inv_ask['intent'], 'link_self_entry')

        # 5. Child helper handles URLs gracefully (never teaches spelling "https"!)
        ch_u = assistant.child_helper_reply('https://example.invalid/page1', grade='三年级')
        self.assertEqual(ch_u['intent'], 'link_hint')
        self.assertNotIn('ht · tps', json.dumps(ch_u, ensure_ascii=False))

        # 6. Strict SSRF guard blocks loopback, RFC1918 LAN, link-local metadata, and test hosts
        for blocked in (
            'http://127.0.0.1:8765/api/day',
            'http://192.168.3.20:8765/',
            'http://169.254.169.254/latest/meta-data/',
            'http://localhost:8765/',
            'http://printer.local/',
            'https://example.invalid/test',
        ):
            ok, _ = assistant._is_safe_public_url(blocked)
            self.assertFalse(ok, f'SSRF guard failed to block {blocked}')

        # 7. Reverse-proxied public HTTPS subpath `/family` sets child cookie Path=/family/child/ + Secure even from 127.0.0.1 tunnel
        acfg = auth.make_config('https://family.example.invalid/family', 'parent', 'a-very-strong-test-passphrase-123')
        config.atomic_write_json(self.data / 'access.json', acfg)
        s = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = s.server_address[1]
        th = threading.Thread(target=s.serve_forever, daemon=True)
        th.start()
        self.addCleanup(s.shutdown)
        self.addCleanup(s.server_close)
        base = f'http://127.0.0.1:{port}'

        inv = camp.create_invite(self.cfg, 'child-1')
        req_proxied = Request(
            f'{base}/child/api/redeem',
            data=json.dumps({'invite': inv['invite']}).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'Host': 'family.example.invalid',
                'X-Forwarded-Proto': 'https',
                'X-Forwarded-For': '203.0.113.55',
            },
            method='POST',
        )
        with urlopen(req_proxied, timeout=5) as r:
            ck = r.headers.get('Set-Cookie') or ''
            self.assertIn('Path=/family/child/', ck)
            self.assertIn('; Secure', ck)

        # GET /child redirects relatively to child/ (preserving /family/child/), and /favicon.ico returns 204
        class _NoRedir(HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = build_opener(_NoRedir())
        with self.assertRaises(HTTPError) as cm_red:
            opener.open(f'{base}/child', timeout=5)
        self.assertEqual(cm_red.exception.code, 302)
        self.assertEqual(cm_red.exception.headers.get('Location'), 'child/')
        with urlopen(f'{base}/favicon.ico', timeout=5) as r:
            self.assertEqual(r.status, 204)

        # 8. LLM 401 auth error surfaces homepage alert & puts worker in cooldown until model.json is updated
        config.atomic_write_json(self.data / 'model.json', {
            'base_url': 'https://api.example.invalid/v1', 'model': 'm1', 'light_model': '', 'api_key': 'expired', 'reasoning_effort': '',
        })
        config.atomic_write_json(self.data / 'agent.json', {
            'enabled': True,
            'sources': [{'id': 'wx3@chatroom', 'platform': 'wechat', 'child_id': 'child-1', 'name': '三班', 'enabled': True, 'cursor': '0'}],
        })
        now_iso = self.cfg.now_iso()
        inbox_store.ingest(self.cfg, {
            'source_id': 'wx3@chatroom', 'expected_cursor': '0', 'cursor': '1',
            'checked_at': now_iso, 'last_message_time': now_iso,
            'messages': [{'id': '1', 'time': now_iso, 'kind': 'text', 'sender': '老师', 'text': '今日数学作业第10页', 'unread': True}],
            'error': '',
        })
        with db.tx(self.cfg.db_path, immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO agent_runtime(id, state, last_run, last_error) VALUES (1, 'degraded', ?, ?)",
                (now_iso, '模型鉴权失败（HTTP 401）'),
            )
        alert_txt = llm.health_alert(self.data, self.cfg.db_path)
        self.assertIn('401', alert_txt)
        snap_alert = agenda.parent_day_snapshot(self.cfg, 'child-1')
        self.assertTrue(any('401' in a for a in snap_alert['sources_health']['alerts']))
        w_cool = worker.run_once(self.cfg)
        self.assertEqual(w_cool['state'], 'auth_cooldown')

    def test_17_m7_15min_math_loop_transcribe_knowledge_coaching_verdicts_and_calendar(self):
        # 1. Photo upload -> verbatim handwriting transcription first (0-DDL, zero practice generated yet)
        up = storage.save_upload(self.cfg, TINY_PNG, 'math-p1.png')
        before_sha = hashlib.sha256(self.cfg.db_path.read_bytes()).hexdigest()
        tr = assistant.ask(self.cfg, {
            'child_id': 'child-1',
            'text': '第2题 52-17 写成 45',
            'attachments': [up['id']],
        })
        self.assertEqual(tr['intent'], 'photo_transcribe_preview')
        self.assertEqual(tr['card']['kind'], 'photo_transcribe')
        self.assertTrue(tr['card']['items'][0]['unclear_flag'])
        self.assertEqual(before_sha, hashlib.sha256(self.cfg.db_path.read_bytes()).hexdigest())

        # Parent edits & confirms verbatim handwriting -> generates 15-min coached practice & saves verbatim note
        ask2 = assistant.ask(self.cfg, {
            'child_id': 'child-1',
            'attachments': [up['id']],
            'confirmed_transcript': [{
                'item_no': '第2题', 'subject': '数学',
                'question_text': '52 - 17 = ?', 'child_written': '45',
            }],
        })
        self.assertEqual(ask2['intent'], 'wrong_and_practice')
        q_items = ask2['card']['practice_items']
        self.assertEqual(sum(int(q.get('stage_minutes') or 0) for q in q_items), 15)
        self.assertTrue(all(q.get('coach_question') and q.get('stage_title') for q in q_items))

        saved = assistant.confirm(self.cfg, {
            'action': ask2['confirm_action']['action'],
            'payload': ask2['confirm_action']['payload'],
            'request_key': 'm7-confirm-001',
        })
        rid = saved['record_id']
        psid1 = saved['practice_set_id']

        # 2. Original wrong-question card directly carries knowledge_card + prerequisite step-back AND verbatim note
        snap0 = agenda.parent_day_snapshot(self.cfg, 'child-1')
        wcard = next(w for w in snap0['learning']['wrong'] if w['id'] == rid)
        self.assertIn('题目原文：52 - 17 = ?', wcard['note'])
        self.assertIn('孩子原写：45', wcard['note'])
        self.assertTrue(wcard.get('knowledge_card'))
        self.assertIn('退位', wcard['knowledge_card']['concept'])
        self.assertIn('1个十', wcard['knowledge_card']['prereq_name'])

        # 3. Child requests 2 hints -> Parent grades `helped_pass` -> NOT independent, schedules tomorrow + swap_numbers
        child = {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'}
        camp.practice_request_hint(self.cfg, child, psid1, 'q1')
        camp.practice_request_hint(self.cfg, child, psid1, 'q2')
        rev_help = camp.parent_review_practice(self.cfg, child, psid1, 'helped_pass', note='提示十位退位后算对了')
        self.assertEqual(rev_help['next_step']['kind'], 'swap_numbers_same_type')
        self.assertTrue(rev_help['calendar_review']['event_id'])
        tomorrow = (dt.date.fromisoformat(self.cfg.today()) + dt.timedelta(days=1)).isoformat()
        self.assertEqual(rev_help['calendar_review']['day'], tomorrow)

        # Verify next practice generation reads recent hints & verdict before generating!
        s = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = s.server_address[1]
        th = threading.Thread(target=s.serve_forever, daemon=True)
        th.start()
        self.addCleanup(s.shutdown)
        self.addCleanup(s.server_close)
        base = f'http://127.0.0.1:{port}'
        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            d_after_help = json.loads(r.read())
        tok = d_after_help['token']
        # Upcoming calendar review is visibly shown right after verdict!
        self.assertTrue(any(u['review']['record_id'] == rid and u['day'] == tomorrow for u in d_after_help['upcoming_reviews']))

        req_gen = Request(
            f'{base}/api/practice/generate',
            data=json.dumps({'child_id': 'child-1', 'record_id': rid}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Family-Token': tok},
            method='POST',
        )
        with urlopen(req_gen, timeout=5) as r:
            g_res = json.loads(r.read())
        self.assertTrue(g_res['ok'])
        self.assertEqual(g_res['difficulty_policy'], 'hold_same_level')  # because child used 2 hints!
        self.assertIn('提示 2 次', g_res['adaptive_basis'])
        psid2 = g_res['practice_set_id']

        # 4. Still wrong -> hold_same_level, updates same calendar event (0 duplicates!)
        rev_stuck = camp.parent_review_practice(self.cfg, child, psid2, 'still_wrong', note='十位还漏减1')
        self.assertEqual(rev_stuck['next_step']['kind'], 'hold_same_level')
        self.assertEqual(rev_stuck['calendar_review']['event_id'], rev_help['calendar_review']['event_id'])

        # 5. Independent pass (oral_explained=True) -> schedules further interval back to calendar, still 1 single row!
        rev_ind = camp.parent_review_practice(self.cfg, child, psid2, 'independent_pass', oral_explained=True)
        self.assertEqual(rev_ind['next_step']['kind'], 'calendar_scheduled')
        self.assertTrue(rev_ind['oral_explained'])
        self.assertGreater(rev_ind['calendar_review']['day'], self.cfg.today())

        snap_final = agenda.parent_day_snapshot(self.cfg, 'child-1')
        cal_for_rid = [u for u in snap_final['upcoming_reviews'] if u['review']['record_id'] == rid]
        self.assertEqual(len(cal_for_rid), 1, 'Repeated reviews on one mistake must update 1 calendar event, not duplicate')
        wcard_final = next(w for w in snap_final['learning']['wrong'] if w['id'] == rid)
        self.assertEqual(wcard_final['calendar_review']['day'], rev_ind['calendar_review']['day'])

    def test_18_issue366_oral_check_offline_grade_and_honest_llm_error(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from family_learning.core import llm

        child = {'id': 'child-1', 'name': '示例甲', 'grade': '三年级'}
        rec = rec_mod.save_record(self.cfg, child, {
            'subject': '数学', 'title': '错题：两位数退位减法', 'note': '42-15=37', 'source': rec_mod.WRONG_SOURCE,
        })
        gen = practice_gen.generate_practice(self.cfg, child, '数学', '42-15 忘退位')
        pset = camp.assign_practice_set(
            self.cfg, child, record_id=rec['record_id'], subject='数学',
            title='错题：两位数退位减法', day=self.cfg.today(), items=gen['items'],
        )
        psid = pset['practice_set_id']

        # 1. Backend enforces oral_explained=True for independent_pass; helped_pass / still_wrong remain 1-click
        with self.assertRaises(camp.CampError) as cm:
            camp.parent_review_practice(self.cfg, child, psid, 'independent_pass', oral_explained=False)
        self.assertEqual(cm.exception.status, 400)
        self.assertEqual(cm.exception.code, 'oral_check_required')

        self.assertEqual(camp.parent_review_practice(self.cfg, child, psid, 'helped_pass')['status'], 'completed')
        self.assertEqual(camp.parent_review_practice(self.cfg, child, psid, 'still_wrong')['status'], 'needs_retry')

        # 2. HTTP /api/practice/review strictly rejects independent_pass without oral_explained=True
        srv = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        base = f'http://127.0.0.1:{port}'

        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            tok = json.loads(r.read())['token']

        req_bad = Request(
            f'{base}/api/practice/review',
            data=json.dumps({'child_id': 'child-1', 'practice_set_id': psid, 'verdict': 'independent_pass'}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Family-Token': tok},
            method='POST',
        )
        with self.assertRaises(HTTPError) as cm_http:
            urlopen(req_bad, timeout=5)
        self.assertEqual(cm_http.exception.code, 400)
        err_body = json.loads(cm_http.exception.read().decode('utf-8'))
        self.assertEqual(err_body['code'], 'oral_check_required')

        req_ok = Request(
            f'{base}/api/practice/review',
            data=json.dumps({'child_id': 'child-1', 'practice_set_id': psid, 'verdict': 'independent_pass', 'oral_explained': True}).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'X-Family-Token': tok},
            method='POST',
        )
        with urlopen(req_ok, timeout=5) as r:
            ok_rev = json.loads(r.read())
        self.assertTrue(ok_rev['ok'])
        self.assertTrue(ok_rev['oral_explained'])

        # 3. Mock upstream LLM returning 401 -> honest error surfaced on photo transcribe, practice gen, paper grade, /api/day, and /api/settings/model/test!
        mock_state = {'mode': '401'}

        class _MockLLM(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or '0')
                if length:
                    self.rfile.read(length)
                if mock_state['mode'] == '401':
                    body = json.dumps({'error': {'code': 'AuthenticationError', 'message': "The API key doesn't exist"}}).encode('utf-8')
                    self.send_response(401)
                elif mock_state['mode'] == 'unclear_grade':
                    inner = json.dumps({
                        'verdict': 'independent_pass',
                        'summary': '看不清',
                        'item_results': [
                            {'item_id': it['id'], 'observed_answer': '', 'status': 'unclear', 'note': '反光看不清'}
                            for it in gen['items']
                        ],
                    }, ensure_ascii=False)
                    body = json.dumps({
                        'model': 'mock-vision-v1',
                        'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': inner}]}],
                    }, ensure_ascii=False).encode('utf-8')
                    self.send_response(200)
                else:
                    body = json.dumps({
                        'model': 'mock-vision-v1',
                        'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'OK'}]}],
                    }).encode('utf-8')
                    self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        mock_srv = HTTPServer(('127.0.0.1', 0), _MockLLM)
        mock_port = mock_srv.server_address[1]
        threading.Thread(target=mock_srv.serve_forever, daemon=True).start()
        self.addCleanup(mock_srv.shutdown)
        self.addCleanup(mock_srv.server_close)

        config.atomic_write_json(self.data / 'model.json', {
            'base_url': f'http://127.0.0.1:{mock_port}/api/v3/responses',
            'model': 'mock-vision-v1',
            'light_model': '',
            'api_key': 'expired-test-key',
            'reasoning_effort': '',
        })

        # 3a. Photo upload with dead 401 key MUST surface honest llm_error in card & reply (never silently pretend it worked!)
        up = storage.save_upload(self.cfg, TINY_PNG, 'real-hw.png')
        tr_401 = assistant.ask(self.cfg, {'child_id': 'child-1', 'text': '', 'attachments': [up['id']]})
        self.assertEqual(tr_401['intent'], 'photo_transcribe_preview')
        self.assertEqual(tr_401['card']['source'], 'local')
        self.assertIn('401', tr_401['card']['llm_error'])
        self.assertIn('401', tr_401['reply'])

        # 3b. /api/day immediately reflects llm.healthy == False and surfaces the 401 alert (even without agent_runtime!)
        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            day_401 = json.loads(r.read())
        self.assertTrue(day_401['llm']['configured'])
        self.assertFalse(day_401['llm']['healthy'])
        self.assertIn('401', day_401['llm']['alert'])
        self.assertTrue(any('401' in a for a in day_401['sources_health']['alerts']))

        # 3c. Paper photo grading with 401 key returns empty verdict + explicit llm_error
        gp_401 = practice_gen.grade_paper_photo(self.cfg, child, {'title': 't', 'items': gen['items']}, [(TINY_PNG, 'image/png')])
        self.assertEqual(gp_401['verdict'], '')
        self.assertIn('401', gp_401['llm_error'])

        # 3d. POST /api/settings/model/test catches 401 cleanly
        req_test_401 = Request(
            f'{base}/api/settings/model/test',
            data=b'{}',
            headers={'Content-Type': 'application/json', 'X-Family-Token': tok},
            method='POST',
        )
        with urlopen(req_test_401, timeout=5) as r:
            t_fail = json.loads(r.read())
        self.assertFalse(t_fail['ok'])
        self.assertEqual(t_fail['status'], 401)
        self.assertIn('401', t_fail['error'])

        # 3e. Even if LLM returns 200 with all item_results unclear, grade_paper_photo MUST clear verdict to ''
        mock_state['mode'] = 'unclear_grade'
        gp_unclear = practice_gen.grade_paper_photo(self.cfg, child, {'title': 't', 'items': gen['items']}, [(TINY_PNG, 'image/png')])
        self.assertEqual(gp_unclear['source'], 'llm')
        self.assertEqual(gp_unclear['verdict'], '')

        # 3f. Once upstream key is fixed, POST /api/settings/model/test succeeds and clears /api/day health alert!
        mock_state['mode'] = 'ok'
        req_test_ok = Request(
            f'{base}/api/settings/model/test',
            data=b'{}',
            headers={'Content-Type': 'application/json', 'X-Family-Token': tok},
            method='POST',
        )
        with urlopen(req_test_ok, timeout=5) as r:
            t_ok = json.loads(r.read())
        self.assertTrue(t_ok['ok'])
        self.assertEqual(t_ok['model'], 'mock-vision-v1')

        with urlopen(f'{base}/api/day?child_id=child-1', timeout=5) as r:
            day_ok = json.loads(r.read())
        self.assertTrue(day_ok['llm']['healthy'])
        self.assertEqual(day_ok['llm']['alert'], '')

    def test_19_stale_non_iso_tasks_and_old_notices_never_pollute_today(self):
        # Seed legacy September non-ISO tasks (where Chinese Unicode > '2027-01-01'!) + old September notices
        with db.tx(self.cfg.db_path, immediate=True) as conn:
            conn.execute(
                "INSERT INTO manual_tasks(id, child, title, due, original_status, source, action) VALUES (?,?,?,?,?,?,?)",
                ('MANUAL-SEP1', '示例甲', '9月旧宣讲', '图片写9月7日前截止，09-07宣讲已过', '待跟进', '历史记录 2026-09-07', ''),
            )
            conn.execute(
                "INSERT INTO manual_tasks(id, child, title, due, original_status, source, action) VALUES (?,?,?,?,?,?,?)",
                ('MANUAL-SEP2', '示例甲', '9月无截止旧项', '无明确截止', '待跟进', '历史台账', ''),
            )
            conn.execute(
                '''INSERT INTO agent_items(id, job_id, child_id, kind, title, body, evidence, due, state, created, updated, task_id, plan)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                ('item_sep_pending', 'j1', 'child-1', 'school', '9月旧待确认通知', '旧内容', '', '', 'pending', '2026-09-10T10:00:00+08:00', '2026-09-10T10:00:00+08:00', '', '{}'),
            )
            conn.execute(
                '''INSERT INTO agent_items(id, job_id, child_id, kind, title, body, evidence, due, state, created, updated, task_id, plan)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                ('item_sep_acc', 'j1', 'child-1', 'school', '9月已接收无截止旧通知', '旧内容', '', '', 'accepted', '2026-09-12T10:00:00+08:00', '2026-09-12T10:00:00+08:00', '', '{}'),
            )
            now_iso = self.cfg.now_iso()
            conn.execute(
                '''INSERT INTO agent_items(id, job_id, child_id, kind, title, body, evidence, due, state, created, updated, task_id, plan)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                ('item_today_pending', 'j2', 'child-1', 'school', '今日新待确认通知', '今天作业', '', '', 'pending', now_iso, now_iso, '', '{}'),
            )

        # Accepting today's undated notice puts it into today's open tasks (via fresh `updated` timestamp)
        inbox_store.act_on_notice(self.cfg, 'item_today_pending', 'accept')
        # Saving a new manual task today without passing `due` defaults to today and stays in open tasks
        inbox_store.save_manual_task(self.cfg, {'id': 'child-1', 'name': '示例甲'}, title='今日新收藏任务')

        snap = agenda.parent_day_snapshot(self.cfg, 'child-1')
        open_titles = [t['title'] for t in snap['tasks']['open']]
        older_titles = [t['title'] for t in snap['tasks']['older']]

        self.assertIn('今日新待确认通知', open_titles)
        self.assertIn('今日新收藏任务', open_titles)
        for stale in ('9月旧宣讲', '9月无截止旧项', '9月已接收无截止旧通知'):
            self.assertNotIn(stale, open_titles, f'Stale item leaked into open_tasks: {stale}')
            self.assertIn(stale, older_titles)

        # September pending notice NEVER inflates recent 7-day pending notice list
        self.assertFalse(any(n['title'] == '9月旧待确认通知' for n in snap['notices']))
        self.assertEqual(snap['digest']['pending_notice_count'], 0)
        self.assertGreaterEqual(snap['digest']['archived_pending_notice_count'], 1)

        # Unread WeChat image message NEVER exposes raw '[image：内容未读取...]' as highlight card title
        config.atomic_write_json(self.data / 'agent.json', {
            'enabled': True,
            'sources': [{'id': 'wx_img@chatroom', 'platform': 'wechat', 'child_id': 'child-1', 'name': '一班群', 'enabled': True, 'cursor': '0'}],
        })
        now_iso = self.cfg.now_iso()
        inbox_store.ingest(self.cfg, {
            'source_id': 'wx_img@chatroom', 'expected_cursor': '0', 'cursor': '1',
            'checked_at': now_iso, 'last_message_time': now_iso,
            'messages': [{'id': 'm_img1', 'time': now_iso, 'kind': 'image', 'sender': '李老师', 'text': '[image：内容未读取，仅保留消息说明]\n[图片]', 'unread': True}],
            'error': '',
        })
        snap_img = agenda.parent_day_snapshot(self.cfg, 'child-1')
        hl_titles = [h['title'] for h in snap_img['digest']['highlights']]
        self.assertFalse(any(t.startswith('[image') for t in hl_titles), hl_titles)
        self.assertTrue(any('李老师发了图片通知' in t for t in hl_titles), hl_titles)

        # Zero-privacy live sanity checker validates real server invariants end-to-end
        from family_learning.core import sanity
        srv = srv_mod.create_server(self.cfg, host='127.0.0.1', port=0, use_tls=False)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        sres = sanity.run_checks(self.cfg, urls=(f'http://127.0.0.1:{port}',))
        self.assertTrue(sres['ok'], sres)


if __name__ == '__main__':
    unittest.main()

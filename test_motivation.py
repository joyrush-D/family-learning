"""Unit & integration tests for M2 Mental Health & Growth Motivation Engine (AC14).

All test data is strictly synthetic / fictitious.
"""
import datetime as dt
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import family_motivation


def _make_db():
    c = sqlite3.connect(':memory:')
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        child TEXT NOT NULL,
        day TEXT NOT NULL,
        category TEXT NOT NULL,
        subject TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        attachments TEXT NOT NULL DEFAULT '[]',
        created TEXT NOT NULL DEFAULT '',
        linked_task_id TEXT,
        followup_kind TEXT,
        related_record_id INTEGER,
        assistance TEXT,
        practice_relation TEXT
    )""")
    return c


class TestMotivationEngine(unittest.TestCase):
    def test_zero_ddl_on_read(self):
        c = _make_db()
        before = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        state = family_motivation.read_state(c, 'c1', '2026-12-22')
        after = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(before, after)
        self.assertFalse(state['profile']['configured'])
        self.assertEqual(state['profile']['sensitivity_care'], 'gentle_start')
        self.assertEqual(state['signals']['pause_count'], 0)
        self.assertEqual(state['signals']['mood'], '')

    def test_profile_save_validation_and_child_isolation(self):
        c = _make_db()
        saved = family_motivation.save_profile(
            c,
            'child-a',
            {
                'curiosity_style': 'hands_on',
                'structure_need': 'flexible',
                'social_energy': 'independent',
                'sensitivity_care': 'challenge',
                'autonomy_pick': '科学小问号',
            },
            now='2026-12-22T14:00:00+08:00',
        )
        self.assertTrue(saved['configured'])
        self.assertEqual(saved['version'], 1)
        self.assertEqual(saved['sensitivity_care'], 'challenge')
        self.assertEqual(saved['autonomy_pick'], '科学小问号')

        # Updating increments version and preserves unspecified fields
        saved2 = family_motivation.save_profile(c, 'child-a', {'social_energy': 'co_work'})
        self.assertEqual(saved2['version'], 2)
        self.assertEqual(saved2['social_energy'], 'co_work')
        self.assertEqual(saved2['curiosity_style'], 'hands_on')

        # Child B stays unaffected (default)
        child_b = family_motivation.read_profile(c, 'child-b')
        self.assertFalse(child_b['configured'])
        self.assertEqual(child_b['sensitivity_care'], 'gentle_start')

        # Invalid options & unknown fields rejected
        with self.assertRaises(family_motivation.MotivationError):
            family_motivation.save_profile(c, 'child-a', {'sensitivity_care': 'invalid'})
        with self.assertRaises(family_motivation.MotivationError):
            family_motivation.save_profile(c, 'child-a', {'evil_field': 'x'})

    def test_adaptations_from_temperament(self):
        gentle = family_motivation.adaptations(family_motivation.DEFAULT_PROFILE)
        self.assertTrue(gentle['focus_first_mode'])
        self.assertEqual(gentle['micro_start_minutes'], 5)
        self.assertEqual(gentle['overload_threshold'], 3)

        challenger = family_motivation.adaptations({
            'curiosity_style': 'hands_on',
            'structure_need': 'flexible',
            'social_energy': 'independent',
            'sensitivity_care': 'challenge',
        })
        self.assertFalse(challenger['focus_first_mode'])
        self.assertEqual(challenger['micro_start_minutes'], 10)
        self.assertEqual(challenger['overload_threshold'], 5)

    def test_child_events_and_idempotency(self):
        c = _make_db()
        e1 = family_motivation.record_child_event(
            c, 'child-a', '2026-12-22',
            {'kind': 'pause', 'text': '歇 3 分钟', 'request_key': 'req-pause-1'},
        )
        e2 = family_motivation.record_child_event(
            c, 'child-a', '2026-12-22',
            {'kind': 'pause', 'text': '歇 3 分钟', 'request_key': 'req-pause-1'},
        )
        self.assertEqual(e1['id'], e2['id'])

        family_motivation.record_child_event(
            c, 'child-a', '2026-12-22',
            {'kind': 'mood', 'mood': 'stuck', 'request_key': 'req-mood-1'},
        )
        family_motivation.record_child_event(
            c, 'child-a', '2026-12-22',
            {'kind': 'help_request', 'text': '分数应用题第 2 步卡住了', 'request_key': 'req-help-1'},
        )
        family_motivation.record_child_event(
            c, 'child-a', '2026-12-22',
            {'kind': 'autonomy_explore', 'text': '画一只小恐龙', 'request_key': 'req-auto-1'},
        )
        family_motivation.record_child_event(
            c, 'child-a', '2026-12-22',
            {'kind': 'focus_order', 'item_id': 'item-99', 'request_key': 'req-order-1'},
        )

        sig = family_motivation.today_events(c, 'child-a', '2026-12-22')
        self.assertEqual(sig['pause_count'], 1)  # idempotent!
        self.assertEqual(sig['mood'], 'stuck')
        self.assertEqual(sig['mood_label'], '有点卡壳')
        self.assertEqual(len(sig['help_requests']), 1)
        self.assertEqual(sig['help_requests'][0]['text'], '分数应用题第 2 步卡住了')
        self.assertEqual(sig['autonomy_explore'], '画一只小恐龙')
        self.assertEqual(sig['focus_item_id'], 'item-99')

        # Other child isolated
        sig_b = family_motivation.today_events(c, 'child-b', '2026-12-22')
        self.assertEqual(sig_b['pause_count'], 0)
        self.assertEqual(sig_b['mood'], '')

    def test_child_privacy_sanitization_and_victory_wall(self):
        c = _make_db()
        records = [
            {
                'id': 1, 'child': '示例甲', 'day': '2026-12-19', 'category': '学习进展',
                'subject': '数学', 'title': '错题：两位数退位减法 参考答案：17',
                'note': '家长私密备注：孩子当时有点急躁；教师参考：17',
                'followup_kind': None, 'related_record_id': None,
            },
            {
                'id': 2, 'child': '示例甲', 'day': '2026-12-21', 'category': '学习进展',
                'subject': '数学', 'title': '复测：两位数退位减法',
                'note': '家长私密备注：独立完成无提示',
                'followup_kind': '独立复测', 'related_record_id': 1,
            },
            {
                'id': 3, 'child': '示例甲', 'day': '2026-12-20', 'category': '学习进展',
                'subject': '语文', 'title': '【待核】古诗填空',
                'note': '待核（未判定，不计答错或掌握）：照片模糊',
                'followup_kind': None, 'related_record_id': None,
            },
            {
                'id': 4, 'child': '示例甲', 'day': '2026-12-22', 'category': '兴趣',
                'subject': '科学', 'title': '搭了一个风力小车',
                'note': '家长私密备注：很专注',
                'followup_kind': None, 'related_record_id': None,
            },
            {
                'id': 5, 'child': '示例乙', 'day': '2026-12-22', 'category': '学习进展',
                'subject': '英语', 'title': '示例乙的秘密记录',
                'note': '另一个孩子的内容',
                'followup_kind': None, 'related_record_id': None,
            },
        ]
        state = family_motivation.read_state(c, 'c1', '2026-12-22')
        child_snap = family_motivation.build_child_snapshot({'id': 'c1', 'name': '示例甲'}, records, '2026-12-22', state)
        blob = json.dumps(child_snap, ensure_ascii=False)

        # Privacy & anti-labeling invariants
        self.assertNotIn('家长私密备注', blob)
        self.assertNotIn('教师参考', blob)
        self.assertNotIn('参考答案', blob)
        self.assertNotIn('示例乙', blob)
        self.assertNotIn('古诗填空', blob)  # unresolved 待核 excluded
        self.assertNotIn('praise_cues', child_snap)
        self.assertNotIn('overload_guard', child_snap)
        self.assertNotIn('已掌握', blob)
        self.assertNotIn('%', blob)

        # Victories include retest win and interest spark
        kinds = {v['kind'] for v in child_snap['victories']}
        self.assertIn('retest_win', kinds)
        self.assertIn('interest_spark', kinds)

    def test_parent_praise_cues_and_overload_guard(self):
        c = _make_db()
        family_motivation.record_child_event(
            c, 'c1', '2026-12-22', {'kind': 'mood', 'mood': 'tired', 'request_key': 'm1'}
        )
        family_motivation.record_child_event(
            c, 'c1', '2026-12-22', {'kind': 'help_request', 'text': '英语背诵有点累', 'request_key': 'h1'}
        )
        family_motivation.record_child_event(
            c, 'c1', '2026-12-22', {'kind': 'autonomy_explore', 'text': '看昆虫绘本', 'request_key': 'a1'}
        )
        records = [
            {
                'id': 10, 'child': '示例甲', 'day': '2026-12-18', 'category': '学习进展',
                'subject': '语文', 'title': '错题：静夜思默写', 'note': '',
                'followup_kind': None, 'related_record_id': None,
            },
            {
                'id': 11, 'child': '示例甲', 'day': '2026-12-21', 'category': '学习进展',
                'subject': '语文', 'title': '复测：静夜思默写', 'note': '',
                'followup_kind': '独立复测', 'related_record_id': 10,
            },
        ]
        state = family_motivation.read_state(c, 'c1', '2026-12-22')
        snap = family_motivation.build_parent_snapshot(
            {'id': 'c1', 'name': '示例甲'}, records, '2026-12-22', state,
            overdue_count=2, due_review_count=2,
        )
        self.assertEqual(snap['overload_guard']['level'], 'high')
        self.assertEqual(snap['overload_guard']['active_load'], 4)
        self.assertGreaterEqual(len(snap['praise_cues']), 2)
        all_scripts = ' '.join(x['script'] for x in snap['praise_cues'])
        self.assertIn('静夜思默写', all_scripts)
        self.assertIn('暂停/找我搭把手', all_scripts)
        self.assertNotIn('已掌握', all_scripts)

        # Low load & calm state -> ok
        c2 = _make_db()
        st2 = family_motivation.read_state(c2, 'c2', '2026-12-22')
        snap_ok = family_motivation.build_parent_snapshot(
            {'id': 'c2', 'name': '示例乙'}, [], '2026-12-22', st2,
            overdue_count=1, due_review_count=0,
        )
        self.assertEqual(snap_ok['overload_guard']['level'], 'ok')

    def test_app_and_child_store_integration(self):
        import hashlib
        import app
        import family_child
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix='family-mot-test-') as tmp:
            root = Path(tmp).resolve()
            old_root, old_data, old_db = app.ROOT, app.DATA, app.DB
            try:
                app.ROOT = root
                app.DATA = root / 'private'
                app.DB = app.DATA / 'family.sqlite3'
                app.DATA.mkdir(parents=True)
                (root / '家庭运行规则.md').write_text('| child-1 | 示例甲 | 女 | 9岁 | 三年级 |\n', encoding='utf-8')
                app._clear_projection_cache()
                app.connect().close()
                with app.connect() as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    conn.execute(
                        "INSERT INTO records(child,day,category,subject,title,note,source,attachments,created) "
                        "VALUES('示例甲','2026-12-21','学习进展','数学','独立完成分步应用题','家长备注：状态很好','家长观察','[]','2026-12-21T10:00:00+08:00')"
                    )
                    children = app.profiles(conn)
                    cid = children[0]['id']

                # Verify snapshot() and day_view() match & are strictly 0-DDL
                snap = app.snapshot()
                before_hash = hashlib.sha256(app.DB.read_bytes()).hexdigest()
                dv = app.day_view(cid, snap['today'])
                self.assertEqual(hashlib.sha256(app.DB.read_bytes()).hexdigest(), before_hash)
                self.assertEqual(
                    json.dumps(snap['today_view'][cid]['motivation'], sort_keys=True, ensure_ascii=False),
                    json.dumps(dv['motivation'], sort_keys=True, ensure_ascii=False),
                )

                # Parent GET motivation (0-DDL) & POST save profile
                before = app.motivation_snapshot_for_child(cid)
                self.assertTrue(before['ok'])
                self.assertFalse(before['motivation']['profile']['configured'])

                after = app.save_motivation_profile({
                    'child_id': cid,
                    'curiosity_style': 'story',
                    'sensitivity_care': 'steady',
                    'autonomy_pick': '画画与手工',
                })
                self.assertTrue(after['ok'])
                self.assertTrue(after['motivation']['profile']['configured'])
                self.assertEqual(after['motivation']['profile']['curiosity_style'], 'story')
                self.assertEqual(after['motivation']['profile']['autonomy_pick'], '画画与手工')

                # Child login + checkin + state roundtrip
                ns = SimpleNamespace(**vars(app))
                inv = family_child.parent_action(ns, 'invite', {'child_id': cid})
                self.assertIn('invite', inv)
                secret = 'A' * 43
                with family_child._db(ns) as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    conn.execute(
                        'INSERT INTO child_sessions VALUES (?,?,?)',
                        (family_child._digest(secret), cid, int(dt.datetime.now().timestamp()) + 3600),
                    )
                cstate = family_child._state(ns, secret)
                self.assertEqual(cstate['motivation']['autonomy_pick'], '画画与手工')
                self.assertFalse(cstate['motivation']['focus_first_mode'])

                res = family_child._motivation_checkin(ns, secret, {
                    'kind': 'mood',
                    'mood': 'ready',
                    'request_key': 'child-m-1',
                })
                self.assertTrue(res['ok'])
                self.assertEqual(res['motivation']['checkin']['mood'], 'ready')

                # Parent sees child's mood signal immediately
                pstate = app.motivation_snapshot_for_child(cid)
                self.assertEqual(pstate['motivation']['today_signals']['mood'], 'ready')
                self.assertEqual(pstate['motivation']['today_signals']['mood_label'], '精力不错')
            finally:
                app.ROOT, app.DATA, app.DB = old_root, old_data, old_db
                app._clear_projection_cache()


if __name__ == '__main__':
    unittest.main()

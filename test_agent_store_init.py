"""family_agent.Store 多连接并发初始化：读列与补列在同一写事务内，不因 check-then-ALTER 竞态报 duplicate column。
只用临时虚构库，不连任何来源或模型。"""
import pathlib
import sqlite3
import tempfile
import threading
import unittest

import family_agent

COLUMNS = {'agent_sources': {'unread_count', 'check_request', 'error_code', 'fail_count'},
           'agent_items': {'plan'}, 'agent_jobs': {'retries', 'retry_at'}}


class AgentStoreInitRaceTest(unittest.TestCase):
    def race(self, db, rounds_label):
        connect = lambda: sqlite3.connect(db, timeout=10)
        barrier, errors = threading.Barrier(2), []

        def init():
            try:
                barrier.wait(5)
                family_agent.Store(connect, lambda c=None: [], pathlib.Path(db).parent)
            except Exception as error:  # noqa: BLE001 - the regression is any init failure
                errors.append(repr(error))
        threads = [threading.Thread(target=init) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join(20)
        self.assertEqual(errors, [], rounds_label)
        with sqlite3.connect(db) as c:
            for table, wanted in COLUMNS.items():
                have = {r[1] for r in c.execute('PRAGMA table_info(%s)' % table)}
                self.assertTrue(wanted <= have, (rounds_label, table, wanted - have))

    def test_two_connections_initialize_a_fresh_store_together(self):
        for n in range(25):
            with tempfile.TemporaryDirectory(prefix='synthetic-agent-init-') as root:
                self.race(str(pathlib.Path(root) / 'family.sqlite3'), 'fresh round %d' % n)

    def test_two_connections_upgrade_an_old_store_together_and_keep_rows(self):
        for n in range(10):
            with tempfile.TemporaryDirectory(prefix='synthetic-agent-old-') as root:
                db = str(pathlib.Path(root) / 'family.sqlite3')
                with sqlite3.connect(db) as c:
                    c.execute("CREATE TABLE agent_sources (id TEXT PRIMARY KEY, binding TEXT NOT NULL, cursor TEXT NOT NULL, "
                              "last_attempt TEXT NOT NULL DEFAULT '', last_success TEXT NOT NULL DEFAULT '', "
                              "last_message_time TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', receipt TEXT NOT NULL DEFAULT '')")
                    c.execute("INSERT INTO agent_sources (id,binding,cursor) VALUES ('虚构来源','{}','游标-7')")
                self.race(db, 'old round %d' % n)
                with sqlite3.connect(db) as c:
                    self.assertEqual(c.execute('SELECT cursor,unread_count,error_code,fail_count FROM agent_sources').fetchall(),
                                     [('游标-7', 0, '', 0)])


if __name__ == '__main__':
    unittest.main()

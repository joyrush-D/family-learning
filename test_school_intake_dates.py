"""The intake date reader: what a school message's own words date it by.

Only the phrase layer is pinned here: these are the readings the fixture reconciliation depends on, so a
change to the reader has to keep them (or say why in the test it changes).
"""
import unittest

import family_agenda


class IntakeDateTests(unittest.TestCase):
    SENT = '2026-11-04'   # a Wednesday

    def days(self, text):
        return sorted(str(day) for day in family_agenda.deadlines(text, self.SENT))

    def test_a_relative_day_said_with_a_bring_dates_that_day(self):
        self.assertEqual(self.days('明天带一盒彩笔。'), ['2026-11-05'])

    def test_a_named_weekday_dates_the_next_such_day(self):
        self.assertEqual(self.days('周五交给数学周老师。'), ['2026-11-06'])
        self.assertEqual(self.days('下周一交回执。'), ['2026-11-09'])
        self.assertEqual(self.days('本周五前交。'), ['2026-11-06'])

    def test_tonight_completes_and_only_the_child_s_own_day_is_a_deadline(self):
        # 明早我抽听 is the teacher's check, kept in the words; it does not become the child's due day.
        self.assertEqual(self.days('今晚完成，明早我抽听。'), ['2026-11-04'])

    def test_an_absolute_day_reads_in_the_sending_year_and_its_next(self):
        self.assertEqual(self.days('11月6日交。'), ['2026-11-06'])
        self.assertEqual(self.days('2026年10月9日交。'), ['2026-10-09'])

    def test_a_day_already_past_or_without_a_day_is_not_invented(self):
        self.assertEqual(self.days('10月9日交。'), [])
        self.assertEqual(self.days('月底前交。'), [])

    def test_a_bracket_that_names_another_day_is_left_for_review(self):
        # 明天（11月10日）names a day that is not the sending day's next day. The phrase reader alone would take
        # 11月10日; the intake guard must refuse to restate it and keep the words for the parent to check.
        import family_agent
        self.assertEqual(self.days('明天（11月10日）交。'), ['2026-11-10'])
        self.assertIsNone(family_agent._school_bracket_restated('明天（11月10日）交。', self.SENT))
        self.assertEqual(family_agent._school_bracket_restated('明天（11月5日）交。', self.SENT), '明天交。')


if __name__ == '__main__':
    unittest.main()

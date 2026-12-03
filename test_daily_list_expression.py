#!/usr/bin/env python3
"""Display-only contract for the daily-list body: one requirement reads once (C1-C8).

The product's daily card used to stack a task's body, 提交要求 and 补充要求 on top of each other, repeat the title's
own words in the body, and fold the family's arrangement into the teacher's words. These tests pin the display contract
on fully fictional tasks: labels never read in the body, a clause reads once, a restatement of the title goes, the
title's opening is not repeated, a line the card already reads goes, labelled lines keep their new words, the family's
arrangement reads apart in plan_lines, and no line this display edited keeps a dangling full-width semicolon. Nothing
here writes a store: the same saved action and the same task dict read unchanged after the call.

The comparison is the display's own: _plain (NFKC, case, whitespace, punctuation) equality, continuous substring, or
the same words with only particles (了/着/里/也/都/就/和…) differing. There is no similarity threshold: a word that is
not exactly (or particle-)equal is never a repeat, so 明天/后天, 练习册/练习本, 1号本/2号本 and a title's 第1题 never
swallow a line that adds one.
"""
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import family_agenda
import family_agent


DAY = '2026-11-04'
CHILD = {'id': 'child-display-1', 'name': '小禾'}

# The three fictional tasks from the parent's report, rebuilt from the saved words. The actions are display input only:
# no store and no model is involved in this file.
ENGLISH_TITLE = '英语：完成《每日练习》'
ENGLISH_ACTION = ('完成英语《每日练习》：一、看图选词第1—3题；二、标星单词 under、near 各抄写一遍。不需要录音。'
                  '做完放进英语夹里，明天带来。\n'
                  '提交要求：做完放进英语夹，明天带来。\n'
                  '补充要求：完成英语《每日练习》。\n'
                  '完成后放进英语夹里，明天带到学校。\n'
                  '不用在群里发照片。')
ENGLISH_LINES = ['一、看图选词第1—3题',
                 '二、标星单词 under、near 各抄写一遍。',
                 '不需要录音。',
                 '做完放进英语夹里，明天带来。',
                 # Kept on purpose: 完成后…带到学校 is neither a continuous part of, nor particle-equal to,
                 # 做完…明天带来, so dropping it would delete the words 学校/完成 rather than a pure repetition. This is
                 # exactly the case where a similarity score is not allowed to decide: C2 still reads every identical
                 # clause once, and C3 below shows no line only retells the title.
                 '完成后放进英语夹里，明天带到学校。',
                 '不用在群里发照片。']

MATH_TITLE = '数学：完成《每日练习》第26页第1—3题'
MATH_ACTION = ('完成数学《每日练习》第26页第1—3题；第4题不做。每题写出算式并验算。\n'
               '提交要求：家长签字后周五交给数学周老师')
MATH_LINES = ['第4题不做。', '每题写出算式并验算。', '家长签字后周五交给数学周老师']

CHINESE_TITLE = '语文：朗读《风经过小巷》第2、3自然段'
CHINESE_ACTION = ('朗读《风经过小巷》第2、3自然段。各读两遍，读给家长听。\n'
                  '补充要求：不用录音，也不用上传，明早我抽听。')
CHINESE_LINES = ['各读两遍，读给家长听。', '不用录音，也不用上传，明早我抽听。']
CHINESE_PLAN = '林老师布置的那项朗读，今天18:30我来听，仍按老师说的两遍'

LABELS = ('提交要求', '补充要求', '补充说明', '正文')


def plain(text):
    """The same comparison shape the display uses: NFKC width, case, whitespace and punctuation do not make a word new."""
    import unicodedata
    text = unicodedata.normalize('NFKC', str(text)).lower()
    return ''.join(ch for ch in text if not (ch.isspace() or unicodedata.category(ch).startswith('P')))


class LabelTests(unittest.TestCase):
    """C1: no 提交要求：/补充要求：/补充说明：/正文： tag reads in the body; the colon goes with the tag."""

    def test_each_label_tag_is_left_out_whole_with_its_colon(self):
        for tag in LABELS:
            for mark in ('：', ':'):
                with self.subTest(tag=tag, mark=mark):
                    shown = family_agenda.action_lines('语文：A', tag + mark + '明天早上交练习册。')
                    self.assertEqual(shown, ['明天早上交练习册。'])
                    self.assertFalse(any(line.startswith(tag) for line in shown), shown)
                    self.assertNotIn(tag + mark, ''.join(shown))

    def test_a_label_whose_content_the_body_already_reads_is_dropped_whole(self):
        # 提交要求 repeats 做完放进英语夹里，明天带来, which the card already shows: only the tag word changes.
        shown = family_agenda.action_lines(ENGLISH_TITLE, ENGLISH_ACTION)
        self.assertEqual(shown, ENGLISH_LINES)
        self.assertNotIn('提交要求', ''.join(shown))


class ClauseOnceTests(unittest.TestCase):
    """C2: a clause reads once across lines and inside one line; full-width/half-width and spacing do not hide it."""

    def test_the_same_clause_is_not_read_twice_across_lines(self):
        shown = family_agenda.action_lines('语文：A', '读第3课两遍，家长签字。\n家长签字。')
        self.assertEqual(shown, ['读第3课两遍，家长签字。'])
        self.assertEqual(plain(''.join(shown)).count('家长签字'), 1)

    def test_the_same_clause_is_not_read_twice_inside_one_line_and_keeps_the_full_stop(self):
        shown = family_agenda.action_lines('语文：A', '读第3课，读第3课。')
        self.assertEqual(shown, ['读第3课。'])
        self.assertEqual(plain(''.join(shown)).count('读第3课'), 1)

    def test_a_dropped_middle_clause_keeps_the_remaining_order_and_separator(self):
        self.assertEqual(family_agenda.action_lines('语文：A', '读第3课，读第3课，家长签字。'), ['读第3课，家长签字。'])
        self.assertEqual(''.join(family_agenda.action_lines('语文：A', 'A，A，B。')), 'A，B。')

    def test_spacing_and_punctuation_do_not_make_a_new_clause(self):
        shown = family_agenda.action_lines('语文：A', '家长签字。\n 家长 签字！')
        self.assertEqual(plain(''.join(shown)).count('家长签字'), 1)

    def test_a_shorter_form_of_a_shown_clause_is_a_repeat(self):
        shown = family_agenda.action_lines('语文：A', '做完放进英语夹里，明天带来。\n做完放进英语夹，明天带来。')
        self.assertEqual(shown, ['做完放进英语夹里，明天带来。'])


class RestatementTests(unittest.TestCase):
    """C3: a line the title already says whole is left out, but only when nothing of it is new."""

    def test_a_line_that_only_retells_the_title_is_left_out(self):
        self.assertEqual(family_agenda.action_lines('英语：完成《每日练习》', '完成英语《每日练习》。'), [])
        self.assertEqual(family_agenda.action_lines('英语：完成《每日练习》', '补充要求：完成英语《每日练习》。'), [])

    def test_one_new_word_keeps_the_line_even_when_the_title_says_the_rest(self):
        # 本 is not in the title: this is a different object, not a restatement.
        self.assertEqual(family_agenda.action_lines('英语：完成《每日练习》', '完成英语《每日练习》本。'),
                         ['完成英语《每日练习》本。'])
        # 自然段 says a real word the title's 段 does not: the frozen line stays.
        self.assertEqual(family_agenda.action_lines('语文：朗读《秋天的小院》第2、3段两遍',
                                                   '朗读《秋天的小院》第2、3自然段两遍。'),
                         ['朗读《秋天的小院》第2、3自然段两遍。'])


class TitleOpeningTests(unittest.TestCase):
    """C4: the title's own opening reads once in the title; the rest of the line stays, with its own new words."""

    def test_the_titles_own_opening_gives_way_and_the_new_requirement_stays(self):
        shown = family_agenda.action_lines(MATH_TITLE, '完成数学《每日练习》第26页第1—3题；第4题不做。')
        self.assertEqual(shown, ['第4题不做。'])
        self.assertFalse(any('第26页' in line for line in shown), shown)

    def test_a_title_word_the_line_itself_adds_keeps_the_whole_line(self):
        # 完成 is that line's own word (the title is 数学：练习册第18页第2、4、6题).
        shown = family_agenda.action_lines('数学：练习册第18页第2、4、6题',
                                           '完成练习册第18页第2、4、6题；每题先列式，再写完整计算过程，算完后逐题验算。')
        self.assertEqual(shown, ['完成练习册第18页第2、4、6题；', '每题先列式，再写完整计算过程，算完后逐题验算。'])

    def test_a_new_question_number_is_never_cut_as_a_title_repeat(self):
        # The title says 第1题 only; 第2题 is new, so the opening cannot give way (RED counter-example).
        self.assertEqual(family_agenda.action_lines('数学：完成第20页第1题', '完成第20页第1、2题'),
                         ['完成第20页第1、2题'])

    def test_a_swapped_page_and_question_number_is_not_a_title_repeat(self):
        self.assertEqual(family_agenda.action_lines('语文：完成练习册第2页第3题', '完成练习册第3页第2题'),
                         ['完成练习册第3页第2题'])


class SameContentTests(unittest.TestCase):
    """C5: a line identical to a shown line, or different only by particles, goes; near-but-different words stay."""

    def test_an_identical_later_line_is_dropped(self):
        self.assertEqual(family_agenda.action_lines('语文：A', '读第3课两遍，家长签字。\n读第3课两遍，家长签字！'),
                         ['读第3课两遍，家长签字。'])

    def test_a_line_differing_only_by_particles_is_the_same_clause(self):
        # 里 is a particle: 做完放进英语夹 and 做完放进英语夹里 are the same words.
        self.assertEqual(family_agenda.action_lines('语文：A', '做完放进英语夹里，明天带来。\n做完放进英语夹，明天带来。'),
                         ['做完放进英语夹里，明天带来。'])

    def test_near_but_different_words_are_never_swallowed(self):
        cases = [('明天交练习册。\n明天不交练习册。', ['明天交练习册。', '明天不交练习册。']),
                 ('今天交练习册。\n明天交练习册。', ['今天交练习册。', '明天交练习册。']),
                 ('带上练习册。\n带上练习本。', ['带上练习册。', '带上练习本。']),
                 ('不用明天交。\n不用后天交。', ['不用明天交。', '不用后天交。']),
                 ('1号本写。\n2号本写。', ['1号本写。', '2号本写。'])]
        for action, expected in cases:
            with self.subTest(action=action):
                self.assertEqual(family_agenda.action_lines('英语：完成《每日练习》', action), expected)

    def test_the_english_completion_line_stays_because_it_is_not_the_same_words(self):
        self.assertIn('完成后放进英语夹里，明天带到学校。', family_agenda.action_lines(ENGLISH_TITLE, ENGLISH_ACTION))


class NewInformationTests(unittest.TestCase):
    """C6: a labelled line's new clauses stay; only the clauses the card already reads are left out."""

    def test_a_labels_new_requirement_is_kept_without_its_label(self):
        shown = family_agenda.action_lines(MATH_TITLE, MATH_ACTION)
        self.assertFalse(any(line.startswith('提交要求') for line in shown), shown)
        self.assertTrue(any('交给数学周老师' in line for line in shown), shown)

    def test_a_labelled_extension_folds_into_the_shown_line_once(self):
        # The frozen card from test_child_study_ui.cjs, unchanged: 明天早上交练习册 extends 明天早上交.
        shown = family_agenda.action_lines('语文：完成《星芽阅读练习册》第28页第1、2题',
                                           '完成《星芽阅读练习册》第28页第1、2题。\n答案写在练习册上。\n今晚完成，明天早上交。\n'
                                           '提交要求：明天早上交练习册。')
        self.assertEqual(shown, ['答案写在练习册上。', '今晚完成，明天早上交练习册。'])
        self.assertEqual(''.join(shown).count('明天早上交'), 1)

    def test_a_label_that_does_not_extend_the_last_clause_becomes_its_own_line_not_a_scramble(self):
        # RED counter-example: folding this into the first sentence produced a sentence that is not a continuous part
        # of the saved words (明天交练习册和卷子，然后读课文。). It must instead read as its own line after the saved one.
        shown = family_agenda.action_lines('语文：A', '明天交练习册，然后读课文。\n提交要求：明天交练习册和卷子。')
        self.assertEqual(shown, ['明天交练习册，然后读课文。', '明天交练习册和卷子。'])
        self.assertIn(''.join(shown), '明天交练习册，然后读课文。明天交练习册和卷子。')


class GoldenTaskTests(unittest.TestCase):
    """The three fictional tasks from the parent's report, in their fixed display form (C1-C8 together)."""

    def test_english_card_reads_once(self):
        shown = family_agenda.action_lines(ENGLISH_TITLE, ENGLISH_ACTION)
        self.assertEqual(shown, ENGLISH_LINES)
        self.assertFalse(any(line.startswith(label) for line in shown for label in LABELS), shown)
        self.assertFalse(any('每日练习' in line for line in shown), shown)

    def test_math_card_reads_once_and_keeps_the_new_handback(self):
        self.assertEqual(family_agenda.action_lines(MATH_TITLE, MATH_ACTION), MATH_LINES)

    def test_chinese_body_reads_once(self):
        self.assertEqual(family_agenda.action_lines(CHINESE_TITLE, CHINESE_ACTION), CHINESE_LINES)


class PlanLineTests(unittest.TestCase):
    """C7: the family's arrangement reads apart in plan_lines; lines keeps only the teacher's words."""

    def _row(self, task, item):
        view = family_agenda.day_view([item], [task], [], CHILD, DAY, DAY, 'wrong')
        return view['groups'][0]['items'][0], view

    def _task_and_item(self, focus='next', scheduled=True):
        task = {'id': 'task-display-1', 'child': CHILD['name'], 'title': CHINESE_TITLE, 'action': CHINESE_ACTION,
                'action_lines': family_agenda.action_lines(CHINESE_TITLE, CHINESE_ACTION),
                'focus': {'next_action': CHINESE_PLAN} if focus == 'next' else None,
                'source': 'school', 'school_origin': True, 'progress': None}
        agenda = {'due_on': DAY, 'due_kind': 'deadline', 'category': 'homework'}
        if scheduled:
            agenda['scheduled_on'] = DAY
        item = {'id': 'item-display-1', 'kind': 'task', 'task_id': task['id'], 'title': CHINESE_TITLE,
                'child_ids': [CHILD['id']], 'agenda': agenda, 'closed': False, 'status': '待跟进'}
        return task, item, agenda

    def test_the_family_arrangement_reads_apart_from_the_teachers_words(self):
        task, item, _ = self._task_and_item()
        before = copy.deepcopy(task)
        row, _ = self._row(task, item)
        self.assertEqual(row['lines'], CHINESE_LINES)
        self.assertEqual(row['plan_lines'], [CHINESE_PLAN])
        self.assertFalse(any('家庭安排' in line for line in row['lines']), row['lines'])
        self.assertFalse(any('家庭安排' in line for line in row['plan_lines']), row['plan_lines'])
        self.assertEqual(task, before, 'display only: the task is not rewritten')

    def test_the_family_text_is_truly_removed_from_lines_not_copied(self):
        task, item, _ = self._task_and_item()
        row, _ = self._row(task, item)
        self.assertEqual(len(row['lines']), len(CHINESE_LINES))
        self.assertNotIn(CHINESE_PLAN, row['lines'])

    def test_plan_lines_defaults_to_empty_and_keeps_every_other_row_key(self):
        task, item, _ = self._task_and_item(focus=None)
        row, _ = self._row(task, item)
        self.assertEqual(row['plan_lines'], [])
        self.assertEqual(row['lines'], CHINESE_LINES)
        for key in ('id', 'kind', 'task_id', 'title', 'subject', 'category', 'status', 'closed', 'pending_review',
                    'origin', 'origin_label', 'lines', 'complete_words', 'facts', 'today', 'when',
                    'publications', 'published_at', 'publisher', 'progress', 'records', 'wrong'):
            self.assertIn(key, row)
        # A conditional key stays conditional: no school_material on this item, so no material key and no version key.
        self.assertNotIn('material', row)
        self.assertNotIn('version', row)

    def test_a_version_latest_family_line_is_still_read_as_a_plan(self):
        task, item, _ = self._task_and_item(focus=None)
        item = dict(item, version={'state': 'latest', 'title': CHINESE_TITLE,
                                   'lines': ['家庭安排（计划 ' + DAY + '）：家长自己的安排']})
        row, _ = self._row(task, item)
        self.assertEqual(row['plan_lines'], ['家长自己的安排'])
        self.assertEqual(row['lines'], [])


class FollowUpTests(unittest.TestCase):
    """C9: a later notice's whole original reads apart in follow_ups; a bare line with no label stays in lines.

    The merge labels update/append/cancel originals; a same-fold original is stored bare. The display separates only the
    labelled ones, because a bare line can as well be a new requirement (不用在群里发照片) as a restatement. That choice is
    pinned here so a later cleanup cannot quietly move every same-fold line out of the card.
    """

    BASE = '完成练习册第3页第2题。\n每题写出算式并验算。\n不用在群里发照片。'
    LATER = ('\n后到更正原文（2026-11-04 16:00）：第4题不做。'
             '\n后到补充原文（2026-11-04 17:00）：周五交给数学周老师。'
             '\n取消依据（2026-11-04 18:00）：原订美术课带落叶事项取消。'
             '\n后到原文（更正/取消依据，不进本事项日期判断）：2026-11-04 16:00（message:qa:x）「原第1—4题」')

    def _row(self, task, item):
        view = family_agenda.day_view([item], [task], [], CHILD, DAY, DAY, 'wrong')
        return view['groups'][0]['items'][0]

    def _task_and_item(self, action, focus='next', version=None):
        title = '数学：完成练习册第3页第2题'
        task = {'id': 'task-follow-1', 'child': CHILD['name'], 'title': title, 'action': action,
                'focus': {'next_action': CHINESE_PLAN} if focus == 'next' else None,
                'source': 'school', 'school_origin': True, 'progress': None}
        agenda = {'due_on': DAY, 'due_kind': 'deadline', 'category': 'homework', 'scheduled_on': DAY}
        item = {'id': 'item-follow-1', 'kind': 'task', 'task_id': task['id'], 'title': title,
                'child_ids': [CHILD['id']], 'agenda': agenda, 'closed': False, 'status': '待跟进'}
        if version is not None:
            item['version'] = version
        return task, item

    def test_the_four_labelled_later_notices_read_apart_from_the_requirements(self):
        task, item = self._task_and_item(self.BASE + self.LATER)
        before = copy.deepcopy(task)
        row = self._row(task, item)
        self.assertEqual(row['lines'], self.BASE.splitlines())
        self.assertEqual(row['follow_ups'], [
            {'label': '更正', 'time': '2026-11-04 16:00', 'text': '第4题不做。'},
            {'label': '提醒', 'time': '2026-11-04 16:00', 'text': '（message:qa:x）「原第1—4题」'},
            {'label': '补充', 'time': '2026-11-04 17:00', 'text': '周五交给数学周老师。'},
            {'label': '取消', 'time': '2026-11-04 18:00', 'text': '原订美术课带落叶事项取消。'},
        ])
        self.assertEqual(task, before, 'display only: the task and its saved action are not rewritten')

    def test_a_bare_same_fold_line_without_a_label_stays_in_lines(self):
        task, item = self._task_and_item(self.BASE + '\n朗读仍是《风经过小巷》第2、3自然段各两遍。\n今天18:30由家长听读。')
        row = self._row(task, item)
        self.assertEqual(row['follow_ups'], [])
        self.assertIn('朗读仍是《风经过小巷》第2、3自然段各两遍。', row['lines'])
        self.assertIn('今天18:30由家长听读。', row['lines'])

    def test_a_prior_reminder_reads_before_the_later_correction_and_keeps_its_label(self):
        later = ('\n后到更正原文（2026-11-04 17:00）：只做第1—3题。'
                 '\n先前提醒（2026-11-04 16:00）：再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字。')
        task, item = self._task_and_item(self.BASE + later)
        row = self._row(task, item)
        self.assertEqual([f['label'] for f in row['follow_ups']], ['先前提醒', '更正'])
        self.assertEqual([f['time'] for f in row['follow_ups']], ['2026-11-04 16:00', '2026-11-04 17:00'])
        self.assertEqual(row['follow_ups'][0]['text'],
                         '再提醒今天那份数学《每日练习》：第26页1—4题，今晚做、签字。')

    def test_multi_line_originals_are_kept_whole_in_arrival_order_at_the_same_time(self):
        later = ('\n后到补充原文（2026-11-04 17:00）：交回时间不变。'
                 '\n后到补充原文（2026-11-04 17:00）：周五仍交给数学周老师。'
                 '\n后到更正原文（2026-11-04 16:00）：第4题不做。')
        task, item = self._task_and_item(self.BASE + later)
        row = self._row(task, item)
        self.assertEqual([f['text'] for f in row['follow_ups']],
                         ['第4题不做。', '交回时间不变。', '周五仍交给数学周老师。'])
        self.assertEqual([f['time'] for f in row['follow_ups']],
                         ['2026-11-04 16:00', '2026-11-04 17:00', '2026-11-04 17:00'])

    def test_no_follow_up_payload_reads_unchanged_and_keeps_the_row_keys(self):
        task, item = self._task_and_item(self.BASE, focus=None)
        row = self._row(task, item)
        self.assertEqual(row['follow_ups'], [])
        self.assertEqual(row['plan_lines'], [])
        self.assertEqual(row['lines'], self.BASE.splitlines())
        self.assertIn('follow_ups', row)
        self.assertEqual(set(row['follow_ups']), set())

    def test_plan_lines_and_follow_ups_read_side_by_side(self):
        task, item = self._task_and_item(self.BASE + self.LATER)
        row = self._row(task, item)
        self.assertEqual(row['plan_lines'], [CHINESE_PLAN])
        self.assertEqual(len(row['follow_ups']), 4)
        self.assertFalse(any('家庭安排' in line for line in row['lines']), row['lines'])

    def test_a_version_latest_follow_up_is_read_as_a_notice(self):
        task, item = self._task_and_item(self.BASE, focus=None,
                                         version={'state': 'latest', 'title': '数学：完成练习册第3页第2题',
                                                  'lines': ['家庭安排（计划 ' + DAY + '）：家长自己的安排',
                                                            '后到更正原文（2026-11-04 16:00）：第4题不做。']})
        row = self._row(task, item)
        self.assertEqual(row['lines'], [])
        self.assertEqual(row['plan_lines'], ['家长自己的安排'])
        self.assertEqual(row['follow_ups'], [{'label': '更正', 'time': '2026-11-04 16:00', 'text': '第4题不做。'}])


class CompoundRestatementTests(unittest.TestCase):
    """C9b: a line that joins two already-shown requirements with 后/，/； reads once; no similarity, only exact pieces.

    Each piece must read earlier; a digit or negation of its own must also read earlier; and at least two lines stay,
    so a two-line card is never emptied. A compound line with one new piece stays whole instead of being split into a
    fragment (带跳绳，穿运动鞋 keeps 穿运动鞋 and the sentence it was written in)."""

    TITLE = '数学：完成练习册第3页第2题'

    def test_a_line_combining_two_shown_requirements_is_left_out(self):
        shown = family_agenda.action_lines(
            self.TITLE, '完成练习册第3页第2题。\n请家长签字。\n周五交给数学老师。\n家长签字后周五交给数学老师。')
        self.assertEqual(shown, ['请家长签字。', '周五交给数学老师。'])

    def test_a_different_number_keeps_both_lines(self):
        shown = family_agenda.action_lines('语文：A', '交作业到1号本。\n交作业到2号本。')
        self.assertEqual(shown, ['交作业到1号本。', '交作业到2号本。'])

    def test_a_negation_of_its_own_keeps_both_lines(self):
        shown = family_agenda.action_lines('语文：A', '明天交练习册。\n明天不交练习册。')
        self.assertEqual(shown, ['明天交练习册。', '明天不交练习册。'])

    def test_a_compound_line_with_one_new_piece_keeps_its_whole_sentence(self):
        shown = family_agenda.action_lines('语文：A', '带跳绳。\n带跳绳，穿运动鞋。')
        self.assertEqual(shown, ['带跳绳。', '带跳绳，穿运动鞋。'])

    def test_at_least_two_lines_remain(self):
        shown = family_agenda.action_lines('语文：A', '请家长签字，周五交给数学老师。\n家长签字后周五交给数学老师。')
        self.assertEqual(shown, ['请家长签字，周五交给数学老师。', '家长签字后周五交给数学老师。'])


class PunctuationTests(unittest.TestCase):
    """C8: a line this display edited never keeps a dangling full-width semicolon; lines stay whole short phrases."""

    def test_no_edited_line_starts_or_ends_on_a_full_width_semicolon(self):
        for title, action in ((ENGLISH_TITLE, ENGLISH_ACTION), (MATH_TITLE, MATH_ACTION), (CHINESE_TITLE, CHINESE_ACTION)):
            with self.subTest(title=title):
                shown = family_agenda.action_lines(title, action)
                self.assertTrue(all(line.strip() for line in shown), shown)
                self.assertFalse([line for line in shown if line.startswith('；') or line.endswith('；')], shown)

    def test_the_english_first_step_keeps_no_dangling_semicolon(self):
        shown = family_agenda.action_lines(ENGLISH_TITLE, ENGLISH_ACTION)
        self.assertEqual(shown[0], '一、看图选词第1—3题')
        self.assertFalse(shown[0].endswith('；'))


class FoldSemanticsTests(unittest.TestCase):
    """C2/C5: only particles fold; an adverb that adds a step (再/也/还/都/就) never disappears as a repeat."""

    def test_an_incremental_adverb_keeps_its_own_line(self):
        for action, second in (('读一遍。\n再读一遍。', '再读一遍。'),
                               ('语文要交。\n语文也要交。', '语文也要交。'),
                               ('明天带练习册。\n明天再带练习册。', '明天再带练习册。'),
                               ('明天不带练习册。\n明天不再带练习册。', '明天不再带练习册。')):
            with self.subTest(action=action):
                shown = family_agenda.action_lines('语文：A', action)
                self.assertIn(second, shown)

    def test_fold_still_joins_a_true_particle_only_repeat(self):
        shown = family_agenda.action_lines('语文：A', '做完放进英语夹里，明天带来。\n做完放进英语夹，明天带来。')
        self.assertEqual(shown, ['做完放进英语夹里，明天带来。'])


class TitleNumberGuardTests(unittest.TestCase):
    """C3: a title range and a saved single number never flatten into one another."""

    def test_a_saved_single_item_is_not_covered_by_the_title_range(self):
        self.assertEqual(family_agenda.action_lines('数学：完成第1—3题', '完成第13题'), ['完成第13题'])
        self.assertEqual(family_agenda.action_lines('语文：朗读第1、2段', '朗读第12段'), ['朗读第12段'])

    def test_a_title_that_really_covers_the_line_still_reads_once(self):
        self.assertEqual(family_agenda.action_lines('英语：完成《每日练习》', '完成英语《每日练习》。'), [])


class WorkKindTests(unittest.TestCase):
    """Build 320: each card names what kind of work it asks for, so the app requests the right evidence.

    The judgement is display-only and first-match-wins in the product's order; a negated keyword (不用朗读) is not a
    request, and 做题 stays the fallback rather than the label for every card. The three real-snapshot rows pin the
    shapes the app already renders.
    """

    REAL_ENGLISH_TITLE = '英语：完成《每日练习》并放入英语夹'
    REAL_ENGLISH_LINES = ['英语《每日练习》见今天这份附件，今晚完成，做完放进英语夹里，明天带来。',
                          '一、看图选词第1—3题。', '二、标星单词 under、near 各抄写一遍。', '不需要录音。']
    REAL_MATH_TITLE = '数学：完成《每日练习》第26页第1—3题'
    REAL_MATH_LINES = ['第4题不做。', '每题写出算式并验算。', '请家长签字。', '周五交给数学老师。']
    REAL_CHINESE_TITLE = '朗读《风经过小巷》第2、3自然段'
    REAL_CHINESE_LINES = ['今晚朗读《风经过小巷》第2、3自然段，各读两遍，读给家长听；',
                          '不用录音，也不用上传，明早我抽听']

    def _work(self, title, lines=None, subject=''):
        return family_agenda.work_kind(title, lines or [], subject)

    def test_the_reading_card_asks_for_a_parent_confirmation(self):
        work = self._work('朗读《风经过小巷》第2、3自然段')
        self.assertEqual(work, {'kind': 'read_aloud', 'label': '朗读', 'evidence': 'confirm', 'need_photo': False})

    def test_following_the_teacher_aloud_is_read_aloud(self):
        self.assertEqual(self._work('英语：跟读Unit 7第3—10个单词')['kind'], 'read_aloud')

    def test_a_recognition_card_is_practice_not_reading(self):
        self.assertEqual(self._work('语文：完成《识字小卡》练习')['kind'], 'practice')

    def test_a_page_of_items_is_practice(self):
        self.assertEqual(self._work('数学：完成练习册第12页第2至4题')['kind'], 'practice')

    def test_handing_in_a_receipt_asks_for_a_photo(self):
        self.assertEqual(self._work('交回《出游回执》'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'photo', 'need_photo': True})

    def test_bringing_things_to_school_needs_only_a_confirmation(self):
        # Photo is for a physical thing to hand back/sign; bringing crayons or a rope is a spoken confirmation.
        self.assertEqual(self._work('明天带彩笔'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'confirm', 'need_photo': False})
        self.assertEqual(self._work('明天带跳绳'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'confirm', 'need_photo': False})

    def test_bringing_a_dictation_notebook_is_an_errand_not_dictation(self):
        self.assertEqual(self._work('明天带听写本'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'confirm', 'need_photo': False})

    def test_handing_a_receipt_back_still_needs_a_photo(self):
        self.assertEqual(self._work('明天交回回执'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'photo', 'need_photo': True})

    def test_a_booking_notice_asking_to_understand_is_only_logged(self):
        self.assertEqual(self._work('咨询报名须知'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'log', 'need_photo': False})

    def test_dictation_asks_for_a_photo(self):
        self.assertEqual(self._work('听写第3课单词')['kind'], 'dictation')
        self.assertTrue(self._work('听写第3课单词')['need_photo'])

    def test_a_negated_reading_does_not_make_the_card_reading(self):
        self.assertEqual(self._work('语文：不用朗读，只要抄写两遍')['kind'], 'practice')

    def test_a_negated_signature_is_not_a_photo_request(self):
        work = self._work('明天把表带来，不用签字')
        self.assertEqual(work['kind'], 'errand')
        self.assertFalse(work['need_photo'])

    def test_a_chat_with_a_parent_is_not_learnable_work(self):
        self.assertEqual(self._work('和妈妈聊今天的事'),
                         {'kind': 'other', 'label': '其他', 'evidence': 'confirm', 'need_photo': False})

    def test_checking_answers_comes_before_practice(self):
        out = self._work('数学：完成第3页后对照答案批改', ['每题写出算式。'])
        self.assertEqual(out['kind'], 'check')
        self.assertTrue(out['need_photo'])

    def test_a_handmade_poster_is_craft(self):
        self.assertEqual(self._work('美术：做一张秋天手抄报')['kind'], 'craft')

    def test_reading_a_book_asks_for_a_log(self):
        self.assertEqual(self._work('阅读《城南旧事》', ['读完写两句摘抄']),
                         {'kind': 'reading', 'label': '阅读', 'evidence': 'log', 'need_photo': False})

    def test_reciting_is_read_aloud_and_never_a_photo(self):
        out = self._work('语文：背诵《静夜思》')
        self.assertEqual((out['kind'], out['evidence'], out['need_photo']), ('read_aloud', 'confirm', False))

    def test_the_title_and_the_lines_are_judged_together(self):
        self.assertEqual(self._work('数学：完成《每日练习》', ['第3页第1—4题。'])['kind'], 'practice')

    def test_a_result_has_exactly_the_four_contract_keys(self):
        work = self._work('和妈妈聊今天的事')
        self.assertEqual(set(work), {'kind', 'label', 'evidence', 'need_photo'})

    def test_a_technology_festival_entry_is_an_errand_not_craft(self):
        # Real title/lines: 作品征集报名 is paperwork, and the line says 填写/发送 — not a handmade object.
        work = self._work('科学：南山区第28届科技节作品征集报名（9月29日截止）',
                          ['填写科技节作品征集模版，于9月29日20:00前发送至本班科…'])
        self.assertEqual(work, {'kind': 'errand', 'label': '事务', 'evidence': 'confirm', 'need_photo': False})

    def test_reading_a_course_selection_notice_is_an_errand_not_reading(self):
        # Real title/lines: 选课 + 仔细阅读《选课通知》 tells the parent how to operate, it is not a reading task.
        work = self._work('综合：学校精品课选课',
                          ['9月13日9:00—22:00，仔细阅读《荔林小学家长选课通…'])
        self.assertEqual(work, {'kind': 'errand', 'label': '事务', 'evidence': 'confirm', 'need_photo': False})

    def test_filling_a_questionnaire_is_an_errand_without_a_photo(self):
        self.assertEqual(self._work('填报南山区心理健康讲座选题问卷'),
                         {'kind': 'errand', 'label': '事务', 'evidence': 'confirm', 'need_photo': False})

    def test_making_a_pinwheel_is_still_craft(self):
        self.assertEqual(self._work('手工：制作纸风车')['kind'], 'craft')

    def test_reading_a_story_book_is_still_reading(self):
        self.assertEqual(self._work('阅读《小王子》第3章')['kind'], 'reading')

    def _real_row(self, title, lines):
        task = {'id': 'task-work-1', 'child': CHILD['name'], 'title': title, 'action': '\n'.join(lines),
                'action_lines': list(lines), 'focus': None, 'source': 'school', 'school_origin': True,
                'progress': None}
        agenda = {'due_on': DAY, 'due_kind': 'deadline', 'category': 'homework', 'scheduled_on': DAY}
        item = {'id': 'item-work-1', 'kind': 'task', 'task_id': task['id'], 'title': title,
                'child_ids': [CHILD['id']], 'agenda': agenda, 'closed': False, 'status': '待跟进'}
        view = family_agenda.day_view([item], [task], [], CHILD, DAY, DAY, 'wrong')
        return view['groups'][0]['items'][0]

    def test_the_real_english_card_is_practice(self):
        row = self._real_row(self.REAL_ENGLISH_TITLE, self.REAL_ENGLISH_LINES)
        self.assertIn('work', row)
        self.assertEqual(row['work']['kind'], 'practice')

    def test_the_real_math_card_is_practice(self):
        row = self._real_row(self.REAL_MATH_TITLE, self.REAL_MATH_LINES)
        self.assertIn('work', row)
        self.assertEqual(row['work']['kind'], 'practice')

    def test_the_real_reading_card_is_read_aloud(self):
        row = self._real_row(self.REAL_CHINESE_TITLE, self.REAL_CHINESE_LINES)
        self.assertIn('work', row)
        self.assertEqual(row['work']['kind'], 'read_aloud')


class ReviewerCheckupTests(unittest.TestCase):
    """reviewer-A: the 34-row adversarial table from work/reviewer-evidence/checkup-audit/report.md.

    The table is copied verbatim (title/lines -> expected kind/evidence) so a regression in any row fails here."""

    # (title, lines, kind, evidence)
    TABLE = [
        ('数学：完成练习册第12页第1—3题', ['每题写出算式。家长签字。'], 'practice', 'photo'),
        ('语文：朗读课文三遍，读给家长听', [], 'read_aloud', 'confirm'),
        ('英语：背诵Unit 4单词', [], 'read_aloud', 'confirm'),
        ('明天带跳绳', [], 'errand', 'confirm'),
        ('交回回执', [], 'errand', 'photo'),
        ('家长签字', [], 'errand', 'photo'),
        ('听写本要带', [], 'errand', 'confirm'),
        ('手抄报交回', [], 'craft', 'photo'),
        ('网上问卷', [], 'errand', 'confirm'),
        ('背诵课文', [], 'read_aloud', 'confirm'),
        ('数学：完成口算第8页', [], 'practice', 'photo'),
        ('英语：跟读Unit 2三遍', [], 'read_aloud', 'confirm'),
        ('科学：准备实验材料', [], 'errand', 'confirm'),
        ('数学：订正试卷', [], 'practice', 'photo'),
        ('数学：完成第3页第2题', [], 'practice', 'photo'),
        ('明天交回《成长手册》', [], 'errand', 'photo'),
        ('数学：不用朗读，只要抄写两遍', [], 'practice', 'photo'),
        ('今天作业：听写第3课词语，家长签字', [], 'dictation', 'photo'),
        ('带一张一寸证件照交回', [], 'errand', 'photo'),
        ('数学：核对答案，把错题订正', [], 'check', 'photo'),
        ('英语：完成《每日练习》看图选词第1—3题', [], 'practice', 'photo'),
        ('数学：计算小卡第4页1—6题，直接写得数', [], 'practice', 'photo'),
        ('语文：读给家长听，家长签字', [], 'read_aloud', 'confirm'),
        ('美术：明天带一盒彩笔', [], 'errand', 'confirm'),
        ('美术：带两片落叶', [], 'errand', 'confirm'),
        ('美术：收集两片落叶带到学校', [], 'errand', 'confirm'),
        ('音乐：练习竖笛15分钟', [], 'other', 'confirm'),
        ('体育：练习跳绳100个', [], 'other', 'confirm'),
        ('数学', ['完成练习册第12页第1—3题。家长签字。'], 'practice', 'photo'),
        ('数学作业', ['完成第12页1—3题。家长签字。'], 'practice', 'photo'),
        ('明天把作品带来', [], 'craft', 'photo'),
        ('明天交作品', [], 'craft', 'photo'),  # Lead ruling: a craft object handed in is craft, not errand.
        ('语文：读《小王子》第1—2章', [], 'reading', 'log'),
        ('观看视频并打卡', [], 'errand', 'confirm'),
    ]

    def test_the_checkup_audit_table_matches_row_by_row(self):
        self.assertEqual(len(self.TABLE), 34)
        for index, (title, lines, kind, evidence) in enumerate(self.TABLE, 1):
            with self.subTest(row=index, title=title):
                work = family_agenda.work_kind(title, list(lines))
                self.assertEqual((work['kind'], work['evidence']), (kind, evidence))
                self.assertEqual(work['need_photo'], evidence == 'photo')

    def test_must_fix_sentences_from_the_audit(self):
        # The four blockers called out by name: 美术/带物, 练习跳绳/竖笛, silent-title practice, 作品/书名号.
        self.assertEqual(family_agenda.work_kind('美术：明天带一盒彩笔', [])['kind'], 'errand')
        self.assertEqual(family_agenda.work_kind('美术：带两片落叶', [])['evidence'], 'confirm')
        self.assertEqual(family_agenda.work_kind('体育：练习跳绳100个', []),
                         {'kind': 'other', 'label': '其他', 'evidence': 'confirm', 'need_photo': False})
        self.assertEqual(family_agenda.work_kind('数学', ['完成练习册第12页第1—3题。家长签字。'])['kind'], 'practice')
        self.assertEqual(family_agenda.work_kind('明天交作品', [])['kind'], 'craft')
        self.assertEqual(family_agenda.work_kind('语文：读《小王子》第1—2章', [])['kind'], 'reading')

    def test_a_known_learning_task_is_not_redefined_by_its_hand_in_step(self):
        # Wholly fictional: a homework item whose last lines are 家长签字 and 交给课代表 stays generic 作业, not 事务/拍照回执.
        lines = ['今晚完成《植物观察日记》。', '选择家中的一盆植物。', '用直尺测量一片叶子的长度。', '画出观察到的叶片。',
                 '正文不少于150字。', '请家长检查记录本后签字。', '明天早上由孩子交给语文课代表。']
        generic = {'kind': 'other', 'label': '作业', 'evidence': 'confirm', 'need_photo': False}
        self.assertEqual(family_agenda.work_kind('语文：完成《植物观察日记》', lines, '语文', True), generic)
        self.assertEqual(family_agenda.work_kind('数学：完成学案', ['家长签字。'], '数学', True), generic)
        # A real request for a photo is kept; a form word keeps the administrative errand even in a homework item.
        self.assertEqual(family_agenda.work_kind('语文：观察日记', lines + ['拍照上传到班级群。'], '语文', True)['need_photo'], True)
        self.assertEqual(family_agenda.work_kind('语文：完成日记', ['填写回执，明天交给班主任。'], '语文', True)['kind'], 'errand')
        # A named work type still wins, and an item not saved as homework (parent chose 事务) keeps the old route.
        self.assertEqual(family_agenda.work_kind('数学', ['完成练习册第12页。家长签字。'], '数学', True)['kind'], 'practice')
        self.assertEqual(family_agenda.work_kind('语文：完成《植物观察日记》', lines, '语文')['kind'], 'errand')
        admin = family_agenda.work_kind('交《秋季校园开放日回执》', ['《秋季校园开放日回执》今晚请家长签字。', '明天早上让孩子交给班主任。'], '', False)
        self.assertEqual(admin, {'kind': 'errand', 'label': '事务', 'evidence': 'photo', 'need_photo': True})
        self.assertEqual(family_agenda.work_kind('交《秋季校园开放日回执》', ['明天早上让孩子交给班主任。'], '', True)['kind'], 'errand')
        self.assertEqual(family_agenda.capture_category('语文：完成《植物观察日记》', '\n'.join(lines)), 'homework')

    def test_a_learning_task_asks_a_photo_only_by_its_own_positive_photo_clause(self):
        # Wholly fictional: each clause of the source's own words keeps its own polarity and object; the lines stay as written.
        generic = {'kind': 'other', 'label': '作业', 'evidence': 'confirm', 'need_photo': False}
        photo = {'kind': 'other', 'label': '作业', 'evidence': 'photo', 'need_photo': True}
        lines = ['记录测量结果并画图。', '不用拍照，完成后交给老师。']
        self.assertEqual(family_agenda.work_kind('完成观察记录', lines, '', True), generic)
        self.assertEqual(lines, ['记录测量结果并画图。', '不用拍照，完成后交给老师。'])
        work = lambda *rest: family_agenda.work_kind('完成观察记录', ['记录测量结果并画图。', *rest], '', True)
        # A negated photo or a negated photo upload asks none, whatever the negation's place or the step it shares.
        self.assertEqual(work('不需要上传作答照片，明天交给老师。'), generic)
        self.assertEqual(work('照片不用发到班级群，完成后交给老师。'), generic)
        self.assertEqual(work('不用准备照片，完成后交给老师。'), generic)
        # An explicit photo asks one, and a separate later positive photo clause still counts beside a negated one.
        self.assertEqual(work('拍照上传作答照片，明天交给老师。'), photo)
        self.assertEqual(work('草稿不用拍照。', '完成后拍照上传到班级群，再交给老师。'), photo)
        # An upload of a recording or a video, or of nothing named, is no photo.
        self.assertEqual(work('用录音讲一讲测量过程并上传，完成后交给老师。'), generic)
        self.assertEqual(work('拍下测量过程的视频上传到班级群，再交给老师。'), generic)
        self.assertEqual(work('完成后上传到班级群，再交给老师。'), generic)

    def test_the_five_snapshot_cards_are_unchanged(self):
        cards = [
            ('英语：完成《每日练习》并明天带回', ['一、看图选词第1—3题', '二、标星单词 under、near 各抄写一遍。'], 'practice', 'photo'),
            ('数学：完成《每日练习》第26页第1—3题', ['第4题不做。', '每题写出算式并验算。'], 'practice', 'photo'),
            ('朗读《风经过小巷》第2、3自然段', ['各读两遍，读给家长听。'], 'read_aloud', 'confirm'),
            ('语文：完成《识字小卡》练习', ['完成识字小卡。'], 'practice', 'photo'),
            ('综合事务：交回《出游回执》', ['明天交回回执。'], 'errand', 'photo'),
        ]
        for title, lines, kind, evidence in cards:
            with self.subTest(title=title):
                work = family_agenda.work_kind(title, lines)
                self.assertEqual((work['kind'], work['evidence']), (kind, evidence))


class ReviewerFollowupTests(unittest.TestCase):
    """Build 323: three non-blocking regex tightenings from the reviewer's A-class recheck."""

    def test_watching_a_cartoon_is_not_craft(self):
        # 裸「画」只在作品语境才算：看动画片 / 动画 / 漫画 不是手工。
        self.assertEqual(family_agenda.work_kind('看动画片', []),
                         {'kind': 'other', 'label': '其他', 'evidence': 'confirm', 'need_photo': False})

    def test_reading_page_three_is_not_practice(self):
        # 裸「页」只在做题语境才算：读/看/翻第N页不是做题。
        for line in ('读第3页', '看第3页', '翻第3页'):
            with self.subTest(line=line):
                self.assertEqual(family_agenda.work_kind(line, [])['kind'], 'other')

    def test_correcting_wrong_answers_is_practice(self):
        self.assertEqual(family_agenda.work_kind('数学：订正错题', []),
                         {'kind': 'practice', 'label': '做题', 'evidence': 'photo', 'need_photo': True})

    def test_a_finished_correction_is_not_a_new_practice_task(self):
        # 「已订正完成」是状态，不是类型，保持 other/confirm。
        self.assertEqual(family_agenda.work_kind('数学：已订正完成', [])['kind'], 'other')



class PendingTierTests(unittest.TestCase):
    """Only a confirm-tier pending school row reads as a card; hold/ref/expired stay off the list and out of its counts.

    The store is a throwaway sqlite file. The tier comes from family_agent.school_tier when it lands; this test pins the
    same-contract fallback so a later reader cannot quietly show every pending row again.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'family.sqlite3'
        c = sqlite3.connect(self.db)
        c.executescript("""
            CREATE TABLE agent_items (
              id TEXT PRIMARY KEY, job_id TEXT NOT NULL, child_id TEXT NOT NULL, kind TEXT NOT NULL,
              title TEXT NOT NULL, body TEXT NOT NULL, evidence TEXT NOT NULL, due TEXT NOT NULL,
              care_id TEXT NOT NULL DEFAULT '', record_id INTEGER, state TEXT NOT NULL DEFAULT 'pending',
              created TEXT NOT NULL, updated TEXT NOT NULL, task_id TEXT NOT NULL DEFAULT '',
              plan TEXT NOT NULL DEFAULT '{}');
            CREATE TABLE agent_messages (source_id TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL,
              processed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(source_id,id));
            CREATE TABLE agent_message_attachments (source_id TEXT NOT NULL, message_id TEXT NOT NULL,
              upload_id TEXT NOT NULL, PRIMARY KEY(source_id,message_id,upload_id));
            CREATE TABLE task_updates (id TEXT PRIMARY KEY, status TEXT, updated TEXT);
            CREATE TABLE manual_tasks (id TEXT PRIMARY KEY);
        """)
        rows = [
            ('confirm', '带水彩笔', 'pending', {'state': 'review', 'title': '带水彩笔', 'goal': '明天带水彩笔',
                                                'change': 'new', 'purpose': 'admin'}),
            ('hold', '待核对：[图片]', 'pending', {'state': 'review', 'title': '待核对：[图片]', 'goal': '',
                                                   'change': 'new', 'purpose': 'admin'}),
            ('ref', '成绩说明', 'pending', {'state': 'reference', 'title': '成绩说明', 'goal': '看成绩',
                                             'change': 'new', 'purpose': 'admin'}),
            ('expired', '旧提醒', 'expired', {'state': 'review', 'title': '旧提醒', 'goal': '旧要求',
                                               'change': 'new', 'purpose': 'admin'}),
        ]
        for ident, title, state, brief in rows:
            ref = 'message:src-1:' + ident
            c.execute('INSERT INTO agent_items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (ident, 'job-1', 'child-id', 'school', title, 'body', json.dumps([{'ref': ref}]),
                       '', '', None, state, '2026-11-04T10:00:00+08:00', '2026-11-04T10:00:00+08:00',
                       '', json.dumps({'school_task': brief})))
            c.execute('INSERT INTO agent_messages(source_id,id,payload) VALUES (?,?,?)',
                      ('src-1', ident, json.dumps(dict(id=ident, kind='text', text=title, sender='林老师',
                                                       time='2026-11-04T09:00:00+08:00', unread=False))))
        c.commit()
        c.close()

    def tearDown(self):
        self.tmp.cleanup()

    def _view(self):
        db, data = str(self.db), self.tmp.name

        class App:
            DATA = data

            def connect(self):
                c = sqlite3.connect(db)
                c.row_factory = sqlite3.Row
                return c

            def profiles(self, c):
                return [{'id': 'child-id', 'name': '小禾'}]

            def tasks(self, c):
                return []

            def task_status(self, task, update):
                return '待跟进'

        def metadata(app, c, child_id, title, due, refs=(), focus=None, purpose=None, **kwargs):
            return dict(category='homework', published_on='2026-11-04', due_on='2026-11-04',
                        scheduled_on='2026-11-04', box='inbox')

        with patch.object(family_agenda, 'metadata', metadata), \
                patch.object(family_agent, 'school_original_requirements', lambda *a, **k: ()):
            snapshot = family_agenda.snapshot(App(), '2026-11-04', '2026-11-04')
        return snapshot, family_agenda.day_view(snapshot['inbox'], [], [], {'id': 'child-id', 'name': '小禾'},
                                                '2026-11-04', '2026-11-04', 'wrong')

    def test_only_confirm_pending_rows_reach_the_day_list_and_holds_stay_material(self):
        snapshot, view = self._view()
        # a53 serializes the unread hold for transport as day material only: never an action row or an open/today count.
        self.assertEqual([row['id'] for row in snapshot['inbox']], ['confirm', 'hold'])
        self.assertNotIn('hold', [row['id'] for group in view['groups'] for row in group['items']])
        self.assertEqual([[row['id'] for row in group['items']] for group in view['groups']], [['confirm']])
        self.assertEqual(view['counts']['open'], 1)
        self.assertEqual(view['counts']['today'], 1)
        # The hold is the day's one material entry (its own original kept), never an action: material is exactly [hold].
        self.assertEqual([row['id'] for row in snapshot['inbox'] if row.get('school_material')], ['hold'])
        self.assertEqual(view['counts']['material'], 1)
        self.assertEqual(view['counts']['undated'], 0)
        self.assertNotIn('expired', [row['id'] for row in view['groups'][0]['items']])

    def test_the_fallback_tier_keeps_the_four_readings(self):
        self.assertEqual(family_agenda._school_tier({'title': '成绩说明'},
            {'school_task': {'state': 'reference', 'title': '成绩说明', 'goal': '看成绩'}}), 'ref')
        self.assertEqual(family_agenda._school_tier({'title': '待核对：[图片]'},
            {'school_task': {'state': 'review', 'title': '待核对：[图片]', 'goal': ''}}), 'hold')
        self.assertEqual(family_agenda._school_tier({'title': '带水彩笔'},
            {'school_task': {'state': 'review', 'title': '带水彩笔', 'goal': '明天带水彩笔'}}), 'confirm')


class StoredBodyRepetitionTests(unittest.TestCase):
    """Phase 12, display only: the two exact stored bodies of fixed actual model replies (fictional) and guarded variants."""
    ENGLISH_TITLE = '英语：完成《每日练习》并放入英语夹'
    ENGLISH_BODY = ('完成英语《每日练习》：看图选词第1—3题；标星单词 under、near 各抄写一遍。\n不需要录音。\n做完放进英语夹里，明天带来。\n'
                    '提交要求：做完放进英语夹，明天带来。\n补充要求：完成今天英语《每日练习》。\n完成后放进英语夹，明早带来。\n不用在群里发照片。')
    MATH_TITLE = '数学：完成《每日练习》第26页第1—3题'
    MATH_BODY = '完成数学《每日练习》第26页第1—3题；第4题不做。\n每题写出算式并验算。\n请家长签字。\n周五交给老师。\n提交要求：家长签字后，周五交给数学老师。'

    def test_english_shows_each_step_once_with_the_more_specific_time(self):
        body = self.ENGLISH_BODY
        self.assertEqual(family_agenda.action_lines(self.ENGLISH_TITLE, body, None, '2026-11-04'),
                         ['看图选词第1—3题', '标星单词 under、near 各抄写一遍。', '不需要录音。', '完成后放进英语夹，明早带来。', '不用在群里发照片。'])
        self.assertEqual(body, self.ENGLISH_BODY)

    def test_an_unknown_completion_day_keeps_its_only_date_words(self):
        shown = family_agenda.action_lines(self.ENGLISH_TITLE, self.ENGLISH_BODY)
        self.assertIn('完成今天英语《每日练习》。', shown)
        self.assertIn('完成后放进英语夹，明早带来。', shown)
        self.assertNotIn('做完放进英语夹里，明天带来。', shown)

    def test_math_shows_the_signer_and_handback_once_in_order(self):
        self.assertEqual(family_agenda.action_lines(self.MATH_TITLE, self.MATH_BODY, None, '2026-11-04'),
                         ['第4题不做。', '每题写出算式并验算。', '家长签字后，周五交给数学老师。'])

    def test_guarded_variants_stay_complete(self):
        for title, body in (('数学：完成练习', '孩子核对后自己签名。\n家长核对后签字。'),
                            ('英语：朗读课文', '第1段读两遍。\n第2段读三遍。'),
                            ('英语：提交朗读', '录音上传班级作业区。\n纸本周五交给老师。'),
                            ('英语：朗读课文', '不用录音。\n需要拍一张书页照片，上传班级作业区。')):
            with self.subTest(body):
                self.assertEqual(family_agenda.action_lines(title, body, None, '2026-11-04'), body.split('\n'))

    def test_specificity_negation_and_other_objects_are_never_folded(self):
        self.assertEqual(family_agenda.action_lines('英语：A', '完成后放进英语夹，明早带来。\n做完放进英语夹里，明天带来。'), ['完成后放进英语夹，明早带来。'])
        self.assertEqual(family_agenda.action_lines('语文：A', '不用交给老师。\n周五交给数学老师。'), ['不用交给老师。', '周五交给数学老师。'])
        self.assertEqual(family_agenda.action_lines('语文：A', '明天带来。\n明天带来跳绳。'), ['明天带来。', '明天带来跳绳。'])


if __name__ == '__main__':
    unittest.main()

    unittest.main()


class SharedLinesDedupTests(unittest.TestCase):
    """Packet (fictional): ready English and pending unread Chinese cards read each requirement once; distinct stays."""
    A_T = '英语：完成《每日练习》'
    A_SAVED = '看图选词第1—3题\n标星单词 under、near 各抄写一遍。\n不需要录音。\n做完放进英语夹里，明天带来。\n明早带来。\n不用在群里发照片。'
    B_T = '语文：完成《识字小卡》练习并家长签名'
    B_BODY = ('完成附件《识字小卡》上的练习。\n完成后请家长在卡片下方签名。\n明早交给语文老师。\n'
              '附件具体题目、页题范围、数量和题内完成标准尚未取得。\n提交要求：明早交给语文老师，卡片下方需家长签名')

    def test_english_ready_refines_tomorrow_in_place_and_keeps_folder(self):
        self.assertEqual(family_agenda.action_lines(self.A_T, self.A_SAVED, None, DAY),
                         ['看图选词第1—3题', '标星单词 under、near 各抄写一遍。', '不需要录音。', '做完放进英语夹里，明早带来。', '不用在群里发照片。'])

    def test_pending_chinese_reads_once_with_unknown_scope_and_unchanged_item(self):
        item = {'id': 'item-pending-b', 'kind': 'school', 'title': self.B_T, 'body': self.B_BODY, 'child_ids': [CHILD['id']],
                'agenda': {'complete_on': DAY, 'due_on': '2026-11-05', 'due_kind': 'handback', 'category': 'homework'},
                'closed': False, 'status': '待核'}
        before = copy.deepcopy(item)
        views = [family_agenda.day_view([item], [], [], CHILD, DAY, DAY, 'wrong') for _ in range(2)]
        rows = [[r for g in v['groups'] for r in g['items'] if r['id'] == item['id']][0] for v in views]
        self.assertEqual(rows[0]['lines'], ['完成附件《识字小卡》上的练习。', '完成后请家长在卡片下方签名。', '明早交给语文老师。',
                                            '附件具体题目、页题范围、数量和题内完成标准尚未取得。'])
        self.assertEqual(rows[0]['lines'], rows[1]['lines']); self.assertTrue(rows[0]['pending_review']); self.assertEqual(item, before)

    def test_distinct_time_recipient_signer_place_and_ambiguity_stay(self):
        for action, kept in (('做完放进英语夹里，明天带来。\n明晚带来。', 2), ('明早交给语文老师。\n明早交给数学老师。', 2),
                             ('完成后请家长在卡片下方签名。\n卡片下方需老师签名。', 2), ('完成后请家长在卡片下方签名。\n卡片背面需家长签名。', 2),
                             ('读课文，明天带来。\n做完放进英语夹里，明天带来。\n明早带来。', 3), ('抄写一遍。\n抄写两遍。', 2)):
            self.assertEqual(len(family_agenda.action_lines('英语：A', action)), kept, action)


# A pending school notice's saved body reads through the same action_lines as an adopted task: every saved line, never the
# first twelve. Wholly fictional (Root's minimal developer case rebuilt): a 14-line 语文 notice kept for review only because
# its paper size is still unknown; its tail requirements (签字, who it is handed to) are ordinary known requirements.
LONG_DAY, LONG_NEXT = '2026-12-03', '2026-12-04'
LONG_TITLE = '语文：完成《植物观察日记》'
LONG_SAVED = ['今晚完成《植物观察日记》。', '选择家中的一盆植物。', '第一行写植物名称。', '记录今天的观察日期。', '写出叶子的颜色。',
              '写出叶子的形状。', '比较两片叶子的大小。', '用直尺测量一片叶子的长度。', '测量结果要写单位。', '画出观察到的叶片。',
              '在图旁标出叶脉。', '正文不少于150字。', '请家长检查记录本后签字。', '明天早上由孩子交给语文课代表。']
LONG_BODY = '\n'.join(LONG_SAVED)
LONG_FACTS = [dict(role='published', label='发布', value='2026-12-03 16:08', known=True),
              dict(role='complete', label='完成', value=LONG_DAY, known=True, today=True),
              dict(role='due', kind='handback', label='交回', value=LONG_NEXT, known=True, state='next_morning')]


class PendingSchoolEverySavedLineTests(unittest.TestCase):
    """No line count cuts a pending notice's saved requirements; the card's own reading (title, repeats) is unchanged."""

    def _item(self, body, title=LONG_TITLE, child=CHILD, ident='AGENT-long-1', **agenda):
        a = dict(due_on=LONG_NEXT, due_kind='handback', complete_on=LONG_DAY, category='homework', published_on=LONG_DAY,
                 published_at=LONG_DAY + 'T16:08:00+08:00')
        a.update(agenda)
        return {'id': ident, 'kind': 'school', 'task_id': '', 'title': title, 'child_ids': [child['id']], 'agenda': a,
                'closed': False, 'status': '待核对', 'body': body}

    def _rows(self, items, child=CHILD, tasks=()):
        view = family_agenda.day_view(items, list(tasks), [], child, LONG_DAY, LONG_DAY, 'wrong')
        return [r for g in view['groups'] for r in g['items']]

    def test_the_fourteen_line_pending_notice_keeps_its_signature_and_receiver(self):
        item = self._item(LONG_BODY)
        before = copy.deepcopy(item)
        row, = self._rows([item])
        # The title and the completion day already read the opening line (今晚完成《植物观察日记》); every other saved line stays.
        self.assertEqual(row['lines'], LONG_SAVED[1:])
        self.assertEqual(row['lines'][-2:], ['请家长检查记录本后签字。', '明天早上由孩子交给语文课代表。'])
        self.assertEqual((row['title'], row['id'], row['pending_review'], row['category']), (LONG_TITLE, 'AGENT-long-1', True, 'homework'))
        self.assertEqual(row['facts'], LONG_FACTS)
        self.assertEqual(item, before, 'display only: the saved body, agenda and review state are never rewritten')

    def test_twelve_thirteen_and_fourteen_saved_lines_each_read_whole(self):
        for count in (12, 13, 14):
            with self.subTest(count=count):
                row, = self._rows([self._item('\n'.join(LONG_SAVED[:count]))])
                self.assertEqual(row['lines'], LONG_SAVED[1:count])
                self.assertEqual(row['lines'][-1], LONG_SAVED[count - 1], 'the last saved line is the last shown')

    def test_blank_and_padded_lines_neither_count_nor_cut(self):
        padded = '\n\n'.join('  ' + line + ' ' for line in LONG_SAVED) + '\n \n\t\n'
        row, = self._rows([self._item(padded)])
        self.assertEqual(row['lines'], LONG_SAVED[1:])

    def test_one_long_line_and_other_subjects_keep_counts_negations_conditions_and_receivers(self):
        long_line = ('完成《口算天天练》第12页；竖式计算第1至8题要写验算；第9题不用做；应用题第10至14题写出算式和单位；'
                     '错题用红笔订正两遍；如果周四下雨，改为周五早上交；做完请家长在页脚签名；明天早上交给数学组长。')
        english = ['今晚完成《课时练习》第5课。', '听录音选图。', '读句子判断对错。', '连词成句。', '看图写单词。', '补全对话。',
                   '朗读课文两遍。', '背诵第一段。', '抄写单词表的四个新单词。', '每个新单词抄写三遍。', '完成阅读理解。',
                   '写三句话介绍自己的家。', '最后一页的拓展题不用做。', '做完请家长在封面签名。', '周五前把两张练习纸交给英语组长。']
        maths, eng = self._rows([self._item(long_line, title='数学：完成《口算天天练》第12页', ident='AGENT-long-2'),
                                 self._item('\n'.join(english), title='英语：完成《课时练习》第5课', ident='AGENT-long-3')])
        shown = '\n'.join(maths['lines'])
        for words in ('第1至8题要写验算', '第9题不用做', '第10至14题写出算式和单位', '红笔订正两遍', '如果周四下雨，改为周五早上交',
                      '请家长在页脚签名', '明天早上交给数学组长'):
            self.assertIn(words, shown)
        self.assertEqual(eng['lines'][-14:], english[1:], 'a 15-line notice of another subject reads every line after its opening')
        self.assertEqual(eng['lines'][-3:], ['最后一页的拓展题不用做。', '做完请家长在封面签名。', '周五前把两张练习纸交给英语组长。'])

    def test_repeats_the_card_already_reads_still_go_after_the_twelfth_line(self):
        # The shared reading still drops a line repeating the title or an earlier line, wherever it sits; nothing else goes.
        body = LONG_BODY + '\n完成《植物观察日记》。\n请家长检查记录本后签字。'
        row, = self._rows([self._item(body)])
        self.assertEqual(row['lines'], LONG_SAVED[1:])

    def test_adopted_and_parent_edited_tasks_read_their_own_saved_lines_and_unknown_stays_unknown(self):
        edited = LONG_SAVED[1:] + ['家长修改：记录本改用方格本。']
        task = {'id': 'task-long-1', 'child': CHILD['name'], 'title': LONG_TITLE, 'action': '\n'.join(edited),
                'action_lines': edited, 'focus': {'next_action': '晚饭后先测量叶子'}, 'source': 'school', 'school_origin': True, 'progress': None}
        adopted = {'id': 'item-long-1', 'kind': 'task', 'task_id': task['id'], 'title': LONG_TITLE, 'child_ids': [CHILD['id']],
                   'agenda': {'due_on': LONG_NEXT, 'due_kind': 'handback', 'complete_on': LONG_DAY, 'category': 'homework'},
                   'closed': False, 'status': '待跟进'}
        saved = copy.deepcopy(task)
        row, = self._rows([adopted], tasks=[task])
        self.assertEqual(row['lines'], edited, 'an adopted task keeps exactly its saved (and parent-edited) action lines')
        self.assertEqual(row['plan_lines'], ['晚饭后先测量叶子']); self.assertEqual(task, saved)
        # A notice with no saved day stays undated (never guessed onto today) and still reads every saved line.
        view = family_agenda.day_view([self._item(LONG_BODY, due_on='', due_kind='', complete_on='')], [], [], CHILD, LONG_DAY, LONG_DAY, 'wrong')
        self.assertFalse(view['groups'])
        unknown, = [r for g in view['undated'] for r in g['items']]
        self.assertEqual(unknown['lines'][-2:], LONG_SAVED[-2:])
        self.assertFalse([f for f in unknown['facts'] if f['role'] in ('due', 'complete') and f.get('known')], unknown['facts'])

    def test_another_childs_long_notice_never_joins_this_childs_list(self):
        other = {'id': 'child-display-2', 'name': '小麦'}
        mine = self._item(LONG_BODY)
        theirs = self._item(LONG_BODY.replace('植物', '秋叶'), title='语文：完成《秋叶观察日记》', child=other, ident='AGENT-long-9')
        own, = self._rows([mine, theirs])
        their, = self._rows([mine, theirs], child=other)
        self.assertEqual((own['id'], their['id']), ('AGENT-long-1', 'AGENT-long-9'))
        self.assertNotIn('秋叶', '\n'.join([own['title']] + own['lines']))
        self.assertNotIn('植物', '\n'.join([their['title']] + their['lines']))
        self.assertEqual(their['lines'][-2:], ['请家长检查记录本后签字。', '明天早上由孩子交给语文课代表。'])

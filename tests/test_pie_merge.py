"""Ticket PIE v3 02: parts of a long session are merged into one issue per label; the model's output is
cleaned (label outside the list, no P, more than six issues). No model call condenses the result."""

import re
import unittest

from helpers import ServerCase  # noqa: F401  (also sets HAVEN_LLM=demo)
from test_pie3 import FakeChat, cell, fake_llm

from haven import templates
from haven.agents.writer import NoteWriter, _Issue, _merge_issues, _parse_issues
from haven.models import NoteSentence, Segment, Transcript

OTHER = templates.OTHER_AGREEMENTS


def long_transcript(n=130):
    segs = [Segment(i, float(i), float(i + 1), "client" if i % 2 else "therapist", f"內容{i}", "script") for i in range(1, n + 1)]
    return Transcript("C001-S97", "C001", 9, "2026-12-01", segs)


def part_of(prompt):
    """0, 1, 2... for the part a prompt asks about, from its first segment id."""
    ids = [int(n) for n in re.findall(r'\{"id": (\d+),', prompt)]
    return ids, (ids[0] - 1) // 60


def issue(label, p=(), i=(), e=(), name=""):
    it = _Issue(label, name)
    it.cells["P"], it.cells["I"], it.cells["E"] = (
        [NoteSentence(f"句{n}", [n], pie=r) for n in ids] for r, ids in (("P", p), ("I", i), ("E", e)))
    return it


class MergeAcrossPartsTest(unittest.TestCase):
    def run_parts(self, per_part):
        srv, llm = fake_llm(lambda prompt: {"ISSUES": per_part(*part_of(prompt))})
        self.addCleanup(srv.shutdown)
        return NoteWriter(llm).run(long_transcript(), "PIE3")

    def test_same_label_in_two_parts_is_one_card_in_time_order(self):
        def answer(ids, part):
            c = [i for i in ids if i % 2]
            return [{"label": "睡眠", "P": cell(c[1]), "I": cell(c[1] + 1), "E": cell(c[2])}]
        note = self.run_parts(answer)
        self.assertEqual([i["label"] for i in note.issues], ["睡眠", OTHER])
        ps = [s.evidence[0] for s in note.sections["ISSUES"] if s.pie == "P"]
        self.assertEqual(len(ps), 3)
        self.assertEqual(ps, sorted(ps))

    def test_more_than_three_after_merging_are_all_kept_and_the_model_is_not_asked_again(self):
        def answer(ids, part):
            c = [i for i in ids if i % 2]
            return [{"label": "工作", "P": cell(c[0], c[1], c[2]), "I": [], "E": []}]
        note = self.run_parts(answer)
        self.assertEqual(len([s for s in note.sections["ISSUES"] if s.pie == "P"]), 9)  # 3 parts x 3
        self.assertEqual(len(FakeChat.bodies), 3)  # one request per part, nothing to condense

    def test_issues_follow_first_appearance_and_agreements_come_last(self):
        def answer(ids, part):
            c = [i for i in ids if i % 2]
            by_part = [[("工作", 5), ("睡眠", 6)], [("睡眠", 0), ("家庭", 1)], [("工作", 0)]]  # indexes into this part's client lines
            out = [{"label": lab, "P": cell(c[k]), "I": [], "E": []} for lab, k in by_part[part]]
            out.insert(0, {"label": OTHER, "I": cell(c[4])})
            return out
        note = self.run_parts(answer)
        self.assertEqual([i["label"] for i in note.issues], ["工作", "睡眠", "家庭", OTHER])  # by the earliest cited segment, whatever the part
        self.assertEqual(len([s for s in note.sections["ISSUES"] if s.issue == 3]), 3)  # one 其他約定 for all parts

    def test_other_issues_merge_only_with_the_same_short_name(self):
        meta, flat = _merge_issues([[issue("其他", p=[3], name="搬家")], [issue("其他", p=[70], name="搬家"), issue("其他", p=[80], name="貓")]])
        self.assertEqual(meta, [{"label": "其他", "other_name": "搬家"}, {"label": "其他", "other_name": "貓"}, {"label": OTHER}])
        self.assertEqual([(s.issue, s.evidence) for s in flat], [(0, [3]), (0, [70]), (1, [80])])


class CleanUpTest(unittest.TestCase):
    def test_label_outside_the_list_becomes_other_with_the_original_as_name(self):
        out = _parse_issues([{"label": "搬家", "P": cell(2)}])
        self.assertEqual((out[0].label, out[0].other_name), ("其他", "搬家"))

    def test_issue_without_p_is_dropped(self):
        self.assertEqual(_parse_issues([{"label": "家庭", "I": cell(3), "E": cell(4)}]), [])

    def test_eight_issues_keep_the_six_with_most_sentences_in_order(self):
        labels = ["工作", "學業", "家庭", "伴侶", "人際", "睡眠", "情緒", "身體健康"]
        items = [{"label": lab, "P": cell(n), "I": cell(n + 100) if n not in (1, 2) else []} for n, lab in enumerate(labels, start=1)]
        out = _parse_issues(items)
        self.assertEqual([i.label for i in out], labels[2:])  # the two with one sentence (the first two) go
        merged, _ = _merge_issues([out])
        self.assertEqual(len(merged), 7)  # six and 其他約定
        self.assertEqual(merged[-1]["label"], OTHER)


if __name__ == "__main__":
    unittest.main()

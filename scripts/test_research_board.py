import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "rebuild", ROOT / "apps" / "research-board" / "rebuild.py"
)
rebuild = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rebuild)

SKILL = """# Standard

A standard.

Version 2026-01-01.2, reviewed today.

## 0. Scope

**How a board and its skill stay in step.** Intro.
- The skill is the text.

## 7. The .Plan page
The work queue.

## 8. The .Rules page
1. Never guess.
2. Flag doubt.

## 13. Research loop
Orange boxes are the queue. Each pass:
1. Run the questions.
2. Replace the boxes.

## 16. Starter template
- Priorities: High for 1. Low for 2.
"""
APP = "This app follows research whiteboard standard version 2026-01-01.2."


def board_for(skill_text):
    return rebuild.render(
        rebuild.build(rebuild.parse(skill_text), rebuild.URL_PLACEHOLDER)
    )


class Versions(unittest.TestCase):
    def test_matching_versions_pass(self):
        self.assertEqual(rebuild.check(SKILL, APP, board_for(SKILL)), [])

    def test_app_behind_the_standard_fails(self):
        old_app = APP.replace("2026-01-01.2", "2026-01-01.1")
        findings = rebuild.check(SKILL, old_app, board_for(SKILL))
        self.assertEqual(len(findings), 1)
        self.assertIn("app: follows 2026-01-01.1", findings[0])

    def test_board_behind_the_standard_fails(self):
        newer = SKILL.replace("2026-01-01.2", "2026-01-01.3")
        app = APP.replace("2026-01-01.2", "2026-01-01.3")
        findings = rebuild.check(newer, app, board_for(SKILL))
        self.assertTrue(any(f.startswith("board: represents") for f in findings))

    def test_hand_edited_board_is_stale(self):
        edited = board_for(SKILL).replace("Never guess", "Always guess")
        self.assertIn(
            "board.json: stale; run apps/research-board/rebuild.py and commit it",
            rebuild.check(SKILL, APP, edited),
        )

    def test_missing_version_line_fails(self):
        no_version = SKILL.replace("Version 2026-01-01.2", "Undated")
        self.assertEqual(
            rebuild.check(no_version, APP, "{}"),
            ["standard: no 'Version YYYY-MM-DD.N' line"],
        )


class Build(unittest.TestCase):
    def test_rules_take_their_priority_from_the_template(self):
        board = rebuild.build(rebuild.parse(SKILL), "u")
        table = next(e for e in board["elements"].values() if e["type"] == "table")
        self.assertEqual(table["rows"]["r2"]["c2"], "High")
        self.assertEqual(table["rows"]["r3"]["c2"], "Low")

    def test_board_owned_elements_are_placed_not_written(self):
        board = rebuild.build(rebuild.parse(SKILL), "u")
        self.assertEqual(set(board["board_owned"]), set(rebuild.BOARD_OWNED))
        self.assertTrue(set(rebuild.BOARD_OWNED).isdisjoint(board["elements"]))

    def test_long_text_splits_at_sentence_ends(self):
        text = " ".join(["Word"] * 20) + ". " + " ".join(["More"] * 20) + "."
        self.assertEqual(len(rebuild.ideas(text)), 2)

    def test_ops_hold_one_op_per_path_and_at_most_fifty(self):
        board = rebuild.build(rebuild.parse(SKILL), "u")
        for batch in rebuild.ops(board, ["e999"]):
            paths = [op["path"] for op in batch]
            self.assertLessEqual(len(batch), rebuild.MAX_OPS)
            self.assertEqual(len(paths), len(set(paths)))


if __name__ == "__main__":
    unittest.main()

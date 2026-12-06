"""Local retrieval regressions; fixture events/records are synthetic.

Two spelling-sensitive names are regression identifiers, not biographical claims.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

import memory_context as M


class MemoryContextTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.run_git("config", "user.name", "Local Test")
        self.run_git("config", "user.email", "local-test@example.invalid")
        self.write("家庭/茶.md", "# 茶\n第一行。\n一起喝茶。\n后续生活。\n")
        self.write("高中/同学回忆/纸.md", "# 纸\n按某位同学回忆，有一张纸。\n")
        self.write("隐私/原件.md", "不应进入索引的秘密")
        self.write("本地私密原件/信件.md", "不应进入索引的秘密")
        self.write("长篇创作/旧稿.md", "旧AI小说不是事实")
        self.run_git("add", ".")
        self.run_git("commit", "-qm", "fixture")
        self.baseline = self.run_git("rev-parse", "HEAD").strip()

    def tearDown(self):
        self.temporary.cleanup()

    def run_git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                              text=True, capture_output=True).stdout

    def write(self, rel, content):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def test_index_is_local_read_only_and_excludes_private_old_drafts(self):
        before = self.run_git("status", "--porcelain")
        result = M.build_index(self.root)
        self.assertEqual(result["indexed_documents"], 2)
        self.assertFalse(result["semantic_close_read"])
        self.assertEqual(self.run_git("status", "--porcelain"), before)
        self.assertEqual(M.search(self.root, "秘密", 8, 1, 1000)["matched_documents"], 0)

    def test_query_is_literal_not_sql_and_returns_exact_line_provenance(self):
        M.build_index(self.root)
        result = M.search(self.root, "喝茶", 8, 0, 1000)["results"][0]
        self.assertEqual(result["path"], "家庭/茶.md")
        self.assertEqual(result["line_start"], 3)
        self.assertEqual(result["line_end"], 3)
        self.assertEqual(result["snippet"], "3: 一起喝茶。")
        self.assertEqual(len(result["source_sha256"]), 64)
        self.assertEqual(M.search(self.root, "' OR 1=1 --", 8, 1, 1000)["matched_documents"], 0)

    def test_dirty_source_invalidates_cache(self):
        M.build_index(self.root)
        self.write("家庭/茶.md", "改变了原始材料")
        with self.assertRaisesRegex(ValueError, "source changed"):
            M.search(self.root, "茶", 8, 1, 1000)

    def test_head_change_invalidates_cache(self):
        M.build_index(self.root)
        self.run_git("commit", "--allow-empty", "-qm", "new head")
        with self.assertRaisesRegex(ValueError, "HEAD changed"):
            M.search(self.root, "茶", 8, 1, 1000)

    def test_extraction_rejects_private_paths_and_traversal(self):
        for rel in ("隐私/原件.md", "本地私密原件/信件.md", "长篇创作/旧稿.md", "../outside.md"):
            with self.subTest(rel=rel), self.assertRaises(ValueError):
                M.extract(self.root, rel, 1, 10, 1000)

    def test_direct_source_path_rejects_symlink(self):
        (self.root / "alias").symlink_to(self.root / "家庭", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            M.source_path(self.root, "alias/茶.md")

    def test_extract_reports_requested_range_and_actual_range(self):
        result = M.extract(self.root, "家庭/茶.md", 3, 100, 1000)
        self.assertEqual(result["line_start"], 3)
        self.assertEqual(result["line_end"], 4)
        self.assertTrue(result["snippet_truncated"])
        self.assertFalse(result["semantic_close_read"])

    def test_integrity_detects_original_changes_but_allows_new_tools(self):
        self.write("scripts/new_tool.py", "# new local tool\n")
        self.run_git("add", "scripts/new_tool.py")
        self.assertEqual(M.integrity(self.root, self.baseline)["result"], "PASS")
        self.write("家庭/茶.md", "被改变了")
        result = M.integrity(self.root, self.baseline)
        self.assertEqual(result["result"], "FAIL")
        self.assertEqual(result["changed_original_paths"], ["家庭/茶.md"])

    def test_integrity_catches_staged_edit_hidden_by_worktree_restoration(self):
        path = self.root / "家庭/茶.md"
        original = path.read_bytes()
        path.write_text("已暂存的篡改", encoding="utf-8")
        self.run_git("add", "家庭/茶.md")
        path.write_bytes(original)
        self.assertEqual(M.integrity(self.root, self.baseline)["result"], "FAIL")

    def add_people(self):
        self.write("高中/人物/刘弈帆.md", "---\n姓名: 刘弈帆\n昵称: 帆哥\n原图异写: 刘奕帆\naliases:\n  - 弈\n---\n# 刘弈帆\n消歧说明提及刘逸凡，不等于同一个人。\n")
        self.write("高中/人物/刘逸凡.md", "---\n姓名: 刘逸凡\n---\n# 刘逸凡\n消歧说明提及刘弈帆。\n")
        self.write("高中/人物/同名甲.md", '---\n姓名: 陈小同\naliases: ["小陈", "陈,同"]\n---\n内部测试材料，不是现实证词。\n')
        self.write("大学/人物/同名乙.md", "---\n姓名: 陈小同\n昵称: 小陈\n---\n内部测试材料，不是现实证词。\n")
        self.write("隐私/人物/隐名.md", "---\n姓名: 秘密测试名\n---\n不进入普通索引。\n")
        self.run_git("add", ".")
        self.run_git("commit", "-qm", "synthetic declared names")
        M.build_index(self.root)

    def test_person_does_not_merge_similar_names_or_use_body_mentions(self):
        self.add_people()
        for name in ("刘逸凡", "刘弈帆"):
            result = M.person(self.root, name)
            self.assertEqual(result["matched_candidate_paths"], 1)
            self.assertEqual(result["results"][0]["path"], f"高中/人物/{name}.md")
            self.assertFalse(result["identity_merge_performed"])
            self.assertNotIn("snippet", result["results"][0])
        self.assertEqual(M.person(self.root, "刘一凡")["matched_candidate_paths"], 0)
        self.assertEqual(M.person(self.root, "刘逸")["matched_candidate_paths"], 0)

    def test_person_declared_aliases_have_locations_and_keep_ambiguous_paths(self):
        self.add_people()
        for alias in ("帆哥", "刘奕帆", "弈"):
            result = M.person(self.root, alias)["results"][0]
            self.assertEqual(result["path"], "高中/人物/刘弈帆.md")
            self.assertTrue(result["matching_declarations"][0]["line"] > 1)
        self.assertEqual(M.person(self.root, "陈,同")["matched_candidate_paths"], 1)
        ambiguous = M.person(self.root, "小陈", limit=1)
        self.assertTrue(ambiguous["ambiguous_candidate_paths"])
        self.assertEqual(ambiguous["matched_candidate_paths"], 2)
        self.assertEqual(ambiguous["returned_candidate_paths"], 1)
        selected = M.person(self.root, "小陈", selected_path="大学/人物/同名乙.md")
        self.assertEqual(selected["matched_candidate_paths"], 1)
        self.assertFalse(selected["identity_merge_performed"])

    def test_person_respects_existing_private_and_stale_index_boundaries(self):
        self.add_people()
        self.assertEqual(M.person(self.root, "秘密测试名")["matched_candidate_paths"], 0)
        for path in ("隐私/人物/隐名.md", "../outside.md"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                M.person(self.root, "秘密测试名", selected_path=path)
        self.write("高中/人物/刘弈帆.md", "修改后未重建缓存")
        with self.assertRaisesRegex(ValueError, "source changed"):
            M.person(self.root, "刘弈帆")

    def test_unclosed_frontmatter_does_not_turn_body_text_into_declared_aliases(self):
        self.assertEqual(M.declared_person_names("高中/人物/测试页.md", "---\n叙述开始\n昵称: 误认\n"),
                         [("filename", None, "测试页")])


if __name__ == "__main__":
    unittest.main()

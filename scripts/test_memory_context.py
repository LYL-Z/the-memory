"""Meaningful local retrieval regressions; fixtures contain invented people only."""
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


if __name__ == "__main__":
    unittest.main()

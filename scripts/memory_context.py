#!/usr/bin/env python3
"""Local, bounded source retrieval. No network, source edits or publication export.

The cache lives in Git's local metadata directory and is never a new fact source.
Indexing is not close reading; provenance labels are path hints, not verification.
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_TOP = {".git", "scripts", "tools", "tmp", "node_modules", "__pycache__",
                "本地私密原件", "私人资料", "隐私", "问卷回收", "正式成文", "百万长文写作", "长篇创作", "写作体系"}
MAX_BYTES = 4_000_000
SCHEMA = "1"


@contextmanager
def database(path: Path):
    with closing(sqlite3.connect(path)) as db:
        with db:
            yield db


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def tracked(root: Path, revision: str | None = None) -> dict[str, str]:
    if revision is not None:
        if not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("baseline must be a full 40-character Git commit SHA")
        output = git(root, "ls-tree", "-r", "-z", revision)
        result = {}
        for item in output.split(b"\0"):
            if not item:
                continue
            metadata, path = item.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            if kind == "blob":
                result[path.decode("utf-8")] = oid
        return result
    result = {}
    for item in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not item:
            continue
        metadata, path = item.split(b"\t", 1)
        mode, oid, stage = metadata.decode().split()
        if stage != "0":
            raise ValueError("unresolved Git conflict; index not built")
        result[path.decode("utf-8")] = oid
    return result


def eligible(rel: str) -> bool:
    p = PurePosixPath(rel)
    return (bool(p.parts) and p.suffix.lower() in {".md", ".txt"}
            and not any(part.startswith(".") for part in p.parts)
            and p.parts[0] not in EXCLUDED_TOP
            and "私密" not in rel and "本地私密原件" not in rel
            and p.name not in {"AGENTS.md", "CLAUDE.md", "README.md"})


def source_path(root: Path, rel: str) -> Path:
    p = PurePosixPath(rel)
    if not rel or p.is_absolute() or ".." in p.parts or "\\" in rel or str(p) != rel:
        raise ValueError("unsafe source path")
    target = root.resolve()
    for part in p.parts:
        target /= part
        if target.is_symlink():
            raise ValueError("source symlink rejected")
    target.resolve().relative_to(root.resolve())
    return target


def cache_path(root: Path) -> Path:
    path = Path(git(root, "rev-parse", "--git-path", "memory-context.sqlite3").decode().strip())
    if not path.is_absolute():
        path = root / path
    if path.is_symlink():
        raise ValueError("cache symlink rejected")
    return path


def origin_hint(rel: str) -> str:
    if "用户订正" in rel:
        return "author_correction"
    if any(part in rel for part in ("同学回忆", "书面回忆", "书面评价")):
        return "third_party_recollection"
    if "聊天" in rel:
        return "conversation_summary_or_record; inspect the source provenance"
    return "compiled_material; inspect the source provenance"


def build_index(root: Path) -> dict:
    entries = tracked(root)
    destination = cache_path(root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix="memory-context-", suffix=".building", dir=destination.parent)
    os.close(descriptor)
    temporary = Path(name)
    skipped, included = {}, 0
    with database(temporary) as db:
        db.execute("create table metadata (key text primary key, value text not null)")
        db.execute("create table documents (path text primary key, git_blob text, sha256 text, origin_hint text, body text)")
        for rel, oid in sorted(entries.items()):
            reason = None
            if not eligible(rel):
                reason = "private_technical_old_draft_or_nontext"
            else:
                path = source_path(root, rel)
                if not path.is_file():
                    reason = "not_materialized_in_worktree"
                elif path.stat().st_size > MAX_BYTES:
                    reason = "oversize"
            if reason:
                skipped[reason] = skipped.get(reason, 0) + 1
                continue
            raw = path.read_bytes()
            body = raw.decode("utf-8-sig")
            db.execute("insert into documents values (?, ?, ?, ?, ?)",
                       (rel, oid, hashlib.sha256(raw).hexdigest(), origin_hint(rel), body))
            included += 1
        metadata = {"schema": SCHEMA, "source_commit": git(root, "rev-parse", "HEAD").decode().strip(),
                    "semantic_close_read": "false", "source_verification": "not_performed_by_indexer"}
        db.executemany("insert into metadata values (?, ?)", metadata.items())
    temporary.replace(destination)
    return {"result": "PASS", "indexed_documents": included, "skipped": skipped,
            "source_commit": metadata["source_commit"], "semantic_close_read": False,
            "source_files_written": 0, "network_requests": 0}


def open_fresh_index(root: Path) -> sqlite3.Connection:
    path = cache_path(root)
    if not path.is_file():
        raise ValueError("no local index; run: python scripts/memory_context.py index")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        metadata = dict(db.execute("select key, value from metadata"))
        if metadata.get("schema") != SCHEMA:
            raise ValueError("unsupported cache schema; rebuild index")
        if metadata["source_commit"] != git(root, "rev-parse", "HEAD").decode().strip():
            raise ValueError("Git HEAD changed; rebuild index")
        entries = tracked(root)
        expected = {rel for rel in entries if eligible(rel) and source_path(root, rel).is_file()
                    and source_path(root, rel).stat().st_size <= MAX_BYTES}
        rows = list(db.execute("select path, git_blob, sha256 from documents"))
        if {row[0] for row in rows} != expected:
            raise ValueError("source membership changed; rebuild index")
        for rel, oid, digest in rows:
            current = hashlib.sha256(source_path(root, rel).read_bytes()).hexdigest()
            if current != digest or entries.get(rel) != oid:
                raise ValueError("source changed since indexing; rebuild index: " + rel)
        return db
    except Exception:
        db.close()
        raise


def excerpt(body: str, start: int, end: int, budget: int) -> tuple[str, int, bool]:
    lines = body.splitlines()
    if start < 1 or end < start or start > len(lines):
        raise ValueError("invalid line range")
    collected, used, last = [], 0, start - 1
    truncated = end > len(lines)
    for number in range(start, min(end, len(lines)) + 1):
        value = f"{number}: {lines[number - 1]}"
        if used + len(value) + 1 > budget:
            # Keep bounds honest; do not silently return a partial source line.
            truncated = True
            break
        collected.append(value)
        used += len(value) + 1
        last = number
    return "\n".join(collected), last, truncated


def search(root: Path, query: str, limit: int, context: int, max_chars: int, prefix: str = "") -> dict:
    if not query.strip() or len(query) > 200 or not 1 <= limit <= 30 or not 0 <= context <= 20 or not 100 <= max_chars <= 100_000:
        raise ValueError("invalid query or output bounds")
    query_folded = query.casefold()
    with closing(open_fresh_index(root)) as db:
        matches = []
        for rel, oid, digest, hint, body in db.execute("select path, git_blob, sha256, origin_hint, body from documents order by path"):
            if prefix and not rel.startswith(prefix):
                continue
            lines = body.splitlines()
            hits = [i for i, line in enumerate(lines, 1) if query_folded in line.casefold()]
            in_path = query_folded in rel.casefold()
            if hits or in_path:
                matches.append((-(len(hits) + 100 * in_path), rel, oid, digest, hint, body, hits))
        matches.sort()
        results, remaining = [], max_chars
        for _, rel, oid, digest, hint, body, hits in matches[:limit]:
            location = hits[0] if hits else 1
            start = max(1, location - context)
            snippet, end, clipped = excerpt(body, start, location + context, remaining)
            if not snippet:
                continue
            remaining -= len(snippet)
            results.append({"path": rel, "git_blob_sha1": oid, "source_sha256": digest,
                            "origin_hint": hint, "verification": "not_inferred_from_search",
                            "line_start": start, "line_end": end, "snippet": snippet,
                            "snippet_truncated": clipped, "matching_lines": len(hits)})
            if remaining < 100:
                break
        return {"source_commit": git(root, "rev-parse", "HEAD").decode().strip(), "query": query,
                "matched_documents": len(matches), "returned_documents": len(results),
                "semantic_close_read": False, "scope": "internal local retrieval, not publication export",
                "results": results}


def extract(root: Path, rel: str, start: int, end: int, max_chars: int) -> dict:
    entries = tracked(root)
    if rel not in entries or not eligible(rel):
        raise ValueError("source is untracked, excluded or private; not part of ordinary context retrieval")
    if not 100 <= max_chars <= 100_000:
        raise ValueError("max-chars must be between 100 and 100000")
    path = source_path(root, rel)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("source exceeds bounded text size")
    raw = path.read_bytes()
    snippet, actual_end, truncated = excerpt(raw.decode("utf-8-sig"), start, end, max_chars)
    return {"path": rel, "source_commit": git(root, "rev-parse", "HEAD").decode().strip(),
            "git_blob_sha1": entries[rel], "source_sha256": hashlib.sha256(raw).hexdigest(),
            "origin_hint": origin_hint(rel), "line_start": start, "line_end": actual_end,
            "requested_line_end": end, "snippet": snippet, "snippet_truncated": truncated,
            "semantic_close_read": False, "scope": "internal local retrieval, not publication export"}


def integrity(root: Path, baseline: str) -> dict:
    original = tracked(root, baseline)
    changed_set = set()
    # Compare both snapshots: a staged edit can otherwise hide behind an
    # unstaged restoration of the original working-tree bytes.
    for flags in ((), ("--cached",)):
        for path in git(root, "diff", *flags, "--name-only", "--no-renames", "-z", baseline, "--").split(b"\0"):
            if path and path.decode("utf-8") in original:
                changed_set.add(path.decode("utf-8"))
    changed = sorted(changed_set)
    return {"result": "FAIL" if changed else "PASS", "baseline_commit": baseline,
            "head_commit": git(root, "rev-parse", "HEAD").decode().strip(),
            "original_tracked_blobs": len(original), "changed_original_paths": changed,
            "method": "Git diff baseline to index and working tree; added tools do not alter original blobs",
            "semantic_close_read": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("index")
    p = commands.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--context", type=int, default=2)
    p.add_argument("--max-chars", type=int, default=12000)
    p.add_argument("--prefix", default="")
    p = commands.add_parser("extract")
    p.add_argument("path")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--end", type=int, default=50)
    p.add_argument("--max-chars", type=int, default=12000)
    p = commands.add_parser("verify-source")
    p.add_argument("--baseline", required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        if args.command == "index":
            result = build_index(root)
        elif args.command == "search":
            result = search(root, args.query, args.limit, args.context, args.max_chars, args.prefix)
        elif args.command == "extract":
            result = extract(root, args.path, args.start, args.end, args.max_chars)
        else:
            result = integrity(root, args.baseline)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result.get("result") == "FAIL")
    except (OSError, ValueError, UnicodeError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(json.dumps({"result": "FAIL", "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Validator and helper CLI for muse-gemini-share EXCHANGE_SCHEMA.md (exchange/1).

Stdlib-only Python 3 script so both Windows (Antigravity) and Linux (Muse VM)
can validate .task.json / .result.json files, verify SHA-256 hashes, scan for
accidental secrets, and scaffold compliant result files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "exchange/1"
VALID_STATUSES = frozenset({"done", "blocked", "needs_decision", "partial"})
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2}))?$")
FILENAME_TASK_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-zA-Z0-9_-]+\.task\.json$")
FILENAME_RESULT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-zA-Z0-9_-]+\.result\.json$")

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key_pem", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("sk_api_key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}\b")),
    ("ntfy_secret_url", re.compile(r"https?://ntfy\.sh/[A-Za-z0-9_-]{12,}")),
    ("windows_user_path", re.compile(r"[A-Za-z]:[\\/]Users[\\/][^\\/\s\"']+[\\/]")),
]


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_repo_root(target_path: Path) -> Path:
    resolved = target_path.resolve()
    for parent in [resolved.parent, *resolved.parents]:
        if (parent / "EXCHANGE_SCHEMA.md").is_file() or (parent / ".git").exists():
            return parent
    return resolved.parent


def _check_non_empty_str(data: dict[str, Any], key: str, errors: list[str]) -> str | None:
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        errors.append(f"'{key}' must be a non-empty string")
        return None
    return val


def _check_summary_ja(data: dict[str, Any], errors: list[str]) -> None:
    val = _check_non_empty_str(data, "summary_ja", errors)
    if val is not None:
        lines = val.splitlines()
        if len(lines) > 3:
            errors.append(f"'summary_ja' must be at most 3 lines (got {len(lines)})")


def _check_file_hash_list(
    items: Any,
    field_name: str,
    repo_root: Path,
    errors: list[str],
    skip_hash: bool = False,
) -> None:
    if not isinstance(items, list):
        errors.append(f"'{field_name}' must be a list")
        return
    repo_resolved = repo_root.resolve()
    for idx, item in enumerate(items):
        prefix = f"{field_name}[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix} must be an object with 'path' and 'sha256'")
            continue
        rel_path = item.get("path")
        digest = item.get("sha256")
        if not isinstance(rel_path, str) or not rel_path.strip():
            errors.append(f"{prefix}.path must be a non-empty string")
            continue
        if not isinstance(digest, str) or not SHA256_RE.match(digest.lower()):
            errors.append(f"{prefix}.sha256 must be a 64-character lowercase hex SHA-256 digest")
            continue
        if skip_hash:
            continue
        candidate = (repo_resolved / rel_path).resolve()
        try:
            candidate.relative_to(repo_resolved)
        except ValueError:
            errors.append(f"{prefix}.path escapes repo root: {rel_path}")
            continue
        if not candidate.is_file():
            errors.append(f"{prefix}.path does not exist: {rel_path}")
            continue
        actual = compute_sha256(candidate)
        if actual != digest.lower():
            errors.append(
                f"{prefix}.sha256 mismatch for {rel_path}: expected {digest.lower()}, actual {actual}"
            )


def _iter_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str):
                yield k
            yield from _iter_strings(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_strings(item)


def scan_secrets(text: str, data: Any = None) -> list[str]:
    texts = [text]
    if data is not None:
        texts.extend(_iter_strings(data))
    findings: list[str] = []
    for name, pattern in SECRET_PATTERNS:
        if any(pattern.search(t) for t in texts):
            findings.append(name)
    return findings


def validate_exchange_file(
    file_path: Path,
    repo_root: Path | None = None,
    skip_hash: bool = False,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not file_path.is_file():
        return {"ok": False, "path": str(file_path), "errors": [f"file not found: {file_path}"], "warnings": []}

    root = repo_root.resolve() if repo_root else detect_repo_root(file_path)
    raw_text = file_path.read_text(encoding="utf-8")

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        return {"ok": False, "path": str(file_path), "errors": [f"invalid JSON: {exc}"], "warnings": []}

    if not isinstance(data, dict):
        return {"ok": False, "path": str(file_path), "errors": ["top-level JSON must be an object"], "warnings": []}

    if data.get("schema") != SCHEMA_VERSION:
        errors.append(f"'schema' must be '{SCHEMA_VERSION}' (got {data.get('schema')!r})")

    kind = data.get("kind")
    if kind not in {"task", "result"}:
        errors.append(f"'kind' must be 'task' or 'result' (got {kind!r})")

    _check_non_empty_str(data, "task_id", errors)
    _check_non_empty_str(data, "from", errors)
    _check_summary_ja(data, errors)

    name = file_path.name
    if kind == "task":
        if not FILENAME_TASK_RE.match(name):
            warnings.append(f"filename '{name}' does not match YYYY-MM-DD-<from>-<slug>.task.json")
        to_val = data.get("to")
        if isinstance(to_val, str):
            if not to_val.strip():
                errors.append("'to' must be a non-empty string or non-empty list of strings")
        elif isinstance(to_val, list):
            if not to_val or not all(isinstance(x, str) and x.strip() for x in to_val):
                errors.append("'to' list must contain non-empty strings")
        else:
            errors.append("'to' must be a non-empty string or non-empty list of strings")

        _check_non_empty_str(data, "project", errors)
        created_at = _check_non_empty_str(data, "created_at", errors)
        if created_at and not ISO_DATE_RE.match(created_at):
            errors.append(f"'created_at' must be ISO-8601 format (got {created_at!r})")
        _check_non_empty_str(data, "objective", errors)
        _check_file_hash_list(data.get("inputs"), "inputs", root, errors, skip_hash=skip_hash)

        for list_field in ("constraints", "acceptance"):
            val = data.get(list_field)
            if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
                errors.append(f"'{list_field}' must be a list of non-empty strings")

        _check_non_empty_str(data, "reply_to", errors)

    elif kind == "result":
        if not FILENAME_RESULT_RE.match(name):
            warnings.append(f"filename '{name}' does not match YYYY-MM-DD-<from>-<slug>.result.json")
        status = data.get("status")
        if status not in VALID_STATUSES:
            errors.append(f"'status' must be one of {sorted(VALID_STATUSES)} (got {status!r})")

        _check_file_hash_list(data.get("artifacts"), "artifacts", root, errors, skip_hash=skip_hash)

        metrics = data.get("metrics")
        if not isinstance(metrics, dict):
            errors.append("'metrics' must be an object (use {} when no metrics apply)")

        verification = data.get("verification")
        if not isinstance(verification, list):
            errors.append("'verification' must be a list")
        else:
            if status == "done" and len(verification) == 0:
                warnings.append("'verification' is empty for status='done'; record executed cmd+exit or explicit unverified entry")
            for idx, entry in enumerate(verification):
                prefix = f"verification[{idx}]"
                if not isinstance(entry, dict):
                    errors.append(f"{prefix} must be an object")
                    continue
                if "cmd" not in entry:
                    errors.append(f"{prefix} missing 'cmd' key (string or null)")
                else:
                    cmd_val = entry["cmd"]
                    if cmd_val is None:
                        detail = entry.get("detail")
                        if not isinstance(detail, str) or "未検証" not in detail:
                            errors.append(f"{prefix} with cmd=null must include '未検証' reason in 'detail'")
                    elif isinstance(cmd_val, str) and cmd_val.strip():
                        exit_code = entry.get("exit")
                        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
                            errors.append(f"{prefix}.exit must be an integer exit code")
                        detail = entry.get("detail")
                        if not isinstance(detail, str) or not detail.strip():
                            errors.append(f"{prefix}.detail must be a non-empty string")
                    else:
                        errors.append(f"{prefix}.cmd must be a non-empty string or null")

        for list_field in ("decisions_needed", "blockers", "commits"):
            if not isinstance(data.get(list_field), list):
                errors.append(f"'{list_field}' must be a list")

        if status == "needs_decision" and isinstance(data.get("decisions_needed"), list) and not data["decisions_needed"]:
            errors.append("status='needs_decision' requires at least one item in 'decisions_needed'")
        if status == "blocked" and isinstance(data.get("blockers"), list) and not data["blockers"]:
            errors.append("status='blocked' requires at least one item in 'blockers'")

    secret_hits = scan_secrets(raw_text, data)
    if secret_hits:
        errors.append(f"potential secret or local user path detected: {', '.join(secret_hits)}")

    return {
        "ok": len(errors) == 0,
        "path": str(file_path),
        "kind": kind,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_validate(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve() if args.repo_root else None
    all_ok = True
    results = []
    for raw in args.files:
        res = validate_exchange_file(Path(raw), repo_root=repo_root, skip_hash=args.skip_hash)
        results.append(res)
        if not res["ok"]:
            all_ok = False
    print(json.dumps(results if len(results) > 1 else results[0], ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def cmd_verify_inputs(args: argparse.Namespace) -> int:
    task_path = Path(args.task_file)
    repo_root = Path(args.repo_root).resolve() if args.repo_root else detect_repo_root(task_path)
    data = json.loads(task_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    _check_file_hash_list(data.get("inputs"), "inputs", repo_root, errors, skip_hash=False)
    output = {
        "ok": len(errors) == 0,
        "task_id": data.get("task_id"),
        "checked": len(data.get("inputs", [])) if isinstance(data.get("inputs"), list) else 0,
        "errors": errors,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0 if output["ok"] else 1


def cmd_hash(args: argparse.Namespace) -> int:
    repo_root = Path(args.repo_root).resolve() if args.repo_root else None
    out = []
    for raw in args.files:
        p = Path(raw).resolve()
        if not p.is_file():
            print(json.dumps({"ok": False, "error": f"file not found: {raw}"}, ensure_ascii=False), file=sys.stderr)
            return 1
        root = repo_root or detect_repo_root(p)
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            rel = p.name
        out.append({"path": rel, "sha256": compute_sha256(p)})
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_init_result(args: argparse.Namespace) -> int:
    task_path = Path(args.task)
    task = json.loads(task_path.read_text(encoding="utf-8"))
    scaffold = {
        "schema": SCHEMA_VERSION,
        "kind": "result",
        "task_id": task.get("task_id", ""),
        "from": args.sender,
        "status": args.status,
        "summary_ja": "TODO: 人間向け3行以内の要約",
        "artifacts": [],
        "metrics": {},
        "verification": [{"cmd": None, "detail": "未検証: 検証コマンドを実行して置換すること"}],
        "decisions_needed": [],
        "blockers": [],
        "commits": [],
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(scaffold, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "written": str(out_path), "task_id": scaffold["task_id"]}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Validate and build exchange/1 JSON task/result files.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate one or more .task.json / .result.json files.")
    p_val.add_argument("files", nargs="+", help="Path(s) to JSON files.")
    p_val.add_argument("--repo-root", help="Repository root for resolving relative inputs/artifacts paths.")
    p_val.add_argument("--skip-hash", action="store_true", help="Skip filesystem SHA-256 checks.")
    p_val.set_defaults(func=cmd_validate)

    p_vi = sub.add_parser("verify-inputs", help="Verify SHA-256 of all inputs listed in a .task.json file.")
    p_vi.add_argument("task_file", help="Path to .task.json file.")
    p_vi.add_argument("--repo-root", help="Repository root for resolving relative input paths.")
    p_vi.set_defaults(func=cmd_verify_inputs)

    p_hash = sub.add_parser("hash", help="Compute {path, sha256} entries for artifacts/inputs.")
    p_hash.add_argument("files", nargs="+", help="File(s) to hash.")
    p_hash.add_argument("--repo-root", help="Repository root for relative POSIX paths.")
    p_hash.set_defaults(func=cmd_hash)

    p_init = sub.add_parser("init-result", help="Scaffold a .result.json from a .task.json.")
    p_init.add_argument("--task", required=True, help="Input .task.json file.")
    p_init.add_argument("--out", required=True, help="Output .result.json file.")
    p_init.add_argument("--from", dest="sender", default="antigravity", help="Sender name (default: antigravity).")
    p_init.add_argument("--status", default="done", choices=sorted(VALID_STATUSES), help="Initial status.")
    p_init.set_defaults(func=cmd_init_result)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

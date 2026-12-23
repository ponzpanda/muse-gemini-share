#!/usr/bin/env python3
"""Writer-side helper for exchange/1 files (.task.json / .result.json).

Mirrors the D588/V gatekeeper rules (validate_exchange.py) so files are
schema-compliant by construction: the helper computes artifact SHA-256,
validates against the same rules, and refuses to write a non-conforming
file. Schema source: EXCHANGE_SCHEMA.md.

Library use:
    from exchange_write import write_result, write_task
    write_result("replies/review/2026-12-23-claude-x.result.json",
                 task_id="review-20261223-01", from_="Muse", status="done",
                 summary_ja="3行以内の要約",
                 artifacts=["inbox/review/some-file.md"],   # paths under root
                 metrics={"n": 8},
                 verification=[{"cmd": "python3 -m pytest", "exit": 0,
                                "detail": "8/8 PASS"}],
                 root=".", decisions_needed=[], blockers=[], commits=[])

CLI use:
    exchange_write.py check FILE... [--root DIR] [--strict-files]
Exit: 0 = all pass / written, 1 = validation failure, 2 = usage/IO error.
Secret matches are reported by pattern name + line only, never the value.
"""
import argparse, hashlib, json, os, re, sys

HEX64 = re.compile(r"^[0-9a-f]{64}$")
SECRET_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|github_pat_[A-Za-z0-9_]{20,}")),
    ("openai-style-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("api-key-assign", re.compile(r"(?i)(api[_-]?key|access[_-]?token|secret|password|passwd)\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']")),
    ("ntfy-topic-assign", re.compile(r"NTFY_TOPIC\s*[:=]\s*[\"'][^\"']+[\"']")),
]
STATUSES = ("done", "blocked", "needs_decision", "partial")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_summary(v, field, errs):
    if not isinstance(v, str) or not v.strip():
        errs.append(f"{field}: required non-empty string")
    elif len([l for l in v.splitlines() if l.strip()]) > 3:
        errs.append(f"{field}: exceeds 3 lines")


def _check_refs(refs, field, root, strict, errs, warns):
    if not isinstance(refs, list):
        errs.append(f"{field}: must be a list"); return
    for i, r in enumerate(refs):
        if not isinstance(r, dict) or not r.get("path"):
            errs.append(f"{field}[{i}]: missing path"); continue
        sha = r.get("sha256", "")
        if not HEX64.match(str(sha)):
            errs.append(f"{field}[{i}] ({r['path']}): sha256 must be 64 hex chars"); continue
        if root:
            p = os.path.join(root, r["path"])
            if os.path.isfile(p):
                if sha256_file(p) != sha:
                    errs.append(f"{field}[{i}] ({r['path']}): sha256 mismatch")
            elif strict:
                errs.append(f"{field}[{i}] ({r['path']}): file not found under root")
            else:
                warns.append(f"{field}[{i}] ({r['path']}): file not under root, hash unverified")


def validate_doc(doc, root=None, strict=False):
    """Same rules as the gatekeeper's validate_doc. Returns (errs, warns)."""
    errs, warns = [], []
    if not isinstance(doc, dict):
        return ["top level must be a JSON object"], warns
    if doc.get("v") == 2:
        for k in ("id", "p", "from", "st", "sum_ja", "findings", "metrics", "ver", "dec", "sha"):
            if k not in doc:
                errs.append(f"v2: missing key {k}")
        if doc.get("st") not in ("ok", "warn", "block", "need_dec"):
            errs.append("v2: st must be ok|warn|block|need_dec")
        _check_summary(doc.get("sum_ja"), "sum_ja", errs)
        for k in ("findings", "ver", "dec"):
            if k in doc and not isinstance(doc[k], list):
                errs.append(f"v2: {k} must be a list")
        if "metrics" in doc and not isinstance(doc["metrics"], dict):
            errs.append("v2: metrics must be an object")
        if "sha" in doc and not isinstance(doc["sha"], dict):
            errs.append("v2: sha must be an object")
        return errs, warns
    if doc.get("schema") != "exchange/1":
        errs.append("schema must be 'exchange/1' (or v:2 compact)")
    kind = doc.get("kind")
    if kind == "task":
        for k in ("task_id", "from", "to", "project", "created_at", "objective", "reply_to"):
            if not doc.get(k):
                errs.append(f"task: missing {k}")
        _check_summary(doc.get("summary_ja"), "summary_ja", errs)
        for k in ("constraints", "acceptance"):
            if not isinstance(doc.get(k), list):
                errs.append(f"task: {k} must be a list")
        if "inputs" in doc:
            _check_refs(doc["inputs"], "inputs", root, strict, errs, warns)
    elif kind == "result":
        for k in ("task_id", "from"):
            if not doc.get(k):
                errs.append(f"result: missing {k}")
        if doc.get("status") not in STATUSES:
            errs.append("result: status must be done|blocked|needs_decision|partial")
        _check_summary(doc.get("summary_ja"), "summary_ja", errs)
        _check_refs(doc.get("artifacts", []), "artifacts", root, strict, errs, warns)
        if not isinstance(doc.get("metrics", {}), dict):
            errs.append("result: metrics must be an object (raw values, with n/period)")
        ver = doc.get("verification")
        if not isinstance(ver, list) or not ver:
            errs.append("result: verification must be a non-empty list")
        else:
            for i, v in enumerate(ver):
                if not isinstance(v, dict) or "cmd" not in v:
                    errs.append(f"verification[{i}]: missing cmd (use null + detail if unverified)")
                elif v["cmd"] is not None and not isinstance(v.get("exit"), int):
                    errs.append(f"verification[{i}]: exit code (int) required")
                elif v["cmd"] is None and not v.get("detail"):
                    errs.append(f"verification[{i}]: unverified entry needs detail reason")
        for k in ("decisions_needed", "blockers"):
            if not isinstance(doc.get(k, []), list):
                errs.append(f"result: {k} must be a list")
    else:
        errs.append("kind must be task|result")
    return errs, warns


def _scan_secrets(raw):
    errs = []
    for name, pat in SECRET_PATTERNS:
        for m in pat.finditer(raw):
            line = raw.count("\n", 0, m.start()) + 1
            errs.append(f"secret-pattern {name} at line {line} (value withheld)")
    return errs


def _refs(paths, root):
    refs = []
    for p in paths or []:
        if isinstance(p, dict):
            refs.append(p)
        else:
            full = os.path.join(root, p) if root else p
            refs.append({"path": p, "sha256": sha256_file(full)})
    return refs


def _write(path, doc, root):
    raw = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    errs, warns = validate_doc(doc, root=root, strict=True)
    errs += _scan_secrets(raw)
    if errs:
        raise ValueError("refusing to write non-conforming exchange file:\n  "
                         + "\n  ".join(errs))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(raw)
    return path


def write_result(path, *, task_id, from_, status, summary_ja, artifacts=None,
                 metrics=None, verification=None, decisions_needed=None,
                 blockers=None, commits=None, root="."):
    doc = {
        "schema": "exchange/1",
        "kind": "result",
        "task_id": task_id,
        "from": from_,
        "status": status,
        "summary_ja": summary_ja,
        "artifacts": _refs(artifacts, root),
        "metrics": metrics or {},
        "verification": verification or [],
        "decisions_needed": decisions_needed or [],
        "blockers": blockers or [],
        "commits": commits or [],
    }
    return _write(path, doc, root)


def write_task(path, *, task_id, from_, to, project, created_at, summary_ja,
               objective, inputs=None, constraints=None, acceptance=None,
               reply_to=None, root="."):
    doc = {
        "schema": "exchange/1",
        "kind": "task",
        "task_id": task_id,
        "from": from_,
        "to": to,
        "project": project,
        "created_at": created_at,
        "summary_ja": summary_ja,
        "objective": objective,
        "inputs": _refs(inputs, root),
        "constraints": constraints or [],
        "acceptance": acceptance or [],
        "reply_to": reply_to or f"replies/{project}/",
    }
    return _write(path, doc, root)


def check_file(path, root=None, strict=False):
    try:
        raw = open(path, encoding="utf-8").read()
    except OSError as e:
        return [f"io: {e}"], []
    errs = _scan_secrets(raw)
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as e:
        return errs + [f"json parse: {e}"], []
    e2, w2 = validate_doc(doc, root=root, strict=strict)
    return errs + e2, w2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="validate existing exchange files (gatekeeper rules)")
    p_check.add_argument("files", nargs="+")
    p_check.add_argument("--root", default=None)
    p_check.add_argument("--strict-files", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "check":
        failed = 0
        for path in args.files:
            errs, warns = check_file(path, root=args.root, strict=args.strict_files)
            if errs:
                failed += 1
                print(f"FAIL {path}")
                for e in errs:
                    print(f"  error: {e}")
            else:
                print(f"PASS {path}")
            for w in warns:
                print(f"  warn: {w}")
        return 1 if failed else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

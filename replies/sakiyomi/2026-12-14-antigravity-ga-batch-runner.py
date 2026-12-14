#!/usr/bin/env python3
"""サキヨミ オフライン CPU マルチシード GA バッチランナー (USD 0 / LLM クォータ非消費)。

projects/sakiyomi-src/discovery-loop/preoos_ga.py の DeterministicRuleExplorer を
変更せずにラップし、複数 seed × regime × timeframe の決定的ジョブ行列を
ステートレスな cron チャンク単位で安全・原子的に分割実行する。

主な機能:
- --scorer-dir / SCORER_DIR / 相対パスによる scorer.py & preoos_ga.py 自動解決
- OHLCV-first (Coinbase デプロイ可能特徴量のみ) と all の特徴量サブセット切替
- 非ブロッキング flock ロック (--lock-file、Windows は msvcrt / フォールバック対応)
- 一時ファイル + os.replace() による原子的チェックポイント (ga_batch_state.json)
- scorer.canonical_hash によるジョブ横断重複排除 + results.jsonl 既存ハッシュ除外 (非破壊)
- exchange/1 互換サマリ出力 (ga_batch_summary.json)
- --dry-run / --synthetic-test モード完備
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.util
import json
import os
import sys
import tempfile
import time
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

try:
    import fcntl  # type: ignore
except ImportError:
    fcntl = None  # type: ignore

try:
    import msvcrt  # type: ignore
except ImportError:
    msvcrt = None  # type: ignore


# ---------------------------------------------------------------------------
# 定数・特徴量サブセット定義
# ---------------------------------------------------------------------------

DEFAULT_SEEDS: Tuple[int, ...] = (42, 43, 44, 45, 46, 47, 48, 49, 50, 51)
DEFAULT_REGIMES: Tuple[Optional[int], ...] = (0, 1, 2)
DEFAULT_TFS: Tuple[str, ...] = ("5m", "1m")

# Coinbase Worker で算出可能な OHLCV 系特徴量のみを優先許可するリスト。
# 現行 scorer.ALLOWED_FEATURES と preoos_ga.DeterministicRuleExplorer._build_active_catalog の
# 積集合でフィルタされるため、scorer.py 改変なしで Binance 専用先物/約定系列を除外できる。
OHLCV_DEPLOYABLE_FEATURES: Tuple[str, ...] = (
    "w1",
    "w5",
    "dir1_up",
    "dir5_up",
    "clv",
    "ret1m",
    "exhausted",
    "dir_agree",
    "sustained",
    "bb_z20",
    "vol_ratio",
    "ret_3m",
    "ret_5m",
    "regime_id",
    # 将来 scorer.ALLOWED_FEATURES 開放時に自動合流する Coinbase 互換 OHLCV 特徴量
    "ret1m_z60",
    "body_ratio",
    "wick_asym",
    "parkinson_ratio",
    "vol_rel20",
    "vwap_z20",
)

DEFAULT_MAX_STORED_CANDIDATES = 500
STATE_SCHEMA = "sakiyomi-ga-batch-state/1"


# ---------------------------------------------------------------------------
# モジュール解決・動的ロード
# ---------------------------------------------------------------------------


def resolve_scorer_dir(scorer_dir: Optional[str] = None) -> str:
    """scorer.py と preoos_ga.py の配置ディレクトリを解決する。"""
    if scorer_dir:
        return os.path.abspath(scorer_dir)
    env_dir = os.environ.get("SCORER_DIR")
    if env_dir:
        return os.path.abspath(env_dir)

    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        here,
        os.path.normpath(os.path.join(here, "..", "..", "projects", "sakiyomi-src", "discovery-loop")),
        os.path.normpath(os.path.join(os.getcwd(), "discovery-loop")),
        os.path.abspath(os.getcwd()),
    ]
    for cand in candidates:
        if os.path.exists(os.path.join(cand, "scorer.py")) and os.path.exists(os.path.join(cand, "preoos_ga.py")):
            return cand
    for cand in candidates:
        if os.path.exists(os.path.join(cand, "scorer.py")):
            return cand
    return candidates[1]


def _load_module_from_file(mod_name: str, file_path: str) -> Any:
    """指定パスから Python モジュールを明示ロードする。"""
    abs_path = os.path.abspath(file_path)
    existing = sys.modules.get(mod_name)
    if existing is not None and getattr(existing, "__file__", None):
        if os.path.abspath(existing.__file__) == abs_path:
            return existing
    spec = importlib.util.spec_from_file_location(mod_name, abs_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"failed to create module spec for {abs_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def load_modules(scorer_dir: Optional[str] = None) -> Tuple[str, Any, Any]:
    """scorer.py と preoos_ga.py を読み込んで (scorer_dir, scorer_mod, preoos_ga_mod) を返す。"""
    sdir = resolve_scorer_dir(scorer_dir)
    scorer_path = os.path.join(sdir, "scorer.py")
    if not os.path.exists(scorer_path):
        raise FileNotFoundError(f"scorer.py not found in {sdir}")

    if sdir not in sys.path:
        sys.path.insert(0, sdir)

    # features.py 等も同一ディレクトリから正しく読めるように確認
    features_path = os.path.join(sdir, "features.py")
    if os.path.exists(features_path):
        _load_module_from_file("features", features_path)
    scorer_mod = _load_module_from_file("scorer", scorer_path)

    preoos_path = os.path.join(sdir, "preoos_ga.py")
    if not os.path.exists(preoos_path):
        here = os.path.dirname(os.path.abspath(__file__))
        fallback_preoos = os.path.join(here, "2026-12-13-antigravity-preoos-ga.py")
        if os.path.exists(fallback_preoos):
            preoos_path = fallback_preoos
        else:
            raise FileNotFoundError(f"preoos_ga.py not found in {sdir}")
    preoos_mod = _load_module_from_file("preoos_ga", preoos_path)
    return sdir, scorer_mod, preoos_mod


# ---------------------------------------------------------------------------
# 引数パース・決定的ジョブ行列
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BatchJob:
    """決定的ジョブ行列の 1 単位 (tf × regime × seed × feature_subset)。"""

    tf: str
    regime: Optional[int]
    seed: int
    feature_subset: str

    @property
    def regime_label(self) -> str:
        return "any" if self.regime is None else str(self.regime)

    @property
    def job_key(self) -> str:
        return f"{self.tf}:{self.regime_label}:{self.seed}:{self.feature_subset}"


def _dedup_preserve_order(items: Sequence[Any]) -> List[Any]:
    out: List[Any] = []
    seen: Set[Any] = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def parse_seeds(raw: str) -> Tuple[int, ...]:
    tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    if not tokens:
        raise ValueError("at least one seed must be specified")
    return tuple(_dedup_preserve_order([int(tok) for tok in tokens]))


def parse_regimes(raw: str) -> Tuple[Optional[int], ...]:
    tokens = [tok.strip().lower() for tok in raw.split(",") if tok.strip()]
    if not tokens:
        raise ValueError("at least one regime must be specified")
    parsed: List[Optional[int]] = []
    for tok in tokens:
        if tok in ("any", "none", "all"):
            parsed.append(None)
        else:
            val = int(tok)
            if val not in (0, 1, 2):
                raise ValueError(f"regime must be 0, 1, 2, or any (got {tok!r})")
            parsed.append(val)
    return tuple(_dedup_preserve_order(parsed))


def parse_tfs(raw: str) -> Tuple[str, ...]:
    tokens = [tok.strip() for tok in raw.split(",") if tok.strip()]
    if not tokens:
        raise ValueError("at least one timeframe must be specified")
    for tok in tokens:
        if tok not in ("1m", "5m"):
            raise ValueError(f"timeframe must be 1m or 5m (got {tok!r})")
    return tuple(_dedup_preserve_order(tokens))


def build_job_matrix(
    seeds: Sequence[int] = DEFAULT_SEEDS,
    regimes: Sequence[Optional[int]] = DEFAULT_REGIMES,
    tfs: Sequence[str] = DEFAULT_TFS,
    feature_subset: str = "ohlcv",
) -> List[BatchJob]:
    """決定的ジョブ行列を生成する。

    seed を外周、tf・regime を内周にすることで、初期の短時間チャンクでも
    全 timeframe / 全 regime を均等に先行カバーできる。
    """
    if feature_subset not in ("all", "ohlcv"):
        raise ValueError(f"feature_subset must be 'all' or 'ohlcv' (got {feature_subset!r})")
    jobs: List[BatchJob] = []
    for seed in seeds:
        for tf in tfs:
            for regime in regimes:
                jobs.append(BatchJob(tf=tf, regime=regime, seed=int(seed), feature_subset=feature_subset))
    return jobs


# ---------------------------------------------------------------------------
# 非ブロッキングロック & 原子的ファイル永続化
# ---------------------------------------------------------------------------


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@contextmanager
def nonblocking_file_lock(lock_path: Optional[str]) -> Iterator[bool]:
    """重複 cron 起動を防止する非ブロッキング排他ロック。

    取得できた場合は True、別プロセスが保持中の場合は False を yield する。
    Windows 環境では msvcrt.locking を使用し、未対応環境では安全にフォールバックする。
    """
    if not lock_path:
        yield True
        return

    abs_lock = os.path.abspath(lock_path)
    parent = os.path.dirname(abs_lock)
    if parent:
        os.makedirs(parent, exist_ok=True)

    f = open(abs_lock, "a+", encoding="utf-8")
    locked_posix = False
    locked_win = False
    try:
        if fcntl is not None:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked_posix = True
            except OSError:
                yield False
                return
        elif msvcrt is not None:
            try:
                f.seek(0, os.SEEK_END)
                if f.tell() == 0:
                    f.write("0")
                    f.flush()
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                locked_win = True
            except OSError:
                yield False
                return

        yield True
    finally:
        if locked_posix and fcntl is not None:
            try:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        elif locked_win and msvcrt is not None:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        f.close()


def atomic_write_json(target_path: str, payload: Any) -> None:
    """同一ディレクトリの一時ファイル経由で原子的 JSON 書込を行う (tmp + fsync + os.replace)。"""
    abs_target = os.path.abspath(target_path)
    parent = os.path.dirname(abs_target) or "."
    os.makedirs(parent, exist_ok=True)
    base = os.path.basename(abs_target)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=f".{base}.",
            suffix=".tmp",
            delete=False,
            newline="\n",
        ) as tf:
            tmp_path = tf.name
            json.dump(payload, tf, ensure_ascii=False, indent=2)
            tf.write("\n")
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_path, abs_target)
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def load_state(state_path: Optional[str]) -> Dict[str, Any]:
    """チェックポイント状態を読み込む (未存在時は初期状態を返す)。"""
    if state_path and os.path.exists(state_path):
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("schema", STATE_SCHEMA)
            data.setdefault("completed_jobs", {})
            data.setdefault("candidates_by_hash", {})
            return data
    return {
        "schema": STATE_SCHEMA,
        "created_at": _utc_now_iso(),
        "updated_at": _utc_now_iso(),
        "completed_jobs": {},
        "candidates_by_hash": {},
    }


# ---------------------------------------------------------------------------
# 候補正規化・重複排除・ランキング・サマリ構築
# ---------------------------------------------------------------------------


def _candidate_to_record(
    cand: Dict[str, Any],
    job: BatchJob,
    scorer_mod: Any,
) -> Dict[str, Any]:
    """preoos_ga の finalist 1 件を状態保存・サマリ用の軽量レコードへ変換する。"""
    rule = dict(cand["rule"])
    rule_hash = cand.get("rule_hash") or scorer_mod.canonical_hash(rule)
    preoos = cand["preoos"]
    train = preoos["train"]
    preval = preoos["preval"]
    full = preoos["full"]
    plateau = cand["plateau"]
    overlap = cand["overlap"]

    fitness = float(cand["fitness"])
    marginal_night = float(overlap.get("marginal_night_cooldown_per_day", 0.0))
    # 適応度 + 19-24 JST 夜間純増発火 (日次4回で上限飽和のタイブレーク重み)
    rank_score = fitness + 0.02 * min(1.0, max(0.0, marginal_night) / 4.0)

    return {
        "rule": rule,
        "rule_hash": str(rule_hash),
        "tf": str(rule["tf"]),
        "feature_subset": job.feature_subset,
        "origin": str(cand.get("origin", "")),
        "first_job_key": job.job_key,
        "seen_in_jobs": [job.job_key],
        "fitness": round(fitness, 6),
        "rank_score": round(rank_score, 6),
        "preoos_pass": bool(preoos.get("preoos_pass", False)),
        "verdict": str(preoos.get("verdict", "")),
        "train_n": int(train.get("n", 0)),
        "train_wins": int(train.get("wins", 0)),
        "train_wr": train.get("winrate"),
        "train_perm_p95": train.get("perm_p95"),
        "train_perm_pass": bool(train.get("perm_pass", False)),
        "preval_n": int(preval.get("n", 0)),
        "preval_wins": int(preval.get("wins", 0)),
        "preval_wr": preval.get("winrate"),
        "full_n": int(full.get("n", 0)),
        "full_wr": full.get("winrate"),
        "full_discovery_pass": bool(full.get("discovery_pass", False)),
        "active_months": int(preoos.get("active_months", 0)),
        "max_month_share": float(full.get("max_month_share", 0.0)),
        "plateau_pass": bool(plateau.get("plateau_pass", False)),
        "plateau_min_wr": plateau.get("min_winrate"),
        "plateau_mean_wr": plateau.get("mean_winrate"),
        "jaccard_bar": float(overlap.get("jaccard_bar", 0.0)),
        "jaccard_cooldown": float(overlap.get("jaccard_cooldown", 0.0)),
        "is_twin": bool(overlap.get("is_twin", False)),
        "marginal_unique_cooldown": int(overlap.get("marginal_unique_cooldown", 0)),
        "marginal_night_cooldown_per_day": round(marginal_night, 4),
        "cand_night_fires_per_day": round(float(overlap.get("cand_night_fires_per_day", 0.0)), 4),
    }


def _candidate_sort_key(rec: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        0 if rec.get("preoos_pass") else 1,
        0 if rec.get("plateau_pass") else 1,
        0 if not rec.get("is_twin") else 1,
        -float(rec.get("rank_score", rec.get("fitness", -999.0))),
        -float(rec.get("marginal_night_cooldown_per_day", 0.0)),
        str(rec.get("rule_hash", "")),
    )


def _merge_candidates(
    candidates_by_hash: Dict[str, Dict[str, Any]],
    new_records: Sequence[Dict[str, Any]],
    results_seen: Set[str],
    max_stored: int = DEFAULT_MAX_STORED_CANDIDATES,
) -> None:
    """canonical_hash で重複排除しつつ候補辞書を更新する (results.jsonl 既存ハッシュは除外)。"""
    # 既存 results.jsonl が外部で更新された場合も含め、既出ハッシュを除外
    for h in list(candidates_by_hash.keys()):
        if h in results_seen:
            del candidates_by_hash[h]

    for rec in new_records:
        h = rec["rule_hash"]
        if h in results_seen:
            continue
        existing = candidates_by_hash.get(h)
        if existing is None:
            candidates_by_hash[h] = rec
        else:
            seen_jobs = list(existing.get("seen_in_jobs", []))
            for jk in rec.get("seen_in_jobs", []):
                if jk not in seen_jobs:
                    seen_jobs.append(jk)
            if float(rec.get("rank_score", -999.0)) > float(existing.get("rank_score", -999.0)):
                updated = dict(rec)
                updated["first_job_key"] = existing.get("first_job_key", rec["first_job_key"])
                updated["seen_in_jobs"] = seen_jobs
                candidates_by_hash[h] = updated
            else:
                existing["seen_in_jobs"] = seen_jobs

    if len(candidates_by_hash) > max_stored:
        ordered = sorted(candidates_by_hash.values(), key=_candidate_sort_key)
        keep: Dict[str, Dict[str, Any]] = {}
        for rec in ordered:
            if rec.get("preoos_pass") or len(keep) < max_stored:
                keep[rec["rule_hash"]] = rec
        candidates_by_hash.clear()
        candidates_by_hash.update(keep)


def build_summary(
    state: Dict[str, Any],
    matrix: Sequence[BatchJob],
    results_seen: Set[str],
    feature_subset: str,
    jobs_executed_this_run: int,
    top_n: int = 20,
    scorer_dir: Optional[str] = None,
    data_path: Optional[str] = None,
) -> Dict[str, Any]:
    """exchange/1 互換のサマリ JSON を生成する。"""
    completed_map = state.get("completed_jobs", {})
    matrix_keys = [j.job_key for j in matrix]
    completed_matrix = [completed_map[k] for k in matrix_keys if k in completed_map]

    completed_count = len(completed_matrix)
    total_jobs = len(matrix)
    remaining_jobs = max(0, total_jobs - completed_count)
    total_evals = int(sum(int(j.get("evals", 0)) for j in completed_matrix))
    total_elapsed = float(sum(float(j.get("elapsed_sec", 0.0)) for j in completed_matrix))
    evals_per_sec = round(total_evals / total_elapsed, 2) if total_elapsed > 0 else 0.0

    raw_cands = [
        c for h, c in state.get("candidates_by_hash", {}).items()
        if h not in results_seen
    ]
    ranked = sorted(raw_cands, key=_candidate_sort_key)

    preoos_pass_unique = sum(1 for c in ranked if c.get("preoos_pass"))
    recommended = [
        c for c in ranked
        if c.get("preoos_pass") and c.get("plateau_pass") and not c.get("is_twin")
    ]
    train_wrs = [float(c["train_wr"]) for c in ranked if c.get("train_wr") is not None]
    preval_wrs = [float(c["preval_wr"]) for c in ranked if c.get("preval_wr") is not None]

    status = "done" if completed_count == total_jobs else "partial"
    summary_ja = (
        f"オフラインCPU GAバッチ {completed_count}/{total_jobs} ジョブ完了 "
        f"(今回+{jobs_executed_this_run}, 累計{total_evals}評価, {evals_per_sec:.1f} eval/s)。"
        f"Pre-OOS通過ユニーク候補 {preoos_pass_unique}件 / 推奨 {len(recommended)}件。"
    )

    return {
        "schema": "exchange/1",
        "kind": "result",
        "task_id": "sakiyomi-ga-batch",
        "from": "antigravity-ga-batch-runner",
        "status": status,
        "generated_at": _utc_now_iso(),
        "summary_ja": summary_ja,
        "artifacts": [],
        "metrics": {
            "completed_jobs": completed_count,
            "total_jobs": total_jobs,
            "remaining_jobs": remaining_jobs,
            "progress_ratio": round(completed_count / total_jobs, 4) if total_jobs > 0 else 1.0,
            "jobs_executed_this_run": int(jobs_executed_this_run),
            "total_evals": total_evals,
            "total_elapsed_sec": round(total_elapsed, 4),
            "evals_per_sec": evals_per_sec,
            "preoos_pass_unique_count": preoos_pass_unique,
            "recommended_unique_count": len(recommended),
            "unique_candidates_count": len(ranked),
            "results_seen_hashes_excluded": len(results_seen),
            "feature_subset": feature_subset,
            "best_train_wr": round(max(train_wrs), 6) if train_wrs else None,
            "best_preval_wr": round(max(preval_wrs), 6) if preval_wrs else None,
        },
        "top_candidates": ranked[: max(1, top_n)],
        "recommended_rules": [c["rule"] for c in recommended[: max(1, top_n)]],
        "verification": [
            {
                "cmd": f"ga-batch-runner (subset={feature_subset}, scorer_dir={scorer_dir or 'auto'})",
                "exit": 0,
                "detail": f"data={data_path or 'in-memory'}, completed={completed_count}/{total_jobs}",
            }
        ],
        "decisions_needed": [],
        "blockers": [],
    }


# ---------------------------------------------------------------------------
# バッチ実行エンジン
# ---------------------------------------------------------------------------


def _allowed_features_for_subset(
    feature_subset: str,
    scorer_mod: Any,
    preoos_mod: Any,
) -> Tuple[Optional[Tuple[str, ...]], List[str]]:
    grid_keys = set(getattr(preoos_mod, "DEFAULT_FEATURE_GRID", {}).keys())
    scorer_allowed = set(getattr(scorer_mod, "ALLOWED_FEATURES", ()))
    if feature_subset == "ohlcv":
        active = sorted((scorer_allowed & set(OHLCV_DEPLOYABLE_FEATURES)) & grid_keys)
        return OHLCV_DEPLOYABLE_FEATURES, active
    active = sorted(scorer_allowed & grid_keys)
    return None, active


def run_batch(
    *,
    scorer_mod: Any,
    preoos_mod: Any,
    matrix: Sequence[BatchJob],
    feats: Optional[Dict[str, Any]] = None,
    data_path: Optional[str] = None,
    results_path: Optional[str] = None,
    no_results_dedup: bool = False,
    state_file: str = "ga_batch_state.json",
    summary_out: str = "ga_batch_summary.json",
    lock_file: Optional[str] = None,
    max_evals: int = 2000,
    pop_size: int = 32,
    generations: int = 20,
    grid_max_seeds: int = 150,
    top_k: int = 10,
    top_summary: int = 20,
    max_wall_sec: float = 480.0,
    max_jobs: int = 0,
    preoos_cfg: Optional[Any] = None,
    scorer_dir: Optional[str] = None,
    run_start_monotonic: Optional[float] = None,
) -> Tuple[bool, Dict[str, Any]]:
    """ジョブ行列のうち未完了分を予算内で実行し、(acquired_lock, summary) を返す。"""
    t_run_start = run_start_monotonic if run_start_monotonic is not None else time.monotonic()

    with nonblocking_file_lock(lock_file) as acquired:
        if not acquired:
            return False, {
                "mode": "locked",
                "status": "skipped_locked",
                "lock_file": os.path.abspath(lock_file) if lock_file else None,
            }

        res_path = None if no_results_dedup else (results_path or getattr(scorer_mod, "RESULTS", None))
        results_seen: Set[str] = preoos_mod.load_seen_hashes(res_path, scorer_mod)

        state = load_state(state_file)
        completed_jobs: Dict[str, Any] = state["completed_jobs"]
        candidates_by_hash: Dict[str, Dict[str, Any]] = state["candidates_by_hash"]

        pending = [job for job in matrix if job.job_key not in completed_jobs]
        jobs_executed = 0

        should_load_feats = bool(pending) and (
            max_wall_sec <= 0 or (time.monotonic() - t_run_start) < max_wall_sec
        )
        loaded_feats = feats
        if loaded_feats is None and should_load_feats:
            dpath = data_path or getattr(scorer_mod, "DATA", None)
            if not dpath or not os.path.exists(dpath):
                raise FileNotFoundError(f"discovery data not found: {dpath}")
            with open(dpath, "r", encoding="utf-8") as f:
                rows = json.load(f)
            loaded_feats = scorer_mod.F.build_features(rows)

        p_cfg = preoos_cfg if preoos_cfg is not None else preoos_mod.PreOOSConfig()

        for job in pending:
            if max_jobs > 0 and jobs_executed >= max_jobs:
                break
            if max_wall_sec > 0 and (time.monotonic() - t_run_start) >= max_wall_sec:
                break

            assert loaded_feats is not None
            allowed_feats, _ = _allowed_features_for_subset(job.feature_subset, scorer_mod, preoos_mod)
            exp_cfg = preoos_mod.ExplorerConfig(
                seed=job.seed,
                tfs=(job.tf,),
                target_regime=job.regime,
                allowed_features=allowed_feats,
                grid_max_seeds=grid_max_seeds,
                pop_size=pop_size,
                generations=generations,
                max_evals=max_evals,
                top_k_finalists=top_k,
                preoos=p_cfg,
                rule_id_prefix=f"GA-{job.feature_subset.upper()}-{job.tf}-r{job.regime_label}",
            )
            seen_for_job = results_seen | set(candidates_by_hash.keys())
            explorer = preoos_mod.DeterministicRuleExplorer(scorer_mod, exp_cfg)
            report = explorer.run(loaded_feats, seen_hashes=seen_for_job)

            cands = report.get("candidates", [])
            train_wrs = [
                float(c["preoos"]["train"]["winrate"])
                for c in cands
                if c["preoos"]["train"].get("winrate") is not None
            ]
            preval_wrs = [
                float(c["preoos"]["preval"]["winrate"])
                for c in cands
                if c["preoos"]["preval"].get("winrate") is not None
            ]
            fitness_vals = [float(c["fitness"]) for c in cands]
            meta = report.get("meta", {})

            completed_jobs[job.job_key] = {
                "job_key": job.job_key,
                "tf": job.tf,
                "regime": job.regime,
                "seed": job.seed,
                "feature_subset": job.feature_subset,
                "completed_at": _utc_now_iso(),
                "evals": int(meta.get("evaluated_count", 0)),
                "unique_hashes_evaluated": int(meta.get("unique_hashes_evaluated", 0)),
                "skipped_duplicates": int(meta.get("skipped_duplicates", 0)),
                "skipped_invalid": int(meta.get("skipped_invalid", 0)),
                "elapsed_sec": float(meta.get("elapsed_sec", 0.0)),
                "preoos_pass_count": sum(1 for c in cands if c["preoos"].get("preoos_pass")),
                "recommended_count": len(report.get("recommended_rules", [])),
                "best_train_wr": round(max(train_wrs), 6) if train_wrs else None,
                "best_preval_wr": round(max(preval_wrs), 6) if preval_wrs else None,
                "best_fitness": round(max(fitness_vals), 6) if fitness_vals else None,
            }

            new_records = [_candidate_to_record(c, job, scorer_mod) for c in cands]
            _merge_candidates(candidates_by_hash, new_records, results_seen)

            state["updated_at"] = _utc_now_iso()
            atomic_write_json(state_file, state)
            jobs_executed += 1

        # 未実行でも results.jsonl 変更等に合わせて状態・サマリを整合化
        _merge_candidates(candidates_by_hash, (), results_seen)
        if not os.path.exists(state_file):
            state["updated_at"] = _utc_now_iso()
            atomic_write_json(state_file, state)

        subset_label = matrix[0].feature_subset if matrix else "ohlcv"
        summary = build_summary(
            state=state,
            matrix=matrix,
            results_seen=results_seen,
            feature_subset=subset_label,
            jobs_executed_this_run=jobs_executed,
            top_n=top_summary,
            scorer_dir=scorer_dir,
            data_path=data_path or getattr(scorer_mod, "DATA", None),
        )
        atomic_write_json(summary_out, summary)
        return True, summary


# ---------------------------------------------------------------------------
# CLI エントリポイント
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="サキヨミ オフライン CPU マルチシード GA バッチランナー (preoos_ga.py ラッパー)",
    )
    ap.add_argument("--scorer-dir", default=None, help="scorer.py & preoos_ga.py のディレクトリ (未指定時は SCORER_DIR または相対探索)")
    ap.add_argument("--data", default=None, help="発見窓 JSON パス (未指定時は scorer.DATA)")
    ap.add_argument("--results", default=None, help="重複排除用 results.jsonl パス (未指定時は scorer.RESULTS、読み取り専用)")
    ap.add_argument("--no-results-dedup", action="store_true", help="results.jsonl からの既存ハッシュ除外を無効化")

    ap.add_argument("--seeds", default=",".join(str(s) for s in DEFAULT_SEEDS), help="カンマ区切り乱数シード (既定: 42..51 の10個)")
    ap.add_argument("--regimes", default="0,1,2", help="カンマ区切りレジーム (0,1,2 または any; 既定: 0,1,2)")
    ap.add_argument("--tfs", default="5m,1m", help="カンマ区切りタイムフレーム (既定: 5m,1m)")
    ap.add_argument("--feature-subset", choices=("all", "ohlcv"), default="ohlcv", help="特徴量サブセット (ohlcv=Coinbase展開可能優先 / all=全許可; 既定: ohlcv)")

    ap.add_argument("--max-evals", type=int, default=2000, help="1ジョブあたり最大評価回数 (既定: 2000)")
    ap.add_argument("--pop-size", type=int, default=32, help="GA 集団サイズ (既定: 32)")
    ap.add_argument("--generations", type=int, default=20, help="GA 世代数 (既定: 20)")
    ap.add_argument("--grid-max-seeds", type=int, default=150, help="1ジョブあたりグリッドシード上限 (既定: 150)")
    ap.add_argument("--top-k", type=int, default=10, help="1ジョブあたり Pre-OOS/プラトー精査上位候補数 (既定: 10)")
    ap.add_argument("--top-summary", type=int, default=20, help="サマリに含める上位候補数 (既定: 20)")

    ap.add_argument("--max-wall-sec", type=float, default=480.0, help="1チャンクの壁時計時間上限秒 (0=無制限, 既定: 480)")
    ap.add_argument("--max-jobs", type=int, default=0, help="1チャンクの最大ジョブ数 (0=時間上限まで無制限, 既定: 0)")
    ap.add_argument("--lock-file", default="ga_batch.lock", help="非ブロッキング排他ロックファイル (空文字で無効)")
    ap.add_argument("--state-file", default="ga_batch_state.json", help="原子的チェックポイント JSON パス")
    ap.add_argument("--summary-out", default="ga_batch_summary.json", help="exchange/1 互換サマリ JSON 出力パス")

    ap.add_argument("--train-start", default="2026-01-01T00:00:00Z", help="Train 開始 UTC ISO")
    ap.add_argument("--train-end", default="2026-07-01T00:00:00Z", help="Train 終了 UTC ISO")
    ap.add_argument("--embargo-hours", type=float, default=24.0, help="Embargo 時間 (既定: 24.0h)")
    ap.add_argument("--val-end", default="2026-09-01T00:00:00Z", help="Pre-Val 終了 UTC ISO")
    ap.add_argument("--train-min-wr", type=float, default=0.65, help="Train 最低勝率 (既定: 0.65)")
    ap.add_argument("--train-min-n", type=int, default=70, help="Train 最低発火数 (既定: 70)")
    ap.add_argument("--val-min-wr", type=float, default=0.62, help="Pre-Val 最低勝率 (既定: 0.62)")
    ap.add_argument("--val-min-n", type=int, default=20, help="Pre-Val 最低発火数 (既定: 20)")

    ap.add_argument("--dry-run", action="store_true", help="ジョブ行列・完了数・モジュール接続のみ検証して終了")
    ap.add_argument("--synthetic-test", action="store_true", help="合成データで2ジョブ高速自己検証 (<3秒) を実行")
    return ap


def _validate_numeric_args(args: argparse.Namespace) -> None:
    if args.max_evals < 1:
        raise ValueError("--max-evals must be >= 1")
    if args.pop_size < 2:
        raise ValueError("--pop-size must be >= 2")
    if args.generations < 0:
        raise ValueError("--generations must be >= 0")
    if args.grid_max_seeds < 1:
        raise ValueError("--grid-max-seeds must be >= 1")
    if args.top_k < 1:
        raise ValueError("--top-k must be >= 1")
    if args.top_summary < 1:
        raise ValueError("--top-summary must be >= 1")
    if args.max_wall_sec < 0:
        raise ValueError("--max-wall-sec must be >= 0")
    if args.max_jobs < 0:
        raise ValueError("--max-jobs must be >= 0")


def main(argv: Optional[Sequence[str]] = None) -> int:
    run_start = time.monotonic()
    ap = build_arg_parser()
    args = ap.parse_args(argv)
    _validate_numeric_args(args)

    sdir, scorer_mod, preoos_mod = load_modules(args.scorer_dir)

    if args.synthetic_test:
        t0 = time.perf_counter()
        feats, syn_preoos = preoos_mod.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
        syn_matrix = build_job_matrix(
            seeds=(42, 43),
            regimes=(0,),
            tfs=("5m",),
            feature_subset="ohlcv",
        )
        with tempfile.TemporaryDirectory(prefix="ga_batch_syn_") as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")
            lock_path = os.path.join(tmpdir, "batch.lock")
            acquired, summary = run_batch(
                scorer_mod=scorer_mod,
                preoos_mod=preoos_mod,
                matrix=syn_matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=lock_path,
                max_evals=100,
                pop_size=16,
                generations=5,
                grid_max_seeds=35,
                top_k=5,
                top_summary=5,
                max_wall_sec=0.0,
                max_jobs=0,
                preoos_cfg=syn_preoos,
                scorer_dir=sdir,
            )
            elapsed = round(time.perf_counter() - t0, 4)
            m = summary.get("metrics", {})
            top = summary.get("top_candidates", [None])[0]
            ok = (
                acquired
                and m.get("completed_jobs") == 2
                and m.get("total_jobs") == 2
                and m.get("preoos_pass_unique_count", 0) >= 1
                and top is not None
                and top.get("preoos_pass") is True
                and top.get("plateau_pass") is True
            )
            out = {
                "mode": "synthetic_test",
                "elapsed_sec": elapsed,
                "status": "PASS" if ok else "FAIL",
                "metrics": m,
                "top_candidate": {
                    "rule_hash": top["rule_hash"],
                    "rule": top["rule"],
                    "train_wr": top["train_wr"],
                    "train_n": top["train_n"],
                    "preval_wr": top["preval_wr"],
                    "preval_n": top["preval_n"],
                    "plateau_pass": top["plateau_pass"],
                    "marginal_night_cooldown_per_day": top["marginal_night_cooldown_per_day"],
                } if top else None,
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0 if ok else 1

    seeds = parse_seeds(args.seeds)
    regimes = parse_regimes(args.regimes)
    tfs = parse_tfs(args.tfs)
    matrix = build_job_matrix(
        seeds=seeds,
        regimes=regimes,
        tfs=tfs,
        feature_subset=args.feature_subset,
    )

    if args.dry_run:
        data_path = args.data or getattr(scorer_mod, "DATA", None)
        res_path = None if args.no_results_dedup else (args.results or getattr(scorer_mod, "RESULTS", None))
        seen = preoos_mod.load_seen_hashes(res_path, scorer_mod)
        state = load_state(args.state_file)
        completed_keys = set(state.get("completed_jobs", {}).keys())
        all_keys = [j.job_key for j in matrix]
        remaining_keys = [k for k in all_keys if k not in completed_keys]
        _, active_feats = _allowed_features_for_subset(args.feature_subset, scorer_mod, preoos_mod)
        out = {
            "mode": "dry_run",
            "scorer_dir": sdir,
            "scorer_file": os.path.abspath(scorer_mod.__file__),
            "preoos_ga_file": os.path.abspath(preoos_mod.__file__),
            "scorer_supports_symmetric": preoos_mod.supports_symmetric(scorer_mod),
            "data_path": data_path,
            "data_exists": bool(data_path and os.path.exists(data_path)),
            "results_path": res_path,
            "existing_seen_hashes": len(seen),
            "feature_subset": args.feature_subset,
            "active_allowed_features": active_feats,
            "total_jobs": len(all_keys),
            "already_completed": len(all_keys) - len(remaining_keys),
            "remaining_count": len(remaining_keys),
            "job_matrix": all_keys,
            "remaining_jobs": remaining_keys,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    preoos_cfg = preoos_mod.PreOOSConfig(
        train_start_ms=preoos_mod.parse_utc_iso_ms(args.train_start),
        train_end_ms=preoos_mod.parse_utc_iso_ms(args.train_end),
        embargo_ms=int(round(args.embargo_hours * preoos_mod.MS_PER_HOUR)),
        val_end_ms=preoos_mod.parse_utc_iso_ms(args.val_end) if args.val_end else None,
        train_min_wr=args.train_min_wr,
        train_min_n=args.train_min_n,
        val_min_wr=args.val_min_wr,
        val_min_n=args.val_min_n,
    )

    lock_arg = args.lock_file if args.lock_file else None
    acquired, summary = run_batch(
        scorer_mod=scorer_mod,
        preoos_mod=preoos_mod,
        matrix=matrix,
        data_path=args.data,
        results_path=args.results,
        no_results_dedup=args.no_results_dedup,
        state_file=args.state_file,
        summary_out=args.summary_out,
        lock_file=lock_arg,
        max_evals=args.max_evals,
        pop_size=args.pop_size,
        generations=args.generations,
        grid_max_seeds=args.grid_max_seeds,
        top_k=args.top_k,
        top_summary=args.top_summary,
        max_wall_sec=args.max_wall_sec,
        max_jobs=args.max_jobs,
        preoos_cfg=preoos_cfg,
        scorer_dir=sdir,
        run_start_monotonic=run_start,
    )
    if not acquired:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    compact = {
        "schema": summary["schema"],
        "status": summary["status"],
        "metrics": summary["metrics"],
        "top_candidates": [
            {
                "rule_hash": c["rule_hash"],
                "tf": c["tf"],
                "preoos_pass": c["preoos_pass"],
                "plateau_pass": c["plateau_pass"],
                "is_twin": c["is_twin"],
                "train_wr": c["train_wr"],
                "train_n": c["train_n"],
                "preval_wr": c["preval_wr"],
                "preval_n": c["preval_n"],
                "marginal_night_cooldown_per_day": c["marginal_night_cooldown_per_day"],
                "fitness": c["fitness"],
            }
            for c in summary["top_candidates"][:5]
        ],
    }
    print(json.dumps(compact, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

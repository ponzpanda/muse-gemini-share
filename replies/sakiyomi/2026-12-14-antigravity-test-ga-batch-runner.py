#!/usr/bin/env python3
"""2026-12-14-antigravity-ga-batch-runner.py の包括的単体テスト (Python 3.14 + numpy)。

使い方:
  python.exe -B -W error 2026-12-14-antigravity-test-ga-batch-runner.py

検証項目:
1. モジュール解決 (--scorer-dir / SCORER_DIR / discovery-loop 同居コピー配置)
2. 決定的ジョブ行列生成 (既定 10 seeds * 3 regimes * 2 tfs = 60 ジョブ・決定的順序)
3. チェックポイント / 再開冪等性 (1回目で2ジョブ実行 -> 2回目でジョブ3から再開しジョブ1-2を重複実行しない)
4. --max-wall-sec / --max-jobs による有界終了 (exit 0) と原子的状態永続化 (.tmp 残存なし)
5. canonical_hash によるジョブ横断重複排除 + results.jsonl seen_hashes 除外 (results.jsonl 非改変)
6. --feature-subset ohlcv による Coinbase 展開可能特徴量のみへの制限
7. 非ブロッキング排他ロック (--lock-file) による重複起動の安全終了 (exit 0)
8. --dry-run / --synthetic-test CLI の exit 0 完走と exchange/1 互換サマリ
9. 外部ネットワーク通信ゼロ・ホールドアウト参照ゼロ
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_RUNNER_PATH = os.path.join(_HERE, "2026-12-14-antigravity-ga-batch-runner.py")
_DEFAULT_SCORER_DIR = os.path.normpath(
    os.path.join(_HERE, "..", "..", "projects", "sakiyomi-src", "discovery-loop")
)
_SCORER_DIR = os.environ.get("SCORER_DIR", _DEFAULT_SCORER_DIR)


def _load_runner_module():
    spec = importlib.util.spec_from_file_location("ga_batch_runner", _RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ga_batch_runner"] = mod
    spec.loader.exec_module(mod)
    return mod


R = _load_runner_module()
_, S, G = R.load_modules(_SCORER_DIR)


def _make_mini_discovery_rows(n_bars: int = 1600, start_ms: int = 1767225600000) -> list:
    """build_features(rows) で処理可能な 6列 OHLCV 合成ローソク足を生成する。"""
    rng = np.random.default_rng(77)
    rows = []
    close = 100_000.0
    for i in range(n_bars):
        ts = start_ms - 300 * 60_000 + i * 60_000
        step = float(rng.choice([-40.0, 40.0]))
        o = close
        c = max(1000.0, o + step)
        h = max(o, c) + 25.0
        lo = min(o, c) - 25.0
        vol = float(rng.uniform(5.0, 25.0))
        rows.append([ts, o, h, lo, c, vol])
        close = c
    return rows


class TestModuleResolutionAndMatrix(unittest.TestCase):
    """モジュール解決と決定的ジョブ行列 (10*3*2=60) の検証。"""

    def test_default_job_matrix_60_deterministic(self):
        m1 = R.build_job_matrix()
        m2 = R.build_job_matrix(
            seeds=R.parse_seeds("42,43,44,45,46,47,48,49,50,51"),
            regimes=R.parse_regimes("0,1,2"),
            tfs=R.parse_tfs("5m,1m"),
            feature_subset="ohlcv",
        )
        self.assertEqual(len(m1), 60)
        self.assertEqual([j.job_key for j in m1], [j.job_key for j in m2])
        self.assertEqual(len({j.job_key for j in m1}), 60)
        self.assertEqual(m1[0].job_key, "5m:0:42:ohlcv")
        self.assertEqual(m1[5].job_key, "1m:2:42:ohlcv")
        self.assertEqual(m1[-1].job_key, "1m:2:51:ohlcv")

    def test_module_resolution_copied_into_discovery_loop_dir(self):
        with tempfile.TemporaryDirectory(prefix="ga_mod_res_") as tmpdir:
            for fname in ("scorer.py", "features.py", "preoos_ga.py"):
                shutil.copy2(os.path.join(_SCORER_DIR, fname), os.path.join(tmpdir, fname))
            copied_runner = os.path.join(tmpdir, "ga_batch_runner.py")
            shutil.copy2(_RUNNER_PATH, copied_runner)

            env = dict(os.environ)
            env.pop("SCORER_DIR", None)
            proc = subprocess.run(
                [sys.executable, "-B", "-W", "error", copied_runner, "--dry-run"],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(os.path.abspath(payload["scorer_dir"]), os.path.abspath(tmpdir))
            self.assertEqual(payload["total_jobs"], 60)
            self.assertEqual(payload["remaining_count"], 60)


class TestCheckpointResumeAndBounds(unittest.TestCase):
    """チェックポイント/再開冪等性・時間/ジョブ上限・原子的永続化の検証。"""

    def test_checkpoint_resume_idempotency_and_no_duplicate_work(self):
        feats, syn_cfg = G.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
        matrix = R.build_job_matrix(seeds=(42, 43, 44, 45), regimes=(0,), tfs=("5m",), feature_subset="ohlcv")
        self.assertEqual(len(matrix), 4)

        with tempfile.TemporaryDirectory(prefix="ga_resume_") as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")
            lock_path = os.path.join(tmpdir, "batch.lock")

            # Run 1: max_jobs=2 -> ジョブ1, 2 (seed 42, 43) のみ実行
            acq1, sum1 = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=lock_path,
                max_evals=60,
                pop_size=12,
                generations=3,
                grid_max_seeds=24,
                top_k=4,
                max_wall_sec=0.0,
                max_jobs=2,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq1)
            self.assertEqual(sum1["schema"], "exchange/1")
            self.assertEqual(sum1["status"], "partial")
            self.assertEqual(sum1["metrics"]["completed_jobs"], 2)
            self.assertEqual(sum1["metrics"]["jobs_executed_this_run"], 2)
            self.assertEqual(sum1["metrics"]["remaining_jobs"], 2)

            state1 = R.load_state(state_path)
            self.assertEqual(set(state1["completed_jobs"].keys()), {"5m:0:42:ohlcv", "5m:0:43:ohlcv"})
            job1_snap = dict(state1["completed_jobs"]["5m:0:42:ohlcv"])
            job2_snap = dict(state1["completed_jobs"]["5m:0:43:ohlcv"])

            # Run 2: max_jobs=2 -> ジョブ1, 2 をスキップし、ジョブ3, 4 のみ実行
            acq2, sum2 = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=lock_path,
                max_evals=60,
                pop_size=12,
                generations=3,
                grid_max_seeds=24,
                top_k=4,
                max_wall_sec=0.0,
                max_jobs=2,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq2)
            self.assertEqual(sum2["status"], "done")
            self.assertEqual(sum2["metrics"]["completed_jobs"], 4)
            self.assertEqual(sum2["metrics"]["jobs_executed_this_run"], 2)
            self.assertEqual(sum2["metrics"]["remaining_jobs"], 0)

            state2 = R.load_state(state_path)
            # ジョブ1, 2 の完了時刻・評価内容が1ミリも再計算されていないこと
            self.assertEqual(state2["completed_jobs"]["5m:0:42:ohlcv"], job1_snap)
            self.assertEqual(state2["completed_jobs"]["5m:0:43:ohlcv"], job2_snap)
            self.assertEqual(
                set(state2["completed_jobs"].keys()),
                {"5m:0:42:ohlcv", "5m:0:43:ohlcv", "5m:0:44:ohlcv", "5m:0:45:ohlcv"},
            )

            # Run 3: 既に全完了時は実行0件で即 exit
            acq3, sum3 = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=lock_path,
                max_evals=60,
                pop_size=12,
                generations=3,
                grid_max_seeds=24,
                top_k=4,
                max_wall_sec=0.0,
                max_jobs=0,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq3)
            self.assertEqual(sum3["metrics"]["jobs_executed_this_run"], 0)
            self.assertEqual(sum3["metrics"]["completed_jobs"], 4)

            # 一時ファイル (.tmp) がディレクトリに残存していないこと
            leftover_tmp = [n for n in os.listdir(tmpdir) if n.endswith(".tmp")]
            self.assertEqual(leftover_tmp, [])

    def test_max_wall_sec_bounded_exit_and_atomic_state(self):
        feats, syn_cfg = G.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
        matrix = R.build_job_matrix(seeds=(42, 43, 44, 45, 46, 47), regimes=(0,), tfs=("5m",), feature_subset="ohlcv")

        with tempfile.TemporaryDirectory(prefix="ga_wall_") as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")

            # 極短 wall budget (0.05s) では 1ジョブ実行後または直後に有界停止し、状態は有効 JSON
            acq, summary = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=None,
                max_evals=60,
                pop_size=12,
                generations=3,
                grid_max_seeds=24,
                top_k=4,
                max_wall_sec=0.05,
                max_jobs=0,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq)
            self.assertLess(summary["metrics"]["completed_jobs"], len(matrix))
            self.assertTrue(os.path.exists(state_path))
            self.assertTrue(os.path.exists(summary_path))
            with open(state_path, "r", encoding="utf-8") as f:
                loaded_state = json.load(f)
            self.assertEqual(loaded_state["schema"], R.STATE_SCHEMA)
            leftover_tmp = [n for n in os.listdir(tmpdir) if n.endswith(".tmp")]
            self.assertEqual(leftover_tmp, [])

    def test_zero_fire_regime_handles_none_winrates(self):
        # make_synthetic_discovery_feats は regime_id == 0 のみ -> regime=1 は 0 発火になる
        feats, syn_cfg = G.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
        matrix = R.build_job_matrix(seeds=(42,), regimes=(1,), tfs=("5m",), feature_subset="ohlcv")
        with tempfile.TemporaryDirectory(prefix="ga_zero_") as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")
            acq, summary = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=None,
                max_evals=30,
                pop_size=8,
                generations=2,
                grid_max_seeds=12,
                top_k=3,
                max_wall_sec=0.0,
                max_jobs=0,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq)
            self.assertEqual(summary["status"], "done")
            job_rec = R.load_state(state_path)["completed_jobs"]["5m:1:42:ohlcv"]
            self.assertEqual(job_rec["preoos_pass_count"], 0)
            self.assertIsNone(job_rec["best_train_wr"])
            self.assertIsNone(job_rec["best_preval_wr"])


class TestDeduplicationSubsetsAndLocking(unittest.TestCase):
    """canonical_hash 重複排除・results.jsonl 非改変除外・OHLCV 制限・排他ロック検証。"""

    def test_cross_job_dedup_and_results_jsonl_exclusion_immutable(self):
        feats, syn_cfg = G.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
        matrix = R.build_job_matrix(seeds=(42, 43, 44), regimes=(0,), tfs=("5m",), feature_subset="ohlcv")

        # 埋め込み対称ルール (およびその1条件サブセット) の canonical_hash を results.jsonl に事前登録
        planted_rule = {
            "id": "EXISTING_PLR",
            "parent": None,
            "tf": "5m",
            "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "regime_id", "op": "==", "value": 0},
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
        }
        excluded_hash = S.canonical_hash(planted_rule)

        with tempfile.TemporaryDirectory(prefix="ga_dedup_") as tmpdir:
            results_path = os.path.join(tmpdir, "results.jsonl")
            initial_line = json.dumps({
                "trial": 1,
                "rule_id": "EXISTING_PLR",
                "rule_hash": excluded_hash,
                "verdict": "fail",
            }) + "\n"
            with open(results_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(initial_line)
            with open(results_path, "rb") as f:
                before_sha = hashlib.sha256(f.read()).hexdigest()

            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")
            acq, summary = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                results_path=results_path,
                no_results_dedup=False,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=None,
                max_evals=80,
                pop_size=14,
                generations=4,
                grid_max_seeds=30,
                top_k=5,
                top_summary=50,
                max_wall_sec=0.0,
                max_jobs=0,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq)
            with open(results_path, "rb") as f:
                after_sha = hashlib.sha256(f.read()).hexdigest()
            self.assertEqual(before_sha, after_sha, "results.jsonl must never be mutated")

            top_hashes = [c["rule_hash"] for c in summary["top_candidates"]]
            self.assertNotIn(excluded_hash, top_hashes)
            self.assertEqual(len(top_hashes), len(set(top_hashes)), "top_candidates must be deduplicated by canonical_hash")
            self.assertGreaterEqual(summary["metrics"]["results_seen_hashes_excluded"], 1)

    def test_ohlcv_subset_excludes_binance_only_features(self):
        feats, syn_cfg = G.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
        matrix = R.build_job_matrix(seeds=(42,), regimes=(0,), tfs=("5m",), feature_subset="ohlcv")
        binance_only = {
            "taker_ratio", "taker_z300", "trades_ratio60", "ats_ratio300",
            "basis_z60", "oi_chg60", "oi_z300", "tt_ls_z300",
            "taker_ls_z300", "acct_ls_z300", "funding_bps", "funding_z300",
        }
        with tempfile.TemporaryDirectory(prefix="ga_ohlcv_") as tmpdir:
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")
            acq, summary = R.run_batch(
                scorer_mod=S,
                preoos_mod=G,
                matrix=matrix,
                feats=feats,
                no_results_dedup=True,
                state_file=state_path,
                summary_out=summary_path,
                lock_file=None,
                max_evals=80,
                pop_size=14,
                generations=4,
                grid_max_seeds=30,
                top_k=8,
                max_wall_sec=0.0,
                max_jobs=0,
                preoos_cfg=syn_cfg,
                scorer_dir=_SCORER_DIR,
            )
            self.assertTrue(acq)
            self.assertGreater(len(summary["top_candidates"]), 0)
            for cand in summary["top_candidates"]:
                rule = cand["rule"]
                d_feat = rule["direction"].get("feature")
                if d_feat is not None:
                    self.assertNotIn(d_feat, binance_only)
                for cond in rule["conditions"]:
                    self.assertNotIn(cond["feature"], binance_only)

    def test_overlapping_lock_exits_zero_safely(self):
        with tempfile.TemporaryDirectory(prefix="ga_lock_") as tmpdir:
            lock_path = os.path.join(tmpdir, "batch.lock")
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")

            # 別プロセスで非ブロッキングロックを保持したまま、別サブプロセスが --lock-file 付きで起動すると
            # 競合せずに exit 0 (skipped_locked) で終了すること
            holder_code = (
                "import importlib.util, sys\n"
                "spec = importlib.util.spec_from_file_location('r', sys.argv[1])\n"
                "m = importlib.util.module_from_spec(spec)\n"
                "sys.modules['r'] = m\n"
                "spec.loader.exec_module(m)\n"
                "with m.nonblocking_file_lock(sys.argv[2]) as ok:\n"
                "    print('LOCKED' if ok else 'FAIL', flush=True)\n"
                "    sys.stdin.read()\n"
            )
            holder = subprocess.Popen(
                [sys.executable, "-B", "-W", "error", "-c", holder_code, _RUNNER_PATH, lock_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                ready_line = holder.stdout.readline().strip() if holder.stdout else ""
                self.assertEqual(ready_line, "LOCKED")

                # 重複起動するランナーは空のジョブではなく通常引数でロック衝突して即終了(exit 0)する
                proc = subprocess.run(
                    [
                        sys.executable, "-B", "-W", "error", _RUNNER_PATH,
                        "--scorer-dir", _SCORER_DIR,
                        "--lock-file", lock_path,
                        "--state-file", state_path,
                        "--summary-out", summary_path,
                        "--seeds", "42", "--regimes", "0", "--tfs", "5m",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stderr)
                out = json.loads(proc.stdout)
                self.assertEqual(out["status"], "skipped_locked")
                self.assertFalse(os.path.exists(state_path))
                self.assertFalse(os.path.exists(summary_path))
            finally:
                if holder.stdin:
                    holder.stdin.close()
                holder.wait(timeout=5)
                if holder.stdout:
                    holder.stdout.close()
                if holder.stderr:
                    holder.stderr.close()


class TestCLISubprocessAndSafety(unittest.TestCase):
    """CLI --dry-run / --synthetic-test / JSONデータ経由 resume / 通信・ホールドアウト非接触。"""

    def test_cli_dry_run_and_synthetic_test(self):
        dry = subprocess.run(
            [sys.executable, "-B", "-W", "error", _RUNNER_PATH, "--scorer-dir", _SCORER_DIR, "--dry-run"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(dry.returncode, 0, msg=dry.stderr)
        dry_json = json.loads(dry.stdout)
        self.assertEqual(dry_json["mode"], "dry_run")
        self.assertEqual(dry_json["total_jobs"], 60)
        self.assertTrue(dry_json["scorer_supports_symmetric"])

        t0 = time.perf_counter()
        syn = subprocess.run(
            [sys.executable, "-B", "-W", "error", _RUNNER_PATH, "--scorer-dir", _SCORER_DIR, "--synthetic-test"],
            capture_output=True,
            text=True,
            check=False,
        )
        elapsed = time.perf_counter() - t0
        self.assertEqual(syn.returncode, 0, msg=syn.stderr)
        self.assertLess(elapsed, 8.0)
        syn_json = json.loads(syn.stdout)
        self.assertEqual(syn_json["mode"], "synthetic_test")
        self.assertEqual(syn_json["status"], "PASS")
        self.assertEqual(syn_json["metrics"]["completed_jobs"], 2)
        self.assertGreaterEqual(syn_json["metrics"]["preoos_pass_unique_count"], 1)

    def test_cli_end_to_end_chunk_resume_with_json_data_and_bounded_max_jobs(self):
        rows = _make_mini_discovery_rows(1200)
        with tempfile.TemporaryDirectory(prefix="ga_e2e_") as tmpdir:
            data_path = os.path.join(tmpdir, "mini_discovery.json")
            results_path = os.path.join(tmpdir, "results.jsonl")
            state_path = os.path.join(tmpdir, "state.json")
            summary_path = os.path.join(tmpdir, "summary.json")
            lock_path = os.path.join(tmpdir, "batch.lock")
            with open(data_path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(rows, f)
            with open(results_path, "w", encoding="utf-8", newline="\n") as f:
                f.write("")

            common = [
                sys.executable, "-B", "-W", "error", _RUNNER_PATH,
                "--scorer-dir", _SCORER_DIR,
                "--data", data_path,
                "--results", results_path,
                "--state-file", state_path,
                "--summary-out", summary_path,
                "--lock-file", lock_path,
                "--seeds", "42,43",
                "--regimes", "0",
                "--tfs", "5m",
                "--max-evals", "25",
                "--pop-size", "8",
                "--generations", "2",
                "--grid-max-seeds", "12",
                "--top-k", "3",
                "--max-wall-sec", "0",
            ]

            p1 = subprocess.run(common + ["--max-jobs", "1"], capture_output=True, text=True, check=False)
            self.assertEqual(p1.returncode, 0, msg=p1.stderr)
            j1 = json.loads(p1.stdout)
            self.assertEqual(j1["status"], "partial")
            self.assertEqual(j1["metrics"]["completed_jobs"], 1)
            self.assertEqual(j1["metrics"]["total_jobs"], 2)

            p2 = subprocess.run(common + ["--max-jobs", "1"], capture_output=True, text=True, check=False)
            self.assertEqual(p2.returncode, 0, msg=p2.stderr)
            j2 = json.loads(p2.stdout)
            self.assertEqual(j2["status"], "done")
            self.assertEqual(j2["metrics"]["completed_jobs"], 2)
            self.assertEqual(j2["metrics"]["jobs_executed_this_run"], 1)
            self.assertEqual(os.path.getsize(results_path), 0)

    def test_zero_network_calls_and_zero_holdout_access(self):
        # ネットワーク呼出が発生した場合は即座に例外で落とす
        orig_conn = socket.create_connection
        orig_urlopen = urllib.request.urlopen

        def _deny_net(*_a, **_kw):
            raise AssertionError("network call is forbidden in offline CPU GA batch runner")

        socket.create_connection = _deny_net  # type: ignore
        urllib.request.urlopen = _deny_net  # type: ignore
        try:
            feats, syn_cfg = G.make_synthetic_discovery_feats(seed=123, plant_symmetric_rule=True)
            matrix = R.build_job_matrix(seeds=(42,), regimes=(0,), tfs=("5m",), feature_subset="ohlcv")
            with tempfile.TemporaryDirectory(prefix="ga_offline_") as tmpdir:
                acq, summary = R.run_batch(
                    scorer_mod=S,
                    preoos_mod=G,
                    matrix=matrix,
                    feats=feats,
                    no_results_dedup=True,
                    state_file=os.path.join(tmpdir, "state.json"),
                    summary_out=os.path.join(tmpdir, "summary.json"),
                    max_evals=40,
                    pop_size=10,
                    generations=2,
                    grid_max_seeds=15,
                    top_k=3,
                    max_wall_sec=0.0,
                    preoos_cfg=syn_cfg,
                    scorer_dir=_SCORER_DIR,
                )
                self.assertTrue(acq)
                self.assertEqual(summary["metrics"]["completed_jobs"], 1)
        finally:
            socket.create_connection = orig_conn  # type: ignore
            urllib.request.urlopen = orig_urlopen  # type: ignore

        # ソースコード上にネットワーク・ホールドアウト参照がないことも静的に確認
        with open(_RUNNER_PATH, "r", encoding="utf-8") as f:
            src = f.read().lower()
        for forbidden in ("holdout", "urlopen", "http://", "https://", "requests.", "urllib"):
            self.assertNotIn(forbidden, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

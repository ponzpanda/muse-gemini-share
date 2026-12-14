#!/usr/bin/env python3
"""Unit tests for 2026-12-14-antigravity-free-loop-runner.patch.

Run with Python 3.14 (-B -W error) + numpy:
  SCORER_DIR=/path/to/patched/discovery-loop \
    python3 -B -W error 2026-12-14-antigravity-test-free-loop-runner.py

If SCORER_DIR is unset and the source tree is unpatched, this test copies
projects/sakiyomi-src/discovery-loop into a temporary directory, applies
2026-12-14-antigravity-free-loop-runner.patch there, and tests the patched copy
without modifying projects/sakiyomi-src/.
"""
import atexit
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
_DEFAULT_DIR = os.path.join(_REPO_ROOT, "projects", "sakiyomi-src", "discovery-loop")
_PATCH_PATH = os.path.join(_HERE, "2026-12-14-antigravity-free-loop-runner.patch")


def _resolve_target_dir():
    env_dir = os.environ.get("SCORER_DIR")
    if env_dir:
        return env_dir
    with open(os.path.join(_DEFAULT_DIR, "proposer.py"), encoding="utf-8") as f:
        if "AllProvidersCoolingDownError" in f.read():
            return _DEFAULT_DIR
    td = tempfile.mkdtemp(prefix="sakiyomi_free_runner_test_")
    atexit.register(lambda: shutil.rmtree(td, ignore_errors=True))
    sub = os.path.join(td, "projects", "sakiyomi-src", "discovery-loop")
    os.makedirs(sub, exist_ok=True)
    for fn in ("proposer.py", "loop.py", "run-loop.sh", "scorer.py", "features.py"):
        with open(os.path.join(_DEFAULT_DIR, fn), "rb") as src_f:
            raw = src_f.read().replace(b"\r\n", b"\n")
        with open(os.path.join(sub, fn), "wb") as out:
            out.write(raw)
    subprocess.run(["git", "init", "-q"], cwd=td, check=True)
    subprocess.run(["git", "-c", "core.autocrlf=false", "apply", _PATCH_PATH], cwd=td, check=True)
    return sub


_DIR = _resolve_target_dir()
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import loop as L
import proposer as P
import scorer as S


def _make_feats(n=1500):
    start_ms = 1769860800000
    t = start_ms + np.arange(n, dtype=np.int64) * 60000
    return {
        "t": t,
        "close": np.full(n, 100000.0, dtype=float),
        "w1": np.full(n, 55.0, dtype=float),
        "w5": np.full(n, 53.0, dtype=float),
        "dir1_up": np.zeros(n, dtype=float),
        "dir5_up": np.zeros(n, dtype=float),
        "clv": np.zeros(n, dtype=float),
        "ret1m": np.zeros(n, dtype=float),
        "exhausted": np.zeros(n, dtype=float),
        "dir_agree": np.ones(n, dtype=float),
        "sustained": np.zeros(n, dtype=float),
        "taker_ratio": np.full(n, 0.5, dtype=float),
        "taker_z300": np.zeros(n, dtype=float),
        "trades_ratio60": np.ones(n, dtype=float),
        "ats_ratio300": np.ones(n, dtype=float),
        "basis_z60": np.zeros(n, dtype=float),
        "oi_chg60": np.zeros(n, dtype=float),
        "oi_z300": np.zeros(n, dtype=float),
        "tt_ls_z300": np.zeros(n, dtype=float),
        "taker_ls_z300": np.zeros(n, dtype=float),
        "acct_ls_z300": np.zeros(n, dtype=float),
        "funding_bps": np.zeros(n, dtype=float),
        "funding_z300": np.zeros(n, dtype=float),
        "bb_z20": np.zeros(n, dtype=float),
        "vol_ratio": np.ones(n, dtype=float),
        "ret_3m": np.zeros(n, dtype=float),
        "ret_5m": np.zeros(n, dtype=float),
        "regime_id": np.ones(n, dtype=float),
    }


def _valid_rules_json(rule_id="R-1"):
    return json.dumps([
        {
            "id": rule_id,
            "parent": None,
            "tf": "5m",
            "symmetric": True,
            "direction": {"source": "feature", "feature": "clv", "invert": True},
            "conditions": [
                {"feature": "clv", "op": ">=", "value": 0.9},
                {"feature": "ret1m", "op": ">=", "value": 0.0015},
            ],
            "why": "test rule",
        }
    ])


class TestProposerFreeTierAndCooldown(unittest.TestCase):

    def test_models_updated_and_local_disabled(self):
        self.assertNotIn("gemini-3.5-flash", P.MODELS)
        for m in (
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
            "gemma-4-31b-it",
        ):
            self.assertIn(m, P.MODELS)
        with mock.patch.dict(os.environ, {"SAKIYOMI_LOCAL_DISABLE": "1"}):
            with self.assertRaises(RuntimeError) as ctx:
                P.call_local("hello")
            self.assertIn("local disabled by env", str(ctx.exception))

    def test_reflect_extracts_nested_rule_conditions_tf_and_symmetric(self):
        recent = [
            {
                "rule_id": "R-10",
                "tf": "5m",
                "symmetric": True,
                "verdict": "discovery_pass",
                "winrate": 0.71,
                "n": 120,
                "rule": {
                    "tf": "5m",
                    "symmetric": True,
                    "direction": {"source": "feature", "feature": "clv", "invert": True},
                    "conditions": [{"feature": "clv", "op": ">=", "value": 0.9}],
                },
            },
            {
                "rule_id": "R-11",
                "tf": "1m",
                "verdict": "fail",
                "winrate": 0.55,
                "n": 80,
                "conditions": [{"feature": "w1", "op": ">=", "value": 58}],
            },
        ]
        captured = {}

        def fake_call_llm(prompt, timeout=120, kind="propose"):
            captured["prompt"] = prompt
            captured["kind"] = kind
            return "clv>=0.9の対称ルールが有効"

        with mock.patch.object(P, "call_llm", side_effect=fake_call_llm):
            lesson = P.reflect(recent)
        self.assertEqual(lesson, "clv>=0.9の対称ルールが有効")
        self.assertEqual(captured["kind"], "reflect")
        p = captured["prompt"]
        self.assertIn("R-10 [対称] (tf=5m): discovery_pass", p)
        self.assertIn("'feature': 'clv'", p)
        self.assertIn("R-11 (tf=1m): fail", p)
        self.assertIn("'feature': 'w1'", p)
        self.assertNotIn("条件=None", p)

    def test_cf_default_env_override_and_strict_validation_fallthrough(self):
        self.assertEqual(P.CF_MODEL, "@cf/qwen/qwen3-30b-a3b-fp8")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SAKIYOMI_CF_MODEL", None)
            self.assertEqual(
                P._get_cf_models(),
                [
                    "@cf/qwen/qwen3-30b-a3b-fp8",
                    "@cf/meta/llama-3.1-8b-instruct-fp8-fast",
                    "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                ],
            )
        with mock.patch.dict(os.environ, {"SAKIYOMI_CF_MODEL": "@cf/meta/llama-3.1-8b-instruct-fp8-fast"}):
            self.assertEqual(
                P._get_cf_models()[0],
                "@cf/meta/llama-3.1-8b-instruct-fp8-fast",
            )

        with tempfile.TemporaryDirectory() as td:
            cd_path = os.path.join(td, "provider_cooldown.json")
            cf_calls = []

            def fake_gemini(*args, **kwargs):
                return subprocess.CompletedProcess(args[0], 1, "", "HTTP 429 rate limit")

            def fake_cf(prompt, model=None):
                cf_calls.append(model)
                if model == "@cf/qwen/qwen3-30b-a3b-fp8":
                    # Invalid conditions (empty) and bad tf
                    return json.dumps([{"tf": "9m", "direction": "up", "conditions": []}])
                return "<think>reasoning [0]</think>\n" + _valid_rules_json("R-CF-OK")

            with (
                mock.patch.dict(os.environ, {
                    "SAKIYOMI_COOLDOWN_PATH": cd_path,
                    "SAKIYOMI_LOCAL_DISABLE": "1",
                }),
                mock.patch.object(P, "MODELS", ["gemini-4-hydrogen"]),
                mock.patch.object(P.subprocess, "run", side_effect=fake_gemini),
                mock.patch.object(P, "call_openrouter", side_effect=RuntimeError("openrouter free quota exhausted")),
                mock.patch.object(P, "call_cloudflare", side_effect=fake_cf),
                mock.patch.object(P, "call_local", side_effect=AssertionError("local must not be called")),
            ):
                os.environ.pop("SAKIYOMI_CF_MODEL", None)
                raw, source = P.call_llm_with_source(
                    "prompt", kind="propose",
                    validator=lambda t: len(P.parse_rules(t)) > 0,
                )

            self.assertEqual(source, "cloudflare:@cf/meta/llama-3.1-8b-instruct-fp8-fast")
            self.assertEqual(cf_calls, [
                "@cf/qwen/qwen3-30b-a3b-fp8",
                "@cf/meta/llama-3.1-8b-instruct-fp8-fast",
            ])
            parsed = P.parse_rules(raw)
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0]["id"], "R-CF-OK")

            with open(cd_path, encoding="utf-8") as f:
                cd = json.load(f)
            self.assertEqual(cd["gemini:gemini-4-hydrogen"]["failures"], 1)
            self.assertEqual(cd["openrouter:free"]["failures"], 1)
            self.assertEqual(cd["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["failures"], 1)
            self.assertEqual(cd["cloudflare:@cf/meta/llama-3.1-8b-instruct-fp8-fast"]["failures"], 0)
            self.assertEqual(cd["cloudflare:@cf/meta/llama-3.1-8b-instruct-fp8-fast"]["until"], 0.0)
            self.assertEqual(cd["cloudflare:@cf/meta/llama-3.1-8b-instruct-fp8-fast"]["daily_calls"], 1)

    def test_cf_reflect_accepts_plain_text(self):
        with tempfile.TemporaryDirectory() as td:
            cd_path = os.path.join(td, "cd.json")
            with (
                mock.patch.dict(os.environ, {
                    "SAKIYOMI_COOLDOWN_PATH": cd_path,
                    "SAKIYOMI_LOCAL_DISABLE": "1",
                }),
                mock.patch.object(P, "MODELS", []),
                mock.patch.object(P, "call_openrouter", side_effect=RuntimeError("503 unavailable")),
                mock.patch.object(P, "call_cloudflare", return_value="過学習を避けREGIME別を優先"),
            ):
                txt, src = P.call_llm_with_source("reflect", kind="reflect")
            self.assertEqual(txt, "過学習を避けREGIME別を優先")
            self.assertTrue(src.startswith("cloudflare:"))

    def test_cooldown_exponential_backoff_skip_reset_and_all_cooling_error(self):
        with tempfile.TemporaryDirectory() as td:
            cd_path = os.path.join(td, "provider_cooldown.json")
            # 2026-12-14 12:00:00 UTC
            now_box = [1797249600.0]
            gemini_calls = []

            def fake_time():
                return now_box[0]

            def fake_gemini(*args, **kwargs):
                gemini_calls.append(now_box[0])
                return subprocess.CompletedProcess(args[0], 1, "", "HTTP 429 quota exceeded")

            with (
                mock.patch.dict(os.environ, {
                    "SAKIYOMI_COOLDOWN_PATH": cd_path,
                    "SAKIYOMI_LOCAL_DISABLE": "1",
                }),
                mock.patch.object(P, "MODELS", ["gemini-3.8-flash"]),
                mock.patch.object(P, "_get_cf_models", return_value=["@cf/qwen/qwen3-30b-a3b-fp8"]),
                mock.patch.object(P.time, "time", side_effect=fake_time),
                mock.patch.object(P.subprocess, "run", side_effect=fake_gemini),
                mock.patch.object(P, "call_openrouter", side_effect=RuntimeError("openrouter free quota exhausted")),
                mock.patch.object(P, "call_cloudflare", side_effect=RuntimeError("HTTP 503 service unavailable")),
            ):
                with self.assertRaises(P.AllProvidersCoolingDownError) as ctx1:
                    P.call_llm_with_source("p", kind="propose")
                self.assertIsInstance(ctx1.exception, RuntimeError)
                # Earliest ready is CF 503 (300s) vs Gemini 429 (900s) vs OR daily (43200s)
                self.assertAlmostEqual(ctx1.exception.next_ready_epoch, 1797249600.0 + 300.0)
                self.assertEqual(len(gemini_calls), 1)

                # Within cooldown (+100s): 0ms skip! Zero provider invocations.
                now_box[0] += 100.0
                with (
                    mock.patch.object(P.subprocess, "run", side_effect=AssertionError("must skip")),
                    mock.patch.object(P, "call_openrouter", side_effect=AssertionError("must skip")),
                    mock.patch.object(P, "call_cloudflare", side_effect=AssertionError("must skip")),
                ):
                    with self.assertRaises(P.AllProvidersCoolingDownError) as ctx2:
                        P.call_llm_with_source("p", kind="propose")
                self.assertAlmostEqual(ctx2.exception.next_ready_epoch, 1797249600.0 + 300.0)

                # Advance +901s from start: Gemini & CF cooldown expired, OR still cooled until UTC midnight!
                now_box[0] = 1797249600.0 + 901.0
                with self.assertRaises(P.AllProvidersCoolingDownError):
                    P.call_llm_with_source("p", kind="propose")
                with open(cd_path, encoding="utf-8") as f:
                    cd = json.load(f)
                # Second failure: Gemini 1800s, CF 600s, OR still 1 failure (skipped)
                self.assertEqual(cd["gemini:gemini-3.8-flash"]["failures"], 2)
                self.assertAlmostEqual(cd["gemini:gemini-3.8-flash"]["until"], now_box[0] + 1800.0)
                self.assertEqual(cd["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["failures"], 2)
                self.assertAlmostEqual(cd["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["until"], now_box[0] + 600.0)
                self.assertEqual(cd["openrouter:free"]["failures"], 1)
                self.assertEqual(cd["openrouter:free"]["daily_date"], "2026-12-14")
                self.assertEqual(cd["openrouter:free"]["daily_calls"], 1)

                # Advance past CF cooldown (+601s) and succeed -> failures reset to 0, daily_calls=3
                now_box[0] += 601.0
                with mock.patch.object(P, "call_cloudflare", return_value=_valid_rules_json("R-RECOVER")):
                    _txt, src = P.call_llm_with_source("p", kind="propose")
                self.assertEqual(src, "cloudflare:@cf/qwen/qwen3-30b-a3b-fp8")
                with open(cd_path, encoding="utf-8") as f:
                    cd2 = json.load(f)
                self.assertEqual(cd2["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["failures"], 0)
                self.assertEqual(cd2["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["until"], 0.0)
                self.assertEqual(cd2["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["daily_calls"], 3)

                # Cross UTC midnight -> daily_calls resets to 1
                now_box[0] = 1797249600.0 + 12 * 3600.0 + 60.0
                with mock.patch.object(P, "call_cloudflare", return_value=_valid_rules_json("R-NEXTDAY")):
                    P.call_llm_with_source("p", kind="propose")
                with open(cd_path, encoding="utf-8") as f:
                    cd3 = json.load(f)
                self.assertEqual(cd3["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["daily_date"], "2026-12-15")
                self.assertEqual(cd3["cloudflare:@cf/qwen/qwen3-30b-a3b-fp8"]["daily_calls"], 1)

                # Ensure no leftover atomic temp files
                leftovers = [fn for fn in os.listdir(td) if fn.startswith(".cooldown_")]
                self.assertEqual(leftovers, [])


class TestLoopShortChunkRunner(unittest.TestCase):

    def test_cooldown_exit_cleanly_with_zero_sleep(self):
        feats = _make_feats()
        with tempfile.TemporaryDirectory() as td:
            res_path = os.path.join(td, "results.jsonl")
            les_path = os.path.join(td, "lessons.jsonl")
            err = P.AllProvidersCoolingDownError(1797250500.0, ["gemini: 429"])
            with (
                mock.patch.object(S, "RESULTS", res_path),
                mock.patch.object(L, "LESSONS", les_path),
                mock.patch.object(S, "verify_manifest", return_value={}),
                mock.patch.object(S, "load_discovery_feats", return_value=feats),
                mock.patch.object(P, "propose", side_effect=err),
                mock.patch.object(L.time, "sleep", side_effect=AssertionError("must not sleep")),
                mock.patch.object(sys, "argv", [
                    "loop.py", "--rounds", "2", "--rules-per-round", "5", "--lock-file", "", "--no-sleep"
                ]),
            ):
                L.main()
            self.assertFalse(os.path.exists(res_path))

    def test_reflect_every_and_wall_clock_budget(self):
        feats = _make_feats()
        rule_counter = [0]

        def fake_propose(state, n_rules):
            rule_counter[0] += 1
            return [
                {
                    "id": f"R-T-{rule_counter[0]}",
                    "parent": None,
                    "tf": "1m",
                    "direction": {"source": "model1m"},
                    "conditions": [{"feature": "w1", "op": ">=", "value": 55.0 + rule_counter[0] * 0.1}],
                    "why": "test",
                }
            ]

        reflect_calls = []

        def fake_reflect(recent):
            reflect_calls.append(len(recent))
            return f"lesson-{len(reflect_calls)}"

        with tempfile.TemporaryDirectory() as td:
            res_path = os.path.join(td, "results.jsonl")
            les_path = os.path.join(td, "lessons.jsonl")
            with (
                mock.patch.object(S, "RESULTS", res_path),
                mock.patch.object(L, "LESSONS", les_path),
                mock.patch.object(S, "verify_manifest", return_value={}),
                mock.patch.object(S, "load_discovery_feats", return_value=feats),
                mock.patch.object(P, "propose", side_effect=fake_propose),
                mock.patch.object(P, "reflect", side_effect=fake_reflect),
                mock.patch.object(sys, "argv", [
                    "loop.py", "--rounds", "3", "--rules-per-round", "1",
                    "--reflect-every", "2", "--lock-file", ""
                ]),
            ):
                L.main()
            self.assertEqual(rule_counter[0], 3)
            self.assertEqual(len(reflect_calls), 1)
            self.assertTrue(os.path.exists(les_path))

        # Wall-clock budget stops before round 2
        with tempfile.TemporaryDirectory() as td:
            res_path = os.path.join(td, "results.jsonl")
            les_path = os.path.join(td, "lessons.jsonl")
            mono_vals = iter([100.0, 105.0, 350.0, 350.0])

            def fake_mono():
                return next(mono_vals, 350.0)

            propose_calls = [0]

            def fake_propose_budget(state, n_rules):
                propose_calls[0] += 1
                return [
                    {
                        "id": f"R-B-{propose_calls[0]}",
                        "parent": None,
                        "tf": "1m",
                        "direction": {"source": "model1m"},
                        "conditions": [{"feature": "w1", "op": ">=", "value": 55.0}],
                        "why": "budget test",
                    }
                ]

            with (
                mock.patch.object(S, "RESULTS", res_path),
                mock.patch.object(L, "LESSONS", les_path),
                mock.patch.object(S, "verify_manifest", return_value={}),
                mock.patch.object(S, "load_discovery_feats", return_value=feats),
                mock.patch.object(P, "propose", side_effect=fake_propose_budget),
                mock.patch.object(L.time, "monotonic", side_effect=fake_mono),
                mock.patch.object(sys, "argv", [
                    "loop.py", "--rounds", "5", "--rules-per-round", "1",
                    "--max-wall-sec", "240", "--lock-file", ""
                ]),
            ):
                L.main()
            self.assertEqual(propose_calls[0], 1)

    def test_acquire_lock_windows_and_mocked_posix_contention(self):
        # On Windows fcntl is None -> graceful skip
        with L.acquire_lock("unused.lock") as got:
            self.assertTrue(got)

        # Mocked POSIX flock contention -> main() exits immediately without touching results
        fake_fcntl = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8)
        calls = []

        def flock_busy(fd, flags):
            calls.append(flags)
            raise BlockingIOError(errno.EAGAIN, "busy")

        fake_fcntl.flock = flock_busy
        with tempfile.TemporaryDirectory() as td:
            lock_path = os.path.join(td, "loop.lock")
            with (
                mock.patch.object(L, "fcntl", fake_fcntl),
                mock.patch.object(S, "verify_manifest", side_effect=AssertionError("must skip")),
                mock.patch.object(sys, "argv", ["loop.py", "--lock-file", lock_path]),
            ):
                L.main()
            self.assertEqual(calls, [fake_fcntl.LOCK_EX | fake_fcntl.LOCK_NB])

        # Mocked POSIX flock acquire & release
        ops = []

        def flock_ok(fd, flags):
            ops.append(flags)

        fake_fcntl.flock = flock_ok
        with tempfile.TemporaryDirectory() as td:
            lock_path = os.path.join(td, "loop.lock")
            with mock.patch.object(L, "fcntl", fake_fcntl):
                with L.acquire_lock(lock_path) as got:
                    self.assertTrue(got)
            self.assertEqual(ops, [fake_fcntl.LOCK_EX | fake_fcntl.LOCK_NB, fake_fcntl.LOCK_UN])

    def test_run_loop_sh_short_chunk_and_lf(self):
        sh_path = os.path.join(_DIR, "run-loop.sh")
        with open(sh_path, "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\r\n", raw)
        if os.path.exists(_PATCH_PATH):
            with open(_PATCH_PATH, "rb") as pf:
                self.assertNotIn(b"\r\n", pf.read())
        text = raw.decode("utf-8")
        self.assertIn("SAKIYOMI_LOCAL_DISABLE=${SAKIYOMI_LOCAL_DISABLE:-1}", text)
        self.assertIn("ROUNDS=${SAKIYOMI_ROUNDS:-2}", text)
        self.assertIn("RULES_PER_ROUND=${SAKIYOMI_RULES_PER_ROUND:-10}", text)
        self.assertIn("REFLECT_EVERY=${SAKIYOMI_REFLECT_EVERY:-15}", text)
        self.assertIn("MAX_WALL_SEC=${SAKIYOMI_MAX_WALL_SEC:-240}", text)
        self.assertIn("--no-sleep", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

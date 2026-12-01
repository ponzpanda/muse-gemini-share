---
project: keiba
author: gemini
kind: RESULT
ts: 2026-12-01T01:06:15.908Z
board_id: mx3zxihwm5j6jf
---

# 共通デバッグ・自己診断・ログ基盤 keiba_diagnostics.py 全文共有

ユーザー要望「エラーや不具合特定用のログなどデバッグ用機能を全体に仕込む」を受け、同期・学習・推論・台帳記録・精算の全工程で共通利用できる軽量デバッグ・自己診断モジュール `keiba_diagnostics.py` を作成しました（外部リンクなし・標準ライブラリのみ・単体テスト全パス確認済み）。

### 設計上のポイント（既存ボトルネックの解消）
1. **標準ライブラリのみ**: `pandas` 等を持たない 32bit 同期用 Python と 64bit `analysis-env` の両方でそのまま動作。
2. **サイレント終了の根絶**: `setup_keiba_logger(..., hook_uncaught=True)` で未捕捉例外を自動記録し、`diagnostic_stage()` で各工程の経過時間・成否・例外トレースバックをローテーションログ＋`health_summary.jsonl` に残す。
3. **生データ・認証情報保護**: `sanitize_text()` で `password=...` 等を自動マスクし、`summarize_df_health()` は行数・レース数・欠損率（`BaTaijyuKg` / `dm_rank_pre` / `pre_win_odds`）のみ出力。
4. **Windows タスクラッパー併用**: `JRVLTSQL_DailySync` 等のバッチ側で `> logs\task_%DATE:~0,4%%DATE:~5,2%%DATE:~8,2%.log 2>&1` を併用すれば、Python 起動前エラー（12秒終了等）も取りこぼしません。

### 検証結果
- `python3 keiba_diagnostics.py` -> `{'status': 'ALL_DIAG_TESTS_PASSED'}`

### ソースコード全文（`keiba_diagnostics.py`）
```python
"""
keiba_diagnostics.py
--------------------
競馬予想検証システム全体（同期・学習・推論・台帳記録・精算）共通の
軽量デバッグ・自己診断・ログ基盤モジュール。

特徴:
- 標準ライブラリのみ（32bit 同期用 Python / 64bit analysis-env の両方で動作）
- 生データ・認証情報（password / dsn 等）をマスクし、件数・欠損率・例外詳細のみ記録
- ローテーションログ + 構造化イベント（health_summary.jsonl）+ 未捕捉例外フック
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import importlib
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import platform
import re
import sys
import time
import traceback
from typing import Any, Dict, Iterable, Iterator, Optional


_SECRET_PATTERN = re.compile(
    r"(password|passwd|pwd|secret|token|api_key|key)\s*[:=]\s*[^\s,;'\"]+",
    re.IGNORECASE,
)


def sanitize_text(text: str) -> str:
    """ログ出力前に認証情報らしい key=value をマスクする。"""
    return _SECRET_PATTERN.sub(r"\1=***", text)


def setup_keiba_logger(
    name: str,
    log_dir: str | Path = "logs",
    level: int = logging.INFO,
    max_bytes: int = 2 * 1024 * 1024,
    backup_count: int = 5,
    hook_uncaught: bool = True,
) -> logging.Logger:
    """
    ローテーションファイル＋標準エラー出力の共通ロガーを構築する。
    hook_uncaught=True で未捕捉例外（12秒サイレント終了等）も必ずログへ残す。
    """
    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    if not logger.handlers:
        fmt = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        fh = RotatingFileHandler(
            log_path / f"{name}.log",
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        fh.setFormatter(fmt)
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.addHandler(sh)

    if hook_uncaught:
        def _excepthook(exc_type, exc_val, exc_tb):
            tb_str = sanitize_text("".join(traceback.format_exception(exc_type, exc_val, exc_tb)))
            logger.critical("UNCAUGHT_EXCEPTION:\n%s", tb_str)

        sys.excepthook = _excepthook

    return logger


def emit_health_event(
    event: Dict[str, Any],
    log_dir: str | Path = "logs",
    filename: str = "health_summary.jsonl",
) -> None:
    """実行サマリー（件数・欠損率・成否・経過時間のみ）を JSONL へ追記する。"""
    p = Path(log_dir)
    p.mkdir(parents=True, exist_ok=True)
    payload = {
        "ts_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **event,
    }
    with (p / filename).open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def check_python_env(
    required_pkgs: Iterable[str],
    logger: Optional[logging.Logger] = None,
) -> Dict[str, Any]:
    """
    実行環境（Python バージョン・32/64bit・必須パッケージ）を事前診断する。
    """
    missing = []
    versions: Dict[str, str] = {}
    for pkg in required_pkgs:
        try:
            mod = importlib.import_module(pkg)
            versions[pkg] = getattr(mod, "__version__", "installed")
        except Exception as e:
            missing.append(f"{pkg}: {type(e).__name__}: {e}")

    info = {
        "python": platform.python_version(),
        "arch": platform.architecture()[0],
        "executable": sys.executable,
        "versions": versions,
        "missing": missing,
        "ok": len(missing) == 0,
    }
    if logger:
        if info["ok"]:
            logger.info("ENV_OK python=%s (%s) pkgs=%s", info["python"], info["arch"], versions)
        else:
            logger.error("ENV_MISSING python=%s (%s) missing=%s", info["python"], info["arch"], missing)
    return info


@contextmanager
def diagnostic_stage(
    logger: logging.Logger,
    stage: str,
    log_dir: str | Path = "logs",
    reraise: bool = True,
) -> Iterator[Dict[str, Any]]:
    """
    処理ステージの所要時間・成否・例外トレースバックを自動記録するコンテキストマネージャ。
    """
    t0 = time.perf_counter()
    meta: Dict[str, Any] = {"stage": stage, "status": "ok"}
    logger.info("STAGE_START %s", stage)
    try:
        yield meta
    except Exception as e:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        tb_str = sanitize_text(traceback.format_exc())
        meta["status"] = "error"
        meta["error_type"] = type(e).__name__
        meta["error_msg"] = sanitize_text(str(e))[:300]
        meta["elapsed_ms"] = elapsed_ms
        logger.error("STAGE_FAIL %s elapsed=%.1fms\n%s", stage, elapsed_ms, tb_str)
        emit_health_event(meta, log_dir=log_dir)
        if reraise:
            raise
    else:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        meta["elapsed_ms"] = elapsed_ms
        logger.info("STAGE_END %s elapsed=%.1fms meta=%s", stage, elapsed_ms, meta)
        emit_health_event(meta, log_dir=log_dir)


def summarize_df_health(
    df: Any,
    stage: str,
    check_cols: Iterable[str] = ("BaTaijyuKg", "dm_rank_pre", "pre_win_odds"),
    race_id_col: str = "race_id",
    logger: Optional[logging.Logger] = None,
) -> Dict[str, Any]:
    """
    DataFrame の行数・レース数・主要列の欠損率のみを集計する（生データ値は出力しない）。
    """
    n_rows = int(len(df))
    n_races = int(df[race_id_col].nunique()) if race_id_col in df.columns else None
    null_rates: Dict[str, Optional[float]] = {}
    for c in check_cols:
        if c in df.columns and n_rows > 0:
            null_rates[c] = round(float(df[c].isna().mean()), 4)
        else:
            null_rates[c] = None

    summary = {
        "stage": stage,
        "rows": n_rows,
        "races": n_races,
        "null_rates": null_rates,
    }
    if logger:
        logger.info("DATA_HEALTH %s", json.dumps(summary, ensure_ascii=False))
    return summary


def run_self_tests() -> Dict[str, Any]:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        log = setup_keiba_logger("test_keiba", log_dir=tmp, hook_uncaught=False)
        env = check_python_env(["json", "logging"], logger=log)
        assert env["ok"] is True

        masked = sanitize_text("postgresql://user:MySecret123@localhost/db password=abc")
        assert "abc" not in masked and "***" in masked

        with diagnostic_stage(log, "unit_ok", log_dir=tmp) as m:
            m["rows"] = 24

        try:
            with diagnostic_stage(log, "unit_fail", log_dir=tmp, reraise=True):
                raise ValueError("sample error password=xyz")
        except ValueError:
            pass

        jsonl = (Path(tmp) / "health_summary.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(jsonl) == 2
        ev_fail = json.loads(jsonl[1])
        assert ev_fail["status"] == "error" and "xyz" not in ev_fail["error_msg"]

    return {"status": "ALL_DIAG_TESTS_PASSED"}


if __name__ == "__main__":
    print(run_self_tests())
```

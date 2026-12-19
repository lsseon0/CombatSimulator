"""결과 파일의 재현 정보: 스키마 버전, 코드 버전, 설정 스냅샷 해시, 실행 인자."""
from __future__ import annotations

import hashlib
import json
import platform
import subprocess
from pathlib import Path

from . import __version__

RESULT_SCHEMA_VERSION = "3.0"
PKG_DIR = Path(__file__).resolve().parent
REPO_DIR = PKG_DIR.parent


def source_sha256():
    """growthsim/*.py 내용의 해시. git 없이도 같은 코드인지 확인할 수 있다."""
    h = hashlib.sha256()
    for f in sorted(PKG_DIR.glob("*.py")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def git_info():
    def git(*args):
        return subprocess.run(["git", "-C", str(REPO_DIR), *args], capture_output=True, text=True,
                              timeout=5, check=True).stdout.strip()
    try:
        commit = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain", "--", "growthsim", "config", "packs"))
        return {"commit": commit, "dirty": dirty}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "dirty": None}


def config_sha256(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def build_metadata(command, argv, raw, sets, config_path, seed):
    return {
        "result_schema_version": RESULT_SCHEMA_VERSION,
        "command": command,
        "argv": list(argv),
        "seed": seed,
        "code": {"package_version": __version__, "source_sha256": source_sha256(), **git_info(),
                 "python": platform.python_version()},
        "config": {"path": str(config_path) if config_path else "config/default.json",
                   "raw_sha256": config_sha256(raw), "user_overrides": list(sets or []),
                   "raw_snapshot": raw},
        "notice": raw["meta"]["data_notice"],
    }

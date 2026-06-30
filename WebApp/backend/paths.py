"""Filesystem locations and subprocess environment for the WebApp backend.

All paths are derived from this file's location so the GUI works regardless of
the absolute checkout path. The repository root is the ``NeRArch-Sim`` directory
(the parent of ``WebApp``).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# WebApp/backend/paths.py -> backend -> WebApp -> NeRArch-Sim
REPO_ROOT = Path(__file__).resolve().parents[2]

# The conda env lives next to the repo as ``../env`` in this deployment, but we
# fall back to the interpreter currently running the server.
_CANDIDATE_ENV = REPO_ROOT.parent / "env"
ENV_BIN = _CANDIDATE_ENV / "bin"

BUILD_PYPATH = REPO_ROOT / "build" / "Scheduler" / "cpp"
HW_CONFIG_DIR = REPO_ROOT / "Hardware" / "examples" / "hardware_configs"
OPT_CONFIG_DIR = REPO_ROOT / "Scheduler" / "optimization" / "configs"
PIPELINES_DIR = REPO_ROOT / "Operators" / "pipelines"
FRONTEND_DIST = REPO_ROOT / "WebApp" / "frontend" / "dist"
NERARCH_SIM = REPO_ROOT / "nerarch_sim"

# Where GUI-triggered runs and uploads are stored.
GUI_WORKDIR = REPO_ROOT / "WebApp" / "_gui_runs"
UPLOAD_DIR = GUI_WORKDIR / "uploads"

# Common scene folders shipped in the repo root (datasets).
KNOWN_SCENES = [
    "lego", "chair", "drums", "ficus", "hotdog", "materials", "mic", "ship",
    "bicycle", "bonsai", "counter", "garden", "kitchen", "room", "stump",
]


def python_executable() -> str:
    """Return the interpreter to run CLI subprocesses with.

    Prefer the sibling conda env's python (which has the built C++ module and
    torch), otherwise fall back to the server's own interpreter.
    """
    env_py = ENV_BIN / "python"
    if env_py.exists():
        return str(env_py)
    return sys.executable


def subprocess_env() -> dict:
    """Environment for CLI subprocesses: env/bin on PATH, PYTHONPATH set."""
    env = os.environ.copy()
    parts = []
    if ENV_BIN.exists():
        parts.append(str(ENV_BIN))
    if parts:
        env["PATH"] = os.pathsep.join(parts + [env.get("PATH", "")])
    pypath = [str(REPO_ROOT), str(BUILD_PYPATH)]
    existing = env.get("PYTHONPATH", "")
    if existing:
        pypath.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(pypath)
    # Quiet, non-interactive plotting during instrumentation/transform.
    env.setdefault("MPLBACKEND", "Agg")
    env.setdefault("DISABLE_TRACE_PLOT", "1")
    # Unbuffered child stdout so the live log console streams in real time
    # instead of flushing only at process exit.
    env["PYTHONUNBUFFERED"] = "1"
    return env


def ensure_workdirs() -> None:
    GUI_WORKDIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

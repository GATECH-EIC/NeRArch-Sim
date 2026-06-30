"""Async job runner: spawns the existing CLI (analyze / instrument) as a
subprocess, captures stdout, and broadcasts lines to WebSocket subscribers.

Running the real ``CLI/main.py`` (rather than importing command modules) keeps
the CLI path authoritative, isolates the ``nerarchsim_cpp`` import into the
child process, and gives us natural line-by-line progress.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from .paths import (GUI_WORKDIR, REPO_ROOT, ensure_workdirs,
                    python_executable, subprocess_env)

MAIN_PY = REPO_ROOT / "CLI" / "main.py"


@dataclass
class Run:
    id: str
    kind: str  # "analyze" | "instrument"
    cmd: List[str]
    output_dir: str
    status: str = "running"  # running | done | error
    returncode: Optional[int] = None
    created_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    log: List[str] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)
    _subscribers: Set[asyncio.Queue] = field(default_factory=set)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "returncode": self.returncode,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "output_dir": self.output_dir,
            "params": self.params,
            "log_lines": len(self.log),
        }


class JobManager:
    def __init__(self) -> None:
        self._runs: Dict[str, Run] = {}

    # ----------------------------------------------------------------- #
    def list_runs(self) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in sorted(
            self._runs.values(), key=lambda r: r.created_at, reverse=True)]

    def get_run(self, run_id: str) -> Optional[Run]:
        return self._runs.get(run_id)

    # ----------------------------------------------------------------- #
    def start_analyze(self, *, trace: str, hardware_config: str,
                      optimization_config: Optional[str] = None,
                      report_format: str = "html", no_ppa: bool = False,
                      basic_parser: bool = False, alpha: Optional[float] = None,
                      beta: Optional[float] = None) -> Run:
        ensure_workdirs()
        run_id = uuid.uuid4().hex[:12]
        out_dir = GUI_WORKDIR / f"run_{run_id}"
        cmd = [python_executable(), str(MAIN_PY), "analyze",
               str(trace), str(out_dir),
               "--hardware", str(hardware_config),
               "--report-format", report_format]
        if optimization_config:
            cmd += ["--optimization-config", str(optimization_config)]
        if no_ppa:
            cmd.append("--no-ppa")
        if basic_parser:
            cmd.append("--basic-parser")
        if alpha is not None:
            cmd += ["--alpha", str(alpha)]
        if beta is not None:
            cmd += ["--beta", str(beta)]
        run = Run(id=run_id, kind="analyze", cmd=cmd, output_dir=str(out_dir),
                  params={"trace": str(trace), "hardware_config": str(hardware_config),
                          "optimization_config": optimization_config,
                          "report_format": report_format, "no_ppa": no_ppa,
                          "basic_parser": basic_parser, "alpha": alpha, "beta": beta})
        self._runs[run_id] = run
        asyncio.create_task(self._run(run))
        return run

    def start_validate(self, *, trace: str, psnr_threshold: float = 35.0,
                       ablation_margin: float = 10.0, gt_parity_margin: float = 1.0,
                       no_ablation: bool = False, strict: bool = False) -> Run:
        ensure_workdirs()
        run_id = uuid.uuid4().hex[:12]
        out_dir = GUI_WORKDIR / f"validate_{run_id}"
        out_dir.mkdir(parents=True, exist_ok=True)
        report_prefix = out_dir / "operator_graph_validation_report"
        cmd = [python_executable(), str(MAIN_PY), "validate", str(trace),
               "--output-prefix", str(report_prefix),
               "--psnr-threshold", str(psnr_threshold),
               "--ablation-margin", str(ablation_margin),
               "--gt-parity-margin", str(gt_parity_margin)]
        if no_ablation:
            cmd.append("--no-ablation")
        if strict:
            cmd.append("--strict")
        run = Run(id=run_id, kind="validate", cmd=cmd, output_dir=str(out_dir),
                  params={"trace": str(trace), "psnr_threshold": psnr_threshold,
                          "ablation_margin": ablation_margin,
                          "gt_parity_margin": gt_parity_margin, "no_ablation": no_ablation,
                          "strict": strict,
                          "report_prefix": str(report_prefix)})
        self._runs[run_id] = run
        asyncio.create_task(self._run(run))
        return run

    def start_instrument(self, *, command: List[str]) -> Run:
        ensure_workdirs()
        run_id = uuid.uuid4().hex[:12]
        run = Run(id=run_id, kind="instrument", cmd=command,
                  output_dir=str(GUI_WORKDIR), params={"command": command})
        self._runs[run_id] = run
        asyncio.create_task(self._run(run))
        return run

    # ----------------------------------------------------------------- #
    async def _run(self, run: Run) -> None:
        await self._emit(run, f"$ {' '.join(run.cmd)}")
        try:
            proc = await asyncio.create_subprocess_exec(
                *run.cmd,
                cwd=str(REPO_ROOT),
                env=subprocess_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception as exc:  # noqa: BLE001
            run.status = "error"
            run.finished_at = time.time()
            await self._emit(run, f"[launch error] {exc}", final=True)
            return

        assert proc.stdout is not None
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", "replace").rstrip("\n")
            await self._emit(run, line)
        run.returncode = await proc.wait()
        run.status = "done" if run.returncode == 0 else "error"
        run.finished_at = time.time()
        await self._emit(run, f"[exit {run.returncode}]", final=True)

    async def _emit(self, run: Run, line: str, final: bool = False) -> None:
        run.log.append(line)
        msg = {"type": "log", "line": line}
        for q in list(run._subscribers):
            await q.put(msg)
        if final:
            done = {"type": "status", "status": run.status,
                    "returncode": run.returncode}
            for q in list(run._subscribers):
                await q.put(done)

    # ----------------------------------------------------------------- #
    async def subscribe(self, run: Run) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        # Replay existing log so late subscribers see full history.
        for line in run.log:
            await q.put({"type": "log", "line": line})
        if run.status != "running":
            await q.put({"type": "status", "status": run.status,
                         "returncode": run.returncode})
        run._subscribers.add(q)
        return q

    def unsubscribe(self, run: Run, q: asyncio.Queue) -> None:
        run._subscribers.discard(q)


JOBS = JobManager()

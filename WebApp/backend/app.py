"""FastAPI application for the NeRArch-Sim interactive GUI.

Serves a REST API under ``/api``, a WebSocket for live run logs, the static
results (self-contained topology viewer / report), and the built React frontend
at ``/``. Launch via ``./nerarch_sim gui``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, UploadFile, File, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import hw_schema, hw_serialize, results
from .jobs import JOBS
from .paths import FRONTEND_DIST, UPLOAD_DIR, ensure_workdirs

app = FastAPI(title="NeRArch-Sim GUI", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------- #
# Request models
# --------------------------------------------------------------------------- #
class GraphPayload(BaseModel):
    system: Dict[str, Any] = {}
    nodes: list = []
    edges: list = []


class SaveConfigPayload(BaseModel):
    name: str
    graph: GraphPayload


class RunPayload(BaseModel):
    trace: str
    hardware_config: str
    optimization_config: Optional[str] = None
    report_format: str = "html"
    no_ppa: bool = False
    basic_parser: bool = False
    alpha: Optional[float] = None
    beta: Optional[float] = None


class ValidatePayload(BaseModel):
    trace: str
    psnr_threshold: float = 35.0
    ablation_margin: float = 10.0
    gt_parity_margin: float = 1.0
    no_ablation: bool = False
    strict: bool = False


# --------------------------------------------------------------------------- #
# Meta
# --------------------------------------------------------------------------- #
@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "frontend_built": FRONTEND_DIST.exists()}


@app.get("/api/module-library")
def module_library() -> Dict[str, Any]:
    return hw_schema.get_module_library()


# --------------------------------------------------------------------------- #
# Hardware configs
# --------------------------------------------------------------------------- #
@app.get("/api/hardware-configs")
def hw_configs() -> Dict[str, Any]:
    return {"configs": hw_serialize.list_configs()}


@app.get("/api/hardware-configs/{stem}")
def hw_config_load(stem: str) -> Dict[str, Any]:
    try:
        cfg = hw_serialize.load_config_file(stem)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"config": cfg, "graph": hw_serialize.parse_config(cfg)}


@app.post("/api/hardware-configs/build")
def hw_config_build(graph: GraphPayload) -> Dict[str, Any]:
    cfg = hw_serialize.build_config(graph.dict())
    return {"config": cfg, "validation": hw_serialize.validate_config(cfg)}


@app.post("/api/hardware-configs/validate")
def hw_config_validate(graph: GraphPayload) -> Dict[str, Any]:
    cfg = hw_serialize.build_config(graph.dict())
    return hw_serialize.validate_config(cfg)


@app.post("/api/hardware-configs/save")
def hw_config_save(payload: SaveConfigPayload) -> Dict[str, Any]:
    cfg = hw_serialize.build_config(payload.graph.dict())
    validation = hw_serialize.validate_config(cfg)
    try:
        fname = hw_serialize.save_config_file(payload.name, cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    from .paths import HW_CONFIG_DIR
    return {"file": fname, "path": str(HW_CONFIG_DIR / fname),
            "config": cfg, "validation": validation}


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
@app.get("/api/pipelines")
def pipelines() -> Dict[str, Any]:
    return {"pipelines": results.list_pipelines()}


@app.get("/api/datasets")
def datasets() -> Dict[str, Any]:
    return {"datasets": results.list_datasets()}


@app.get("/api/optimization-configs")
def optimization_configs() -> Dict[str, Any]:
    return {"configs": results.list_optimization_configs()}


@app.get("/api/traces")
def traces() -> Dict[str, Any]:
    return {"traces": results.list_traces()}


@app.post("/api/traces/upload")
async def upload_trace(file: UploadFile = File(...)) -> Dict[str, Any]:
    ensure_workdirs()
    dest = UPLOAD_DIR / Path(file.filename).name
    data = await file.read()
    dest.write_bytes(data)
    return {"path": str(dest), "rel": dest.name, "size_bytes": len(data)}


# --------------------------------------------------------------------------- #
# Runs
# --------------------------------------------------------------------------- #
@app.post("/api/runs")
async def start_run(payload: RunPayload) -> Dict[str, Any]:
    run = JOBS.start_analyze(
        trace=payload.trace,
        hardware_config=payload.hardware_config,
        optimization_config=payload.optimization_config,
        report_format=payload.report_format,
        no_ppa=payload.no_ppa,
        basic_parser=payload.basic_parser,
        alpha=payload.alpha,
        beta=payload.beta,
    )
    return run.to_dict()


@app.get("/api/runs")
def list_runs() -> Dict[str, Any]:
    return {"runs": JOBS.list_runs()}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> Dict[str, Any]:
    run = JOBS.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return run.to_dict()


@app.get("/api/runs/{run_id}/results")
def run_results(run_id: str) -> Dict[str, Any]:
    run = JOBS.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return results.summarize_run(run.output_dir)


@app.get("/api/runs/{run_id}/topology", response_class=HTMLResponse)
def run_topology(run_id: str) -> Any:
    run = JOBS.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    p = results.topology_path(run.output_dir)
    if not p:
        raise HTTPException(status_code=404, detail="No topology generated")
    return HTMLResponse(p.read_text())


@app.get("/api/runs/{run_id}/report")
def run_report(run_id: str) -> Any:
    run = JOBS.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    p = results.report_path(run.output_dir)
    if not p:
        raise HTTPException(status_code=404, detail="No report generated")
    if p.suffix == ".json":
        return JSONResponse(json.loads(p.read_text()))
    if p.suffix == ".html":
        return HTMLResponse(p.read_text())
    return FileResponse(str(p))


@app.post("/api/validate")
async def start_validate(payload: ValidatePayload) -> Dict[str, Any]:
    run = JOBS.start_validate(
        trace=payload.trace,
        psnr_threshold=payload.psnr_threshold,
        ablation_margin=payload.ablation_margin,
        gt_parity_margin=payload.gt_parity_margin,
        no_ablation=payload.no_ablation,
        strict=payload.strict,
    )
    return run.to_dict()


@app.get("/api/runs/{run_id}/validation")
def run_validation(run_id: str) -> Dict[str, Any]:
    run = JOBS.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    prefix = run.params.get("report_prefix")
    if not prefix:
        raise HTTPException(status_code=400, detail="Run is not a validation run")
    report_json = Path(f"{prefix}.json")
    if not report_json.exists():
        # Not ready yet (or failed before writing).
        return {"ready": False, "status": run.status, "returncode": run.returncode}
    report = json.loads(report_json.read_text())
    # Expose images via the dedicated endpoint instead of raw filesystem paths.
    func = report.get("functional") or {}
    images: Dict[str, str] = {}
    if func.get("ground_truth_image"):
        images["ground_truth"] = f"/api/runs/{run_id}/validation-image/ground_truth"
    if func.get("nerfstudio_render_image"):
        images["nerfstudio_render"] = f"/api/runs/{run_id}/validation-image/nerfstudio_render"
    if func.get("replay_image"):
        images["replay"] = f"/api/runs/{run_id}/validation-image/replay"
    for a in func.get("ablations", []) or []:
        if a.get("image"):
            images[f"ablation_{a['stage']}"] = f"/api/runs/{run_id}/validation-image/ablation_{a['stage']}"
    return {"ready": True, "status": run.status, "report": report, "images": images}


@app.get("/api/runs/{run_id}/validation-image/{name}")
def run_validation_image(run_id: str, name: str) -> Any:
    run = JOBS.get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    prefix = run.params.get("report_prefix")
    if not prefix:
        raise HTTPException(status_code=400, detail="Run is not a validation run")
    suffix_map = {
        "replay": "_replay.png",
        "ground_truth": "_ground_truth.png",
        "nerfstudio_render": "_nerfstudio_render.png",
        "reference_panel": "_nerfstudio_render.png",  # back-compat alias
    }
    if name in suffix_map:
        path = Path(f"{prefix}{suffix_map[name]}")
    elif name.startswith("ablation_"):
        stage = name[len("ablation_"):]
        path = Path(f"{prefix}_ablation_{stage}.png")
    else:
        raise HTTPException(status_code=400, detail="Unknown image name")
    if not path.exists():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(str(path), media_type="image/png")


@app.websocket("/api/runs/{run_id}/logs")
async def run_logs(ws: WebSocket, run_id: str) -> None:
    await ws.accept()
    run = JOBS.get_run(run_id)
    if not run:
        await ws.send_json({"type": "error", "message": "Run not found"})
        await ws.close()
        return
    q = await JOBS.subscribe(run)
    try:
        while True:
            msg = await q.get()
            await ws.send_json(msg)
            if msg.get("type") == "status":
                # Keep socket open briefly so client can read final state.
                break
    except WebSocketDisconnect:
        pass
    finally:
        JOBS.unsubscribe(run, q)
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------------- #
# Frontend (built SPA). Mounted last so /api takes precedence.
# --------------------------------------------------------------------------- #
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="spa")
else:
    @app.get("/")
    def _no_frontend() -> HTMLResponse:
        return HTMLResponse(
            "<h2>NeRArch-Sim GUI</h2><p>Frontend not built yet. Run "
            "<code>./nerarch_sim gui --build</code> or build "
            "<code>WebApp/frontend</code> with <code>npm run build</code>.</p>"
        )

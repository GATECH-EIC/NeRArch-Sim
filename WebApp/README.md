# NeRArch-Sim Studio (Interactive GUI)

A local web interface for NeRArch-Sim so you can configure hardware, pick a
workload/dataflow, run the simulator, and inspect results without touching the
command line. The existing `./nerarch_sim` CLI is unchanged and still works.

```
WebApp/
  backend/     FastAPI app (REST + WebSocket); spawns the CLI for runs
  frontend/    React + Vite + TypeScript SPA (React Flow hardware builder)
  _gui_runs/   GUI-triggered run outputs + uploads (auto-created)
```

## Quick start

```bash
# from the repo root, with the conda env active (Node was installed into it)
./nerarch_sim gui --build      # first time: builds the frontend, then serves
# subsequent launches (frontend already built):
./nerarch_sim gui
```

Then open http://127.0.0.1:8000 . Flags: `--host`, `--port`, `--build`
(npm install + build before serving), `--reload` (dev autoreload).

### Dev mode (hot reload)

```bash
# terminal 1 - backend
./nerarch_sim gui                       # serves API on :8000
# terminal 2 - frontend dev server (proxies /api to :8000)
cd WebApp/frontend && npm run dev        # http://localhost:5173
```

## Two tabs (before / after simulation)

- Configure (before):
  - Hardware Builder - drag Compute / SRAM / I/O / DRAM blocks onto the canvas,
    wire them up (Compute -> SRAM = write, SRAM -> Compute = read, SRAM -> DRAM =
    backing), and click any node to edit its parameters in the inspector
    (precision, pipelining/unroll/partition, sizing, parallelism, interface,
    PPA). Load an existing config (e.g. `icarus`, `neurex`, `lumina`), validate,
    or save it as a new `*_config.json` in `Hardware/examples/hardware_configs`.
  - Workload - pipeline, dataset/scene, rays (B) x samples (N).
  - Dataflow/Scheduler - DAGS `alpha`/`beta` weights, optimization config.
  - Run - choose an execution-DAG trace (`.pkl`, discovered or uploaded), set
    options, and click Run. A "Validate operator graph after run" toggle (with
    PSNR/ablation thresholds) and a standalone "Validate graph" action run the
    operator-graph validator on the selected trace.
- Results (after): PPA cards, schedule Gantt, the interactive memory-topology
  viewer (embedded), per-SRAM data-flow table, a link to the full report, and an
  operator-graph validation panel (verdict; three PSNRs - replay-vs-render
  fidelity, replay-vs-GT, nerfstudio-vs-GT; GT-parity result; per-stage ablation
  table; and a ground-truth / nerfstudio-render / operator-graph-replay image strip).
- Runs: history + a live log console (streamed over WebSocket) for each run.

## How runs work

The backend spawns the real CLI as a subprocess:

```
python CLI/main.py analyze <trace.pkl> WebApp/_gui_runs/run_<id> \
  --hardware <config.json> [--optimization-config ...] \
  --report-format html [--no-ppa] [--basic-parser] [--alpha A --beta B]
```

with `PATH`/`PYTHONPATH` pointing at the conda env and the built C++ module.
This keeps the CLI authoritative and streams stdout to the Runs console.

v1 runs operate on an existing `execution_dag.pkl` trace (instrumentation from
scratch needs nerfstudio + GPU + dataset and is out of scope for the in-browser
run button).

## API surface (for scripting)

- `GET  /api/module-library` - inspector field schema
- `GET  /api/hardware-configs` , `GET /api/hardware-configs/{stem}`
- `POST /api/hardware-configs/{build,validate,save}`
- `GET  /api/pipelines | /api/datasets | /api/optimization-configs | /api/traces`
- `POST /api/traces/upload`
- `POST /api/runs` , `GET /api/runs` , `GET /api/runs/{id}/results`
- `GET  /api/runs/{id}/topology` , `GET /api/runs/{id}/report`
- `POST /api/validate` , `GET /api/runs/{id}/validation` , `GET /api/runs/{id}/validation-image/{name}`
- `WS   /api/runs/{id}/logs`

## Requirements

- Backend: `fastapi`, `uvicorn[standard]`, `python-multipart` (pip-installed
  into the env). The C++ scheduler must be built (`./build_cpp.sh`).
- Frontend build: Node.js / npm (installed into the conda env via
  `conda install -c conda-forge nodejs`).

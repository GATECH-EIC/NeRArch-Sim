# NeRArch-Sim Revision Changes

Changes made in response to ISCA 2026 reviewer feedback.

## Operator-Graph Validation (`nerarch_sim validate`)

A first-class validator for the captured/transformed operator graph, in
`Instrumentation/operator_graph_validation.py` and exposed as `nerarch_sim validate`.
It runs three layers and emits `operator_graph_validation_report.{json,md}` plus
replay/ablation images with an overall PASS/FAIL verdict:

- **Structural** — DAG acyclicity, taxonomy-stage coverage/order, renderer source
  wiring, and a non-degenerate op-type histogram (works without capture data).
- **Functional replay** — replays captured per-sample field outputs into an image and
  compares it three ways against nerfstudio's reference montage
  (`cat([ground_truth, rgb_coarse, rgb_fine])`): *replay vs nerfstudio render*
  (extraction fidelity, gates the verdict), *replay vs ground truth* (our quality),
  and *nerfstudio render vs ground truth* (nerfstudio's quality). The fidelity number
  uses the *forced-recompute* mode, which ignores captured weights and recomputes them
  from captured density + sample geometry, proving the sampling→field→blending chain
  (anti-cheat). A **GT-parity** check requires our replay-vs-GT to stay within ~1 dB of
  nerfstudio's own render-vs-GT, so we do not lose quality. (PSNR vs ground truth is
  *reported* but does not gate the verdict, since it is capped by the trained model's
  quality, ~27 dB, even when extraction is perfect.)
- **Stage ablation** — zeroes/perturbs each stage and requires PSNR to drop by
  ≥ margin, proving every stage materially contributes.

On `traces/vanilla_traces` the verdict is PASS (structural PASS, replay-vs-render
PSNR ≈ 49 dB ≥ 35 dB, replay-vs-GT ≈ 27.0 dB vs nerfstudio-vs-GT ≈ 27.0 dB so GT-parity
delta ≈ 0.04 dB, every stage ablation drops ≥ 24 dB). Captures without `render_capture/`
return a clean structural-only result. NeRF volumetric replay only; 3DGS alpha-blend
replay is a documented follow-up. The GUI adds a "Validate operator graph after run"
toggle and a standalone "Validate graph" action, with a Results panel showing the
verdict, all three PSNRs, the GT-parity result, the per-stage ablation table, and a
ground-truth / nerfstudio-render / operator-graph-replay image strip.

## Interactive GUI: NeRArch-Sim Studio

A local web interface (FastAPI backend + React/Vite frontend) under `WebApp/`,
launched with `./nerarch_sim gui --build`. It provides a drag-and-drop hardware
builder that emits the standard `*_config.json`, workload/dataflow controls, a
Run button with a live log console (WebSocket), and a Results tab with PPA cards,
a schedule Gantt, the embedded memory-topology viewer, and per-SRAM traffic.
Runs reuse the existing CLI (`analyze`) as a subprocess, so the command-line path
is unchanged. New CLI: `gui` subcommand, plus optional `--alpha/--beta` on
`analyze`/`schedule` to set the DAGS scoring weights. See `WebApp/README.md`.

## New Accelerator: Lumina

Lumina (ISCA'25) is a 3DGS accelerator with sorting-sharing and radiance caching.

- **Hardware config**: `Hardware/examples/hardware_configs/lumina_config.json`
  - LuminCore: 8×8 NRU array (64 NRUs, 256 PEs) for rasterization
  - LuminCache: 52 KB, 4-way set-associative radiance cache
  - Feature Buffer: 176 KB (double-buffered), Output Buffer: 6 KB
  - Memory bindings: SRAM blocks with per-bank per-port configuration
  - Target: 12nm, 1 GHz, 1.05 mm²
- **SystemC hardware modules**:
  - `Hardware/A1_cmod/Blending/NRU/NRU.h` — Neural Rendering Unit with frontend (alpha computation) and backend (color integration) pipeline stages
  - `Hardware/A1_cmod/Blending/LuminCache/LuminCache.h` — 4-way set-associative radiance cache with pseudo-LRU replacement
  - `Hardware/A1_cmod/Blending/include_lumina/LUMINAPackDef.h` — Type definitions for Lumina and 4DGS modules
- **Operator pipeline**: `Operators/pipelines/lumina_pipeline.py`
  - Frustum Culling → Sorting → SH Recompute → Initial Rasterization → Cache Lookup → Full Rasterization
  - Two concurrent paths: speculative sorting (GPU) + cached rasterization (LuminCore)
- **Scheduler config**: `Scheduler/optimization/configs/lumina_config.json`
  - Sorting-sharing (frame-level reuse), radiance caching (element-level reuse), alpha pruning, early termination
- **Linker entry**: `Hardware/S0_scripts/linker.json` → Lumina: NRU + LuminCache
- **Validation**: 7.8% FPS error (Tab. XI in manuscript)

## New Workload: 4D Gaussian Splatting (4DGS)

4DGS extends 3DGS to dynamic scenes by augmenting each Gaussian with a temporal dimension.

- **Operators**: `Operators/operators/sampling_operator.py`
  - `TemporalCullingOperator`: filters Gaussians outside the target temporal range
  - `TemporalProjectionOperator`: extracts 3D Gaussians from 4D at target timestamp
- **SystemC hardware modules**:
  - `Hardware/A1_cmod/Sample/TemporalCulling/TemporalCulling.h` — Temporal culling unit comparing Gaussian temporal extent against target timestamp
  - `Hardware/A1_cmod/Sample/TemporalProjection/TemporalProjection.h` — Temporal projection unit extracting 3D from 4D Gaussians
- **Operator pipeline**: `Operators/pipelines/fourdgs_pipeline.py`
  - Temporal Culling → Temporal Projection → Frustum Culling → Sorting → SH → Alpha Blending
  - All downstream operators reused from standard 3DGS pipeline
- **Scheduler config**: `Scheduler/optimization/configs/fourdgs_config.json`
  - Temporal culling (element-level skip), alpha pruning, early termination
- **Linker entry**: `Hardware/S0_scripts/linker.json` → 4DGS: TemporalCulling + TemporalProjection
- **Validation**: 5.9% FPS error on GBU with Flame Steak scene (Tab. XII in manuscript)

## Memory Modeling & Analysis

- **C++ memory model** (`Scheduler/cpp/src/memory_model.cpp`):
  - Three-tier model: multi-level cache/DRAM hierarchy + banked SRAM with port contention + Ramulator 2.0
  - Per-SRAM traffic diagnostics: `dram_traffic_bytes`, `bank_conflicts`, `has_onchip_writer`, `is_streaming`
  - Shared-memory contention factor for SoC scenarios
- **Per-SRAM diagnostics** in `scheduled_ir.json` → `derived_metrics.memory_model.per_sram_traffic`
- **Memory topology viewer** (`CLI/commands/topo_cmd.py`):
  - Interactive paper-quality visualization of hardware module ↔ SRAM ↔ DRAM connectivity
  - Per-operator edge highlighting with data traffic labels
  - Run: `./nerarch_sim topo <output_dir> --hardware <config.json>`
- **Hardware configs updated** with `memory_bindings` and `sram_blocks`:
  - `icarus_config.json`: Input/Output FIFOs, frequency memory, weight memories, activation ping-pong
  - `neurex_config.json`: Grid Cache, Subgrid Buffer, position/weight/I-O buffers
  - `gscore_config.json`: Gaussian Input FIFO, Tile List Buffer, Sorting Buffer, GFeat Buffer
  - `lumina_config.json`: Feature Buffer, LuminCache SRAM, Output Buffer
- **Proxy memory simulator** (`scripts/memory_proxy_sim.py`):
  - Computes per-SRAM data flow and bank conflict analysis for ICARUS, NeuRex, GSCore
  - Cross-checked against paper-reported architecture specs


#!/usr/bin/env bash
# Multi-scene reconstruct + instrument + transform + validate driver.
#
# Stages (idempotent):
#   1. Train vanilla-nerf for each scene (skips if a config.yml already exists).
#   2. Instrumented ns-eval --enable-trace -> traces/<scene>_traces.
#   3. nerarch_sim validate per scene (transform + structural + PSNR + ablation).
#   4. Aggregate traces/scene_validation_summary.md.
#
# Usage:
#   scripts/run_scene_validation.sh            # all stages, all scenes
#   FORCE_TRAIN=1 scripts/run_scene_validation.sh   # retrain even if config exists
#   FORCE_EVAL=1  scripts/run_scene_validation.sh   # re-eval even if trace exists
#   SCENES="lego mic" scripts/run_scene_validation.sh   # subset

set -u -o pipefail

# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
ENV_BIN="/research/data/transfer/data/nerfarchsim/env/bin"
export PATH="$ENV_BIN:$PATH"
export PYTHONPATH="$REPO_ROOT:$REPO_ROOT/Operators:$REPO_ROOT/Instrumentation:$REPO_ROOT/build/Scheduler/cpp:${PYTHONPATH:-}"

PY="$ENV_BIN/python"
TRACE_CONFIG="$REPO_ROOT/nerfstudio/nerfstudio/instrumentation/trace_config.json"
ITERS="${ITERS:-10000}"
LOG_DIR="$REPO_ROOT/logs/scene_validation"
mkdir -p "$LOG_DIR" "$REPO_ROOT/traces"

# Scene table: "<scene>:<type>:<gpu>"; type in {blender, colmap}.
# mic is trained already and is skipped automatically by the config.yml check.
ALL_SCENES=(
  "lego:blender:0"
  "materials:blender:1"
  "mic:blender:2"
  "kitchen:colmap:3"
  "bicycle:colmap:4"
)

# Optional subset via SCENES="lego mic".
declare -a SCENE_ROWS=()
if [[ -n "${SCENES:-}" ]]; then
  for want in $SCENES; do
    for row in "${ALL_SCENES[@]}"; do
      [[ "${row%%:*}" == "$want" ]] && SCENE_ROWS+=("$row")
    done
  done
else
  SCENE_ROWS=("${ALL_SCENES[@]}")
fi

scene_of() { echo "${1%%:*}"; }
type_of()  { local r="$1"; r="${r#*:}"; echo "${r%%:*}"; }
gpu_of()   { echo "${1##*:}"; }

find_config() { find "output_result/$1/vanilla-nerf" -name config.yml 2>/dev/null | sort | tail -1; }

# --------------------------------------------------------------------------- #
# Stage 1 - Train (parallel, background per GPU)
# --------------------------------------------------------------------------- #
echo "================ Stage 1: train ================"
declare -a TRAIN_PIDS=()
for row in "${SCENE_ROWS[@]}"; do
  scene="$(scene_of "$row")"; stype="$(type_of "$row")"; gpu="$(gpu_of "$row")"
  existing="$(find_config "$scene")"
  if [[ -n "$existing" && -z "${FORCE_TRAIN:-}" ]]; then
    echo "[$scene] reuse existing config: $existing"
    continue
  fi
  log="$LOG_DIR/train_${scene}.log"
  echo "[$scene] training on GPU $gpu ($stype) -> $log"
  if [[ "$stype" == "blender" ]]; then
    CUDA_VISIBLE_DEVICES="$gpu" ns-train vanilla-nerf \
      --data "$scene" --output-dir output_result --experiment-name "$scene" \
      --max-num-iterations "$ITERS" --vis tensorboard \
      --viewer.quit-on-train-completion True \
      blender-data > "$log" 2>&1 &
  else
    # 360 COLMAP scenes: use the precomputed images_4 folder. The precomputed
    # downscales were generated with round() rounding, so we must match that
    # (default is floor) or camera/image dims mismatch by 1 -> IndexError.
    CUDA_VISIBLE_DEVICES="$gpu" ns-train vanilla-nerf \
      --data "$scene" --output-dir output_result --experiment-name "$scene" \
      --max-num-iterations "$ITERS" --vis tensorboard \
      --viewer.quit-on-train-completion True \
      colmap --colmap-path sparse/0 --images-path images \
      --downscale-factor 4 --downscale-rounding-mode round > "$log" 2>&1 &
  fi
  TRAIN_PIDS+=("$!")
done
if [[ ${#TRAIN_PIDS[@]} -gt 0 ]]; then
  echo "Waiting for ${#TRAIN_PIDS[@]} training job(s)..."
  fail=0
  for pid in "${TRAIN_PIDS[@]}"; do wait "$pid" || fail=1; done
  [[ "$fail" -ne 0 ]] && echo "WARNING: at least one training job returned non-zero (see $LOG_DIR)."
fi

# Verify configs exist.
for row in "${SCENE_ROWS[@]}"; do
  scene="$(scene_of "$row")"
  if [[ -z "$(find_config "$scene")" ]]; then
    echo "ERROR: no config.yml for $scene after training; check $LOG_DIR/train_${scene}.log" >&2
  fi
done

# --------------------------------------------------------------------------- #
# Stage 2 - Instrumented eval + trace (parallel, background per GPU)
# --------------------------------------------------------------------------- #
echo "================ Stage 2: instrumented eval + trace ================"
declare -a EVAL_PIDS=()
for row in "${SCENE_ROWS[@]}"; do
  scene="$(scene_of "$row")"; gpu="$(gpu_of "$row")"
  out="traces/${scene}_traces"
  cfg="$(find_config "$scene")"
  if [[ -z "$cfg" ]]; then
    echo "[$scene] SKIP eval (no config)"; continue
  fi
  if [[ -f "$out/execution_dag.pkl" && -f "$out/render_capture/manifest.json" && -z "${FORCE_EVAL:-}" ]]; then
    echo "[$scene] reuse existing trace: $out"; continue
  fi
  mkdir -p "$out"
  log="$LOG_DIR/eval_${scene}.log"
  echo "[$scene] eval+trace on GPU $gpu -> $out ($log)"
  DISABLE_TRACE_PLOT=1 CUDA_VISIBLE_DEVICES="$gpu" ns-eval \
    --load-config "$cfg" \
    --render-output-path "$out" \
    --enable-trace \
    --trace-config-path "$TRACE_CONFIG" \
    --eval-image-indices 0 > "$log" 2>&1 &
  EVAL_PIDS+=("$!")
done
if [[ ${#EVAL_PIDS[@]} -gt 0 ]]; then
  echo "Waiting for ${#EVAL_PIDS[@]} eval job(s)..."
  for pid in "${EVAL_PIDS[@]}"; do wait "$pid" || true; done
fi

# --------------------------------------------------------------------------- #
# Stage 3 - Transform + validate (sequential; fast)
# --------------------------------------------------------------------------- #
echo "================ Stage 3: validate ================"
for row in "${SCENE_ROWS[@]}"; do
  scene="$(scene_of "$row")"
  out="traces/${scene}_traces"
  if [[ ! -f "$out/execution_dag.pkl" ]]; then
    echo "[$scene] SKIP validate (no trace)"; continue
  fi
  log="$LOG_DIR/validate_${scene}.log"
  echo "[$scene] validating -> $log"
  "$PY" CLI/main.py validate "$out" \
    --output-prefix "$out/operator_graph_validation_report" > "$log" 2>&1
  echo "[$scene] validate exit=$? verdict=$(grep -m1 '"verdict"' "$out/operator_graph_validation_report.json" 2>/dev/null | tr -d ' ,' || echo n/a)"
done

# --------------------------------------------------------------------------- #
# Stage 4 - Summary
# --------------------------------------------------------------------------- #
echo "================ Stage 4: summary ================"
SCENE_LIST="$(for row in "${SCENE_ROWS[@]}"; do scene_of "$row"; done | tr '\n' ' ')"
SCENES_ARG="$SCENE_LIST" "$PY" - <<'PYEOF'
import json, os
scenes = os.environ.get("SCENES_ARG", "").split()
rows = []
for s in scenes:
    p = f"traces/{s}_traces/operator_graph_validation_report.json"
    if not os.path.exists(p):
        rows.append((s, "MISSING", "-", "-", "-", "-", "-")); continue
    r = json.load(open(p))
    f = r.get("functional") or {}
    abl = f.get("ablations") or []
    abl_str = ", ".join(f"{a['stage']}:{a['psnr_drop']}" for a in abl) if abl else "-"
    parity = "-"
    if f.get("gt_parity_checked"):
        parity = f"{f.get('gt_parity_delta')} ({'PASS' if f.get('gt_parity_pass') else 'FAIL'})"
    rows.append((
        s, r.get("verdict", "?"),
        f.get("psnr_replay_vs_render", "-"),
        f.get("psnr_replay_vs_gt", "-"),
        f.get("psnr_nerfstudio_vs_gt", "-"),
        parity, abl_str,
    ))

lines = ["# Multi-Scene Operator-Graph Validation Summary", "",
         "| scene | verdict | replay-vs-render (dB) | replay-vs-GT (dB) | nerfstudio-vs-GT (dB) | GT-parity delta | ablation drops (dB) |",
         "|---|---|---|---|---|---|---|"]
for r in rows:
    lines.append("| " + " | ".join(str(x) for x in r) + " |")
out = "\n".join(lines) + "\n"
open("traces/scene_validation_summary.md", "w").write(out)
print(out)
PYEOF

echo "Done. Summary: traces/scene_validation_summary.md  (logs in $LOG_DIR)"

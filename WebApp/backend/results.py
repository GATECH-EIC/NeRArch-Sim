"""Read run artifacts and discover inputs (traces, pipelines, datasets)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .paths import (HW_CONFIG_DIR, KNOWN_SCENES, OPT_CONFIG_DIR, PIPELINES_DIR,
                    REPO_ROOT)


def _read_json(p: Path) -> Optional[dict]:
    try:
        return json.loads(p.read_text())
    except Exception:  # noqa: BLE001
        return None


def summarize_run(output_dir: str) -> Dict[str, Any]:
    out = Path(output_dir)
    sched = _read_json(out / "scheduling" / "scheduled_ir.json")
    stats = _read_json(out / "reports" / "statistics.json")
    result: Dict[str, Any] = {
        "output_dir": str(out),
        "has_topology": (out / "reports" / "topology_view.html").exists(),
        "has_report": _find_report(out) is not None,
    }
    if not sched:
        result["available"] = False
        return result
    result["available"] = True
    ppa = sched.get("ppa_metrics", {})
    dm = sched.get("derived_metrics", {})
    mm = dm.get("memory_model", {}) if isinstance(dm, dict) else {}
    ss = sched.get("system_schedule", {})
    result["accelerator_name"] = sched.get("accelerator_name") or (
        stats.get("accelerator_name") if stats else None)
    result["ppa"] = {
        "total_area_um2": ppa.get("total_area_um2"),
        "total_power_uw": ppa.get("total_power_uw"),
        "sram_area_um2": dm.get("sram_area_um2"),
        "logic_area_um2": dm.get("logic_area_um2"),
        "sram_total_power_uw": dm.get("sram_total_power_uw"),
    }
    result["performance"] = {
        "fps": dm.get("fps"),
        "frame_time_s": dm.get("frame_time_s"),
        "energy_per_frame_j": dm.get("energy_per_frame_j"),
        "total_cycles": ss.get("total_cycles"),
        "target_frequency_mhz": dm.get("target_frequency_mhz"),
        "technology_node_nm": dm.get("technology_node_nm"),
    }
    result["per_sram_traffic"] = mm.get("per_sram_traffic", {}) if isinstance(mm, dict) else {}
    # Schedule entries (cap to keep payload light for the Gantt).
    entries = ss.get("entries", []) if isinstance(ss, dict) else []
    result["schedule"] = {
        "total_cycles": ss.get("total_cycles"),
        "entry_count": len(entries),
        "entries": entries[:4000],
    }
    return result


def _find_report(out: Path) -> Optional[Path]:
    for cand in ("analysis_report.html", "analysis_report.json", "analysis_report.txt"):
        p = out / "reports" / cand
        if p.exists():
            return p
    return None


def report_path(output_dir: str) -> Optional[Path]:
    return _find_report(Path(output_dir))


def topology_path(output_dir: str) -> Optional[Path]:
    p = Path(output_dir) / "reports" / "topology_view.html"
    return p if p.exists() else None


def list_traces() -> List[Dict[str, Any]]:
    """Discover *.pkl traces in the repo, excluding env/site-packages and build."""
    seen = set()
    out: List[Dict[str, Any]] = []
    for p in REPO_ROOT.rglob("*.pkl"):
        s = str(p)
        if "site-packages" in s or "/build/" in s or "/_gui_runs/" in s:
            continue
        if "execution_dag" not in p.name and "dag" not in p.name.lower():
            # Keep it focused on DAG traces.
            continue
        rp = str(p.relative_to(REPO_ROOT))
        if rp in seen:
            continue
        seen.add(rp)
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        out.append({"path": str(p), "rel": rp, "size_bytes": size})
    return sorted(out, key=lambda d: d["rel"])


def list_pipelines() -> List[Dict[str, str]]:
    out = []
    for p in sorted(PIPELINES_DIR.glob("*_pipeline.py")):
        out.append({"file": p.name, "name": p.stem.replace("_pipeline", "")})
    return out


def list_optimization_configs() -> List[Dict[str, Any]]:
    out = []
    for p in sorted(OPT_CONFIG_DIR.glob("*.json")):
        data = _read_json(p) or {}
        out.append({
            "file": p.name,
            "path": str(p),
            "name": data.get("name", p.stem),
            "enabled_optimizations": data.get("enabled_optimizations", []),
            "optimizations": [o.get("name") for o in data.get("optimizations", [])
                              if isinstance(o, dict)],
        })
    return out


def list_datasets() -> List[Dict[str, Any]]:
    out = []
    for name in KNOWN_SCENES:
        p = REPO_ROOT / name
        if p.is_dir():
            out.append({"name": name, "path": str(p)})
    return out


def list_hardware_files() -> List[str]:
    return [p.name for p in sorted(HW_CONFIG_DIR.glob("*.json"))]

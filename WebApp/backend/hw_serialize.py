"""Convert between the GUI node-graph and hardware-config JSON, plus validation.

Graph payload shape (from the React Flow editor)::

    {
      "system": {accelerator_name, accelerator_type, target_frequency_mhz,
                 technology_node_nm, supply_voltage_v, memory_model_version},
      "nodes": [{"id", "kind": compute|sram|dram|io, "name",
                 "data": {dotted.key: value}, "position": {x, y}}],
      "edges": [{"id", "source", "target", "kind": read|write|dataflow|backing}]
    }

The emitted JSON matches the schema in ``Hardware/examples/hardware_configs``
(e.g. ``icarus_config.json``): ``hardware_modules``, ``sram_blocks``,
``memory_bindings``, ``memory_hierarchy``, ``system_specifications``.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .paths import HW_CONFIG_DIR, REPO_ROOT

# SRAM density model (matches ICARUS filled values + ppa_estimator.cpp heuristic).
SRAM_AREA_PER_KB = 1758.0
SRAM_STATIC_UW_PER_KB = 48.8
SRAM_DYNAMIC_UW_PER_KB = 586.0


# --------------------------------------------------------------------------- #
# Dotted-key helpers
# --------------------------------------------------------------------------- #
def _unflatten(data: Dict[str, Any]) -> Dict[str, Any]:
    """Turn {"performance.latency_cycles": 1} into {"performance": {...}}."""
    out: Dict[str, Any] = {}
    for key, value in data.items():
        if value in ("", None):
            # Skip blanks so we don't emit empty strings for optional fields.
            continue
        parts = key.split(".")
        cur = out
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value
    return out


def _flatten(data: Dict[str, Any], prefix: str = "") -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in data.items():
        full = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(_flatten(value, prefix=f"{full}."))
        else:
            out[full] = value
    return out


def _sram_ppa(size_kb: float, block: Dict[str, Any]) -> Dict[str, float]:
    """Fill area/power via the density model when not explicitly provided."""
    def pos(v):
        try:
            return float(v) > 0
        except (TypeError, ValueError):
            return False

    area = block.get("area_um2")
    static = block.get("static_power_uw")
    dynamic = block.get("dynamic_power_uw")
    if not pos(area):
        area = round(SRAM_AREA_PER_KB * size_kb, 1)
    if not pos(static):
        static = round(SRAM_STATIC_UW_PER_KB * size_kb, 1)
    if not pos(dynamic):
        dynamic = round(SRAM_DYNAMIC_UW_PER_KB * size_kb, 1)
    return {"area_um2": area, "static_power_uw": static, "dynamic_power_uw": dynamic}


# --------------------------------------------------------------------------- #
# Graph -> config
# --------------------------------------------------------------------------- #
def build_config(graph: Dict[str, Any]) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = graph.get("nodes", [])
    edges: List[Dict[str, Any]] = graph.get("edges", [])
    system: Dict[str, Any] = graph.get("system", {})

    by_id = {n["id"]: n for n in nodes}

    hardware_modules: Dict[str, Any] = {}
    sram_blocks: List[Dict[str, Any]] = []
    main_memory: Dict[str, Any] = {}
    l1: Dict[str, Any] = {}
    l2: Dict[str, Any] = {}

    # Map module_type -> {read:set, write:set} for memory_bindings.
    bindings: Dict[str, Dict[str, list]] = {}

    def add_binding(module_type: str, kind: str, sram_id: str):
        b = bindings.setdefault(module_type, {"read": [], "write": []})
        if sram_id not in b[kind]:
            b[kind].append(sram_id)

    # First pass: build module/sram/dram dicts.
    compute_type_by_id: Dict[str, str] = {}
    sram_id_by_node: Dict[str, str] = {}
    for n in nodes:
        kind = n.get("kind")
        name = n.get("name") or n.get("id")
        data = _unflatten(n.get("data", {}))
        if kind == "compute":
            mod = {
                "module_type": data.get("module_type", "FIELD_COMPUTATION"),
                "implementation": data.get("implementation", "generic"),
                "count": int(data.get("count", 1) or 1),
            }
            if "performance" in data:
                mod["performance"] = data["performance"]
            if "resources" in data:
                mod["resources"] = data["resources"]
            if "specifications" in data:
                mod["specifications"] = data["specifications"]
            hardware_modules[name] = mod
            compute_type_by_id[n["id"]] = mod["module_type"]
        elif kind in ("sram", "io"):
            size_kb = float(data.get("size_kb", 64) or 64)
            block = {
                "id": data.get("id", name),
                "unit": data.get("unit", ""),
                "size_kb": size_kb,
                "banks": int(data.get("banks", 1) or 1),
                "read_ports": int(data.get("read_ports", 1) or 1),
                "write_ports": int(data.get("write_ports", 1) or 1),
                "read_bw_gbps": float(data.get("read_bw_gbps", 512.0) or 512.0),
                "write_bw_gbps": float(data.get("write_bw_gbps", 512.0) or 512.0),
                "read_latency_cycles": int(data.get("read_latency_cycles", 1) or 1),
                "write_latency_cycles": int(data.get("write_latency_cycles", 1) or 1),
            }
            block.update(_sram_ppa(size_kb, data))
            sram_blocks.append(block)
            sram_id_by_node[n["id"]] = block["id"]
        elif kind == "dram":
            main_memory = {
                "type": data.get("type", "HBM2"),
                "size_gb": float(data.get("size_gb", 8) or 8),
                "bandwidth_gbps": float(data.get("bandwidth_gbps", 512.0) or 512.0),
                "latency_cycles": int(data.get("latency_cycles", 200) or 200),
            }
            if data.get("l1_size_kb"):
                l1 = {"size_kb": float(data["l1_size_kb"]),
                      "latency_cycles": int(data.get("l1_latency_cycles", 1) or 1)}
                if float(data.get("l1_hit_rate", 0) or 0) > 0:
                    l1["hit_rate"] = float(data["l1_hit_rate"])
            if data.get("l2_size_kb"):
                l2 = {"size_kb": float(data["l2_size_kb"]),
                      "latency_cycles": int(data.get("l2_latency_cycles", 10) or 10)}
                if float(data.get("l2_hit_rate", 0) or 0) > 0:
                    l2["hit_rate"] = float(data["l2_hit_rate"])

    # Second pass: edges -> memory_bindings (compute <-> sram).
    for e in edges:
        kind = e.get("kind")
        src, dst = e.get("source"), e.get("target")
        if kind not in ("read", "write"):
            continue
        # Identify the compute endpoint and the sram endpoint regardless of dir.
        compute_node = None
        sram_node = None
        for endpoint in (src, dst):
            if endpoint in compute_type_by_id:
                compute_node = endpoint
            if endpoint in sram_id_by_node:
                sram_node = endpoint
        if compute_node is None or sram_node is None:
            continue
        add_binding(compute_type_by_id[compute_node], kind,
                    sram_id_by_node[sram_node])

    cfg: Dict[str, Any] = {
        "accelerator_name": system.get("accelerator_name", "MY_ACCEL"),
        "accelerator_type": system.get("accelerator_type",
                                       "Neural Rendering Accelerator"),
        "hardware_modules": hardware_modules,
        "memory_model_version": int(system.get("memory_model_version", 2) or 2),
    }
    if sram_blocks:
        cfg["sram_blocks"] = sram_blocks
    if bindings:
        cfg["memory_bindings"] = bindings
    mh: Dict[str, Any] = {}
    if l1:
        mh["l1_cache"] = l1
    if l2:
        mh["l2_cache"] = l2
    if main_memory:
        mh["main_memory"] = main_memory
    if mh:
        cfg["memory_hierarchy"] = mh
    cfg["system_specifications"] = {
        "target_frequency_mhz": float(system.get("target_frequency_mhz", 1000)),
        "technology_node_nm": float(system.get("technology_node_nm", 28)),
        "sram_io": {
            "granule_bytes": 64,
            "read_bw_gbps": 1024.0,
            "write_bw_gbps": 1024.0,
            "read_latency_cycles": 2,
            "write_latency_cycles": 2,
        },
    }
    # supply_voltage_v is descriptive only (the simulator has no V*f power model),
    # so it is emitted only when a loaded config already carried it.
    if system.get("supply_voltage_v") not in (None, ""):
        cfg["system_specifications"]["supply_voltage_v"] = float(system["supply_voltage_v"])
    return cfg


# --------------------------------------------------------------------------- #
# Config -> graph
# --------------------------------------------------------------------------- #
def parse_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []

    sys_specs = cfg.get("system_specifications", {})
    system = {
        "accelerator_name": cfg.get("accelerator_name", "MY_ACCEL"),
        "accelerator_type": cfg.get("accelerator_type", "Neural Rendering Accelerator"),
        "target_frequency_mhz": sys_specs.get("target_frequency_mhz", 1000),
        "technology_node_nm": sys_specs.get("technology_node_nm", 28),
        "memory_model_version": cfg.get("memory_model_version", 1),
    }
    if "supply_voltage_v" in sys_specs:
        system["supply_voltage_v"] = sys_specs["supply_voltage_v"]

    # Layout columns: compute (x=0), sram (x=360), dram (x=720).
    type_to_nodeids: Dict[str, List[str]] = {}
    y = 0
    for name, mod in cfg.get("hardware_modules", {}).items():
        nid = f"compute::{name}"
        data = {"module_type": mod.get("module_type", "FIELD_COMPUTATION"),
                "implementation": mod.get("implementation", "generic"),
                "count": mod.get("count", 1)}
        for grp in ("performance", "resources", "specifications"):
            if isinstance(mod.get(grp), dict):
                data.update(_flatten({grp: mod[grp]}))
        nodes.append({"id": nid, "kind": "compute", "name": name,
                      "data": data, "position": {"x": 0, "y": y}})
        type_to_nodeids.setdefault(mod.get("module_type", ""), []).append(nid)
        y += 130

    sram_node_by_id: Dict[str, str] = {}
    y = 0
    for block in cfg.get("sram_blocks", []):
        sid = block.get("id") or block.get("name") or f"sram{y}"
        kind = "io" if "fifo" in str(sid).lower() else "sram"
        nid = f"{kind}::{sid}"
        data = {k: v for k, v in block.items()}
        if "name" in data and "id" not in data:
            data["id"] = data.pop("name")
        nodes.append({"id": nid, "kind": kind, "name": sid,
                      "data": data, "position": {"x": 360, "y": y}})
        sram_node_by_id[sid] = nid
        y += 110

    mh = cfg.get("memory_hierarchy", {})
    main = mh.get("main_memory", {}) if isinstance(mh, dict) else {}
    dram_data: Dict[str, Any] = {
        "type": main.get("type", "HBM2"),
        "size_gb": main.get("size_gb", 8),
        "bandwidth_gbps": main.get("bandwidth_gbps", main.get("dram_bandwidth_gbps", 512.0)),
        "latency_cycles": main.get("latency_cycles", 200),
    }
    if isinstance(mh.get("l1_cache"), dict):
        dram_data["l1_size_kb"] = mh["l1_cache"].get("size_kb", 0)
        dram_data["l1_latency_cycles"] = mh["l1_cache"].get("latency_cycles", 1)
        dram_data["l1_hit_rate"] = mh["l1_cache"].get("hit_rate", 0.0)
    if isinstance(mh.get("l2_cache"), dict):
        dram_data["l2_size_kb"] = mh["l2_cache"].get("size_kb", 0)
        dram_data["l2_latency_cycles"] = mh["l2_cache"].get("latency_cycles", 10)
        dram_data["l2_hit_rate"] = mh["l2_cache"].get("hit_rate", 0.0)
    dram_nid = "dram::main"
    nodes.append({"id": dram_nid, "kind": "dram", "name": "DRAM",
                  "data": dram_data, "position": {"x": 720, "y": 0}})

    # Edges from memory_bindings.
    eidx = 0
    for op_type, binding in cfg.get("memory_bindings", {}).items():
        for kind in ("read", "write"):
            for sid in binding.get(kind, []):
                snode = sram_node_by_id.get(sid)
                if not snode:
                    continue
                for cnode in type_to_nodeids.get(op_type, []):
                    edges.append({
                        "id": f"e{eidx}",
                        "source": cnode if kind == "write" else snode,
                        "target": snode if kind == "write" else cnode,
                        "kind": kind,
                    })
                    eidx += 1
    # Backing edges sram -> dram (visual only).
    for sid, snode in sram_node_by_id.items():
        edges.append({"id": f"e{eidx}", "source": snode, "target": dram_nid,
                      "kind": "backing"})
        eidx += 1

    return {"system": system, "nodes": nodes, "edges": edges}


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

    if not cfg.get("hardware_modules"):
        errors.append("Config has no 'hardware_modules'.")

    # Reuse the scheduler's Python loader to catch structural problems.
    try:
        import sys
        if str(REPO_ROOT) not in sys.path:
            sys.path.insert(0, str(REPO_ROOT))
        from Scheduler.mapping.hw_config import load_hw_config  # type: ignore
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump(cfg, tf)
            tmp = tf.name
        hwc = load_hw_config(tmp)
        Path(tmp).unlink(missing_ok=True)
        if not hwc.units:
            warnings.append("Loader produced 0 hardware units.")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"hw_config loader rejected the config: {exc}")

    # Strict memory-model checks (mirror memory_model.cpp for version >= 2).
    if int(cfg.get("memory_model_version", 1) or 1) >= 2:
        sram_blocks = cfg.get("sram_blocks", [])
        sram_ids = {b.get("id") for b in sram_blocks}
        bindings = cfg.get("memory_bindings", {})
        if sram_blocks and not bindings:
            errors.append(
                "memory_model_version>=2 requires 'memory_bindings' when "
                "'sram_blocks' are present.")
        for op_type, binding in bindings.items():
            for kind in ("read", "write"):
                for sid in binding.get(kind, []):
                    if sid not in sram_ids:
                        errors.append(
                            f"memory_bindings[{op_type}].{kind} references unknown "
                            f"SRAM id '{sid}'.")
        for b in sram_blocks:
            if float(b.get("read_bw_gbps", 0) or 0) <= 0 or \
               float(b.get("write_bw_gbps", 0) or 0) <= 0:
                warnings.append(
                    f"SRAM '{b.get('id')}' has non-positive bandwidth; the strict "
                    "memory model may fall back to system sram_io defaults.")

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


# --------------------------------------------------------------------------- #
# File operations
# --------------------------------------------------------------------------- #
def list_configs() -> List[Dict[str, Any]]:
    out = []
    for p in sorted(HW_CONFIG_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text())
            name = data.get("accelerator_name", p.stem)
        except Exception:  # noqa: BLE001
            name = p.stem
        out.append({"file": p.name, "stem": p.stem, "path": str(p),
                    "accelerator_name": name})
    return out


def load_config_file(stem: str) -> Dict[str, Any]:
    p = HW_CONFIG_DIR / f"{stem}.json"
    if not p.exists():
        raise FileNotFoundError(f"No hardware config '{stem}'.")
    return json.loads(p.read_text())


def save_config_file(stem: str, cfg: Dict[str, Any]) -> str:
    safe = "".join(c for c in stem if c.isalnum() or c in ("_", "-")).strip("_")
    if not safe:
        raise ValueError("Invalid config name.")
    p = HW_CONFIG_DIR / f"{safe}_config.json" if not safe.endswith("config") \
        else HW_CONFIG_DIR / f"{safe}.json"
    p.write_text(json.dumps(cfg, indent=2))
    return p.name

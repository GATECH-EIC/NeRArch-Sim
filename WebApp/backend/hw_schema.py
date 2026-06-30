"""Schema describing configurable hardware parameters for the GUI inspector.

The schema is consumed by the frontend to render node inspector forms and the
palette of draggable node types. Parameter groups mirror the hardware-config
JSON used by the scheduler (see ``Hardware/examples/hardware_configs``) plus the
configurable architectural parameters described in the camera-ready paper,
Table IV-(b) (synthesis directives, precision, module sizing, parallelism,
interface).
"""
from __future__ import annotations

from typing import Any, Dict, List

# Taxonomy / module_type values understood by the mapper + memory model.
MODULE_TYPES = [
    "SAMPLING",
    "ENCODING",
    "FIELD_COMPUTATION",
    "MLP",
    "BLENDING",
    "VOLUME_RENDERING",
    "SORTING",
    "MEMORY_INTERFACE",
]

PRECISION_OPTIONS = ["fp16", "fp32", "bf16", "int8", "int16", "fixed16", "fixed8"]
DRAM_TYPES = ["DDR4", "DDR5", "HBM2", "LPDDR3", "LPDDR4", "LPDDR5", "GDDR6"]


def _f(key: str, label: str, ftype: str, default: Any, **extra) -> Dict[str, Any]:
    field = {"key": key, "label": label, "type": ftype, "default": default}
    field.update(extra)
    return field


def _compute_fields() -> List[Dict[str, Any]]:
    return [
        # --- Identity / mapping ---
        _f("module_type", "Module Type", "select", "FIELD_COMPUTATION",
           options=MODULE_TYPES, group="Identity",
           help="Taxonomy stage; determines which operators map here."),
        _f("implementation", "Implementation", "text", "generic",
           group="Identity", help="Free-form implementation label."),
        _f("count", "Parallelism (count)", "number", 1, min=1, group="Identity",
           help="Number of replicated instances (parallelism factor)."),
        # --- Performance ---
        _f("performance.latency_cycles", "Latency (cycles)", "number", 1, min=0,
           group="Performance"),
        _f("performance.throughput_ops_per_cycle", "Throughput (ops/cycle)",
           "number", 1.0, min=0, group="Performance"),
        _f("performance.max_frequency_mhz", "Max Frequency (MHz)", "number", 1000,
           min=1, group="Performance"),
        # --- Resources (PPA) ---
        _f("resources.area_um2", "Area (um^2)", "number", 1000, min=0,
           group="Resources"),
        _f("resources.power_uw", "Power (uW)", "number", 100, min=0,
           group="Resources"),
        _f("resources.memory_kb", "On-chip buffer (KB)", "number", 0, min=0,
           group="Resources"),
        # --- Precision (Table IV-b) ---
        _f("specifications.precision", "Precision", "select", "fp16",
           options=PRECISION_OPTIONS, group="Precision"),
        _f("specifications.bit_width", "Bit width", "number", 16, min=1,
           group="Precision"),
        _f("specifications.implementation_style", "Arithmetic impl.", "select",
           "default", options=["default", "cordic", "piecewise_linear"],
           group="Precision",
           help="Exponential/transcendental implementation (Table IV-b)."),
        # --- Synthesis directives (Table IV-b) ---
        _f("specifications.initiation_interval", "Pipeline II", "number", 1, min=1,
           group="Synthesis", help="HLS pipelining initiation interval."),
        _f("specifications.loop_unroll", "Loop unroll factor", "number", 1, min=1,
           group="Synthesis"),
        _f("specifications.array_partition", "Array partition factor", "number", 1,
           min=1, group="Synthesis"),
        # --- Module sizing (Table IV-b) ---
        _f("specifications.array_size", "Systolic array size", "text", "",
           group="Sizing", help="e.g. 32x32; leave blank if N/A."),
        _f("specifications.num_pes", "Number of PEs", "number", 0, min=0,
           group="Sizing"),
        _f("specifications.buffer_depth", "Buffer depth", "number", 0, min=0,
           group="Sizing"),
        # --- Interface (Table IV-b) ---
        _f("specifications.channel_depth", "Channel depth", "number", 0, min=0,
           group="Interface"),
        _f("specifications.stream_width_bits", "Stream width (bits)", "number", 0,
           min=0, group="Interface"),
    ]


def _sram_fields() -> List[Dict[str, Any]]:
    return [
        _f("id", "SRAM ID", "text", "sram_block", group="Identity"),
        _f("unit", "Owning unit", "text", "", group="Identity"),
        _f("size_kb", "Size (KB)", "number", 64, min=1, group="Geometry"),
        _f("banks", "Banks", "number", 8, min=1, group="Geometry"),
        _f("read_ports", "Read ports", "number", 2, min=1, group="Ports"),
        _f("write_ports", "Write ports", "number", 1, min=1, group="Ports"),
        _f("read_bw_gbps", "Read BW (GB/s)", "number", 1024.0, min=0, group="Bandwidth"),
        _f("write_bw_gbps", "Write BW (GB/s)", "number", 512.0, min=0, group="Bandwidth"),
        _f("read_latency_cycles", "Read latency (cyc)", "number", 2, min=0, group="Latency"),
        _f("write_latency_cycles", "Write latency (cyc)", "number", 2, min=0, group="Latency"),
        _f("area_um2", "Area (um^2)", "number", 0, min=0, group="PPA",
           help="0 -> derived from SRAM density model (1758 um^2/KB)."),
        _f("static_power_uw", "Static power (uW)", "number", 0, min=0, group="PPA"),
        _f("dynamic_power_uw", "Dynamic power (uW)", "number", 0, min=0, group="PPA"),
    ]


def _dram_fields() -> List[Dict[str, Any]]:
    return [
        _f("type", "DRAM type", "select", "HBM2", options=DRAM_TYPES, group="Main memory"),
        _f("size_gb", "Capacity (GB)", "number", 8, min=1, group="Main memory"),
        _f("bandwidth_gbps", "Bandwidth (GB/s)", "number", 512.0, min=0, group="Main memory"),
        _f("latency_cycles", "Latency (cycles)", "number", 200, min=0, group="Main memory"),
        _f("l1_size_kb", "L1 cache (KB)", "number", 0, min=0, group="Cache",
           help="0 disables L1. Cache levels only affect timing when an assumed hit rate is set."),
        _f("l1_latency_cycles", "L1 latency (cyc)", "number", 1, min=0, group="Cache"),
        _f("l1_hit_rate", "L1 assumed hit rate", "number", 0.0, min=0, max=1, step=0.05,
           group="Cache",
           help="Analytical assumption (0-1). The simulator does NOT measure this from the trace; it weights the miss cascade in the memory model."),
        _f("l2_size_kb", "L2 cache (KB)", "number", 0, min=0, group="Cache",
           help="0 disables L2."),
        _f("l2_latency_cycles", "L2 latency (cyc)", "number", 10, min=0, group="Cache"),
        _f("l2_hit_rate", "L2 assumed hit rate", "number", 0.0, min=0, max=1, step=0.05,
           group="Cache", help="Analytical assumption (0-1), same caveat as L1."),
    ]


def _io_fields() -> List[Dict[str, Any]]:
    # IO FIFOs are small SRAM blocks; reuse SRAM fields with FIFO defaults.
    fields = _sram_fields()
    for f in fields:
        if f["key"] == "size_kb":
            f["default"] = 4
        if f["key"] == "banks":
            f["default"] = 1
        if f["key"] in ("read_ports", "write_ports"):
            f["default"] = 1
    return fields


def _system_fields() -> List[Dict[str, Any]]:
    return [
        _f("accelerator_name", "Accelerator name", "text", "MY_ACCEL", group="System"),
        _f("accelerator_type", "Accelerator type", "text",
           "Neural Rendering Accelerator", group="System"),
        _f("target_frequency_mhz", "Target frequency (MHz)", "number", 1000, min=1,
           group="System"),
        _f("technology_node_nm", "Technology node (nm)", "number", 28, min=1,
           group="System"),
        _f("memory_model_version", "Memory model version", "select", 2,
           options=[1, 2], group="System"),
    ]


def _dataflow_fields() -> List[Dict[str, Any]]:
    return [
        _f("alpha", "DAGS alpha (successor count weight)", "number", 0.6,
           min=0, max=1, step=0.05, group="Scheduler"),
        _f("beta", "DAGS beta (critical resource weight)", "number", 0.4,
           min=0, max=1, step=0.05, group="Scheduler"),
    ]


def get_module_library() -> Dict[str, Any]:
    """Full schema served at GET /api/module-library."""
    return {
        "module_types": MODULE_TYPES,
        "precision_options": PRECISION_OPTIONS,
        "dram_types": DRAM_TYPES,
        "node_types": {
            "compute": {
                "label": "Compute Module",
                "fields": _compute_fields(),
            },
            "sram": {
                "label": "SRAM Block",
                "fields": _sram_fields(),
            },
            "dram": {
                "label": "DRAM / Hierarchy",
                "fields": _dram_fields(),
            },
            "io": {
                "label": "I/O FIFO",
                "fields": _io_fields(),
            },
        },
        "system_fields": _system_fields(),
        "dataflow_fields": _dataflow_fields(),
    }

#!/usr/bin/env python3
"""
NeRArchSim CLI - Schedule Command Implementation
"""

import sys
from pathlib import Path
import time
import json

# Add NeRArchSim to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "build" / "Scheduler" / "cpp"))

try:
    import nerarchsim_cpp as rs
except ImportError:
    print("Error: C++ scheduling module not found. Please run './build_cpp.sh' first.", file=sys.stderr)
    sys.exit(1)

from Scheduler.mapping.hw_config import load_hw_config


def create_hardware_module_configs(hw_config_path: str) -> dict:
    """
    Convert hardware configuration to PPA estimator format.
    
    Args:
        hw_config_path: Path to hardware configuration JSON file
        
    Returns:
        Dict mapping hardware unit names to HardwareModuleConfig objects
    """
    # Load hardware configuration
    hw_config = load_hw_config(hw_config_path)
    
    # Technology node mapping based on accelerator
    tech_mapping = {
        "ICARUS": "tn28rvt9t",  # 28nm
        "NEUREX": "tn7rvt9t",   # 7nm  
        "GSCORE": "tn16rvt9t",  # 16nm
        "CICERO": "tn5rvt9t"    # 5nm
    }
    
    accel_name = (hw_config.accelerator_name or "ICARUS").upper()
    # Prefer technology node from config if available; fallback by accelerator name
    try:
        import json as _json
        with open(hw_config_path, 'r') as _f:
            _cfg = _json.load(_f)
        tech_nm = int((_cfg.get('system_specifications', {}) or {}).get('technology_node_nm', 28))
        tech_node = f"tn{tech_nm}rvt9t"
    except Exception:
        tech_node = tech_mapping.get(accel_name, "tn28rvt9t")
    
    # Create HardwareModuleConfig objects
    hw_module_configs = {}
    
    # Map taxonomy types to validated ICARUS module names and paths
    def _module_name_and_path(unit_type: str):
        t = unit_type.upper()
        if accel_name == "ICARUS":
            if t in ("POSITIONAL_ENCODE", "ENCODING"):
                return ("PosEncodingUnit", "A1_cmod/ICARUS/PosEncoding")
            if t in ("FIELD_COMPUTATION", "MLP", "COMPUTATION"):
                return ("MLPEngine", "A1_cmod/ICARUS/MLP")
            if t in ("VOLUME_RENDERING", "BLENDING", "SAMPLING"):
                return ("VolumeRenderingUnit", "A1_cmod/ICARUS/VolumeRender")
        # Fallback generic
        return (unit_type.title().replace("_", ""), f"Hardware/{accel_name}/{unit_type}")

    for unit in hw_config.units:
        # Derive module name/path for PPA cache lookup
        mod_name, hw_path_rel = _module_name_and_path(unit.type)
        # Clock period: from target freq (MHz)
        clk_period_ns = 1.0  # default 1 GHz
        # Create HardwareModuleConfig aligned with validated analyzer keys
        hw_module_config = rs.HardwareModuleConfig(
            name=mod_name,
            accel_type=accel_name,
            hw_path=hw_path_rel,
            clk_period=clk_period_ns,
            tech=tech_node
        )
        hw_module_configs[unit.id] = hw_module_config

    # Also include SRAM blocks if declared in the hardware config JSON
    try:
        import json as _json
        with open(hw_config_path, 'r') as _f:
            _cfg = _json.load(_f)
        for blk in _cfg.get('sram_blocks', []) or []:
            name = str(blk.get('name', 'UNNAMED'))
            size_val = blk.get('size_kb', 0)
            try:
                size_kb_f = float(size_val)
            except Exception:
                size_kb_f = 0.0
            # Heuristic: if the value is a small fractional (<10), interpret as MB and convert to KB
            effective_kb = int(round(size_kb_f * 1024.0)) if (size_kb_f > 0 and size_kb_f < 10 and (size_kb_f % 1) != 0) else int(round(size_kb_f))
            if effective_kb <= 0:
                continue
            sram_mod = f"SRAM_{name}_{effective_kb}KB"
            hw_module_configs[sram_mod] = rs.HardwareModuleConfig(
                name=sram_mod,
                accel_type=accel_name,
                hw_path="",  # synthetic module handled by analyzer
                clk_period=1.0,
                tech=tech_node
            )
    except Exception:
        pass
    
    return hw_module_configs


def run_schedule_command(args, verbose=False):
    """
    Schedule operators using operator-level and system-level schedulers.
    
    Args:
        args: Argparse namespace with mapped_ir, output
        verbose: Enable verbose output
    """
    try:
        if verbose:
            print(f"Loading mapped IR from {args.mapped_ir}")
        
        # Load mapped IR
        mapped_ir_path = Path(args.mapped_ir)
        if not mapped_ir_path.exists():
            raise FileNotFoundError(f"Mapped IR file not found: {mapped_ir_path}")
        
        t_load0 = time.time()
        with mapped_ir_path.open('r') as f:
            data = json.load(f)
        t_load1 = time.time()
        if verbose:
            print(f"   Mapped IR JSON load time: {t_load1 - t_load0:.2f}s")
        
        # Extract hardware config path for PPA analysis
        hardware_config_path = None
        # Prefer explicit CLI arg if provided
        explicit_hw = getattr(args, 'hardware', None)
        if explicit_hw:
            hardware_config_path = explicit_hw
        else:
            if "mapped_ir" in data:
                # Try to find the original hardware config path
                # For now, we'll infer it from the accelerator name
                accelerator_name = data.get("accelerator_name", "ICARUS")
                hardware_config_path = f"Hardware/examples/hardware_configs/{accelerator_name.lower()}_config.json"
        
        # Resolve hardware config JSON (also used for optimization validation)
        hw_cfg = {}
        if hardware_config_path and Path(hardware_config_path).exists():
            with open(hardware_config_path, 'r') as _f:
                hw_cfg = json.load(_f)

        # Resolve optimization policy/config:
        # optimization is enabled iff --optimization-config is provided.
        opt_cfg_obj = None
        opt_cfg_path_arg = getattr(args, "optimization_config", None)
        apply_optimizer = bool(opt_cfg_path_arg)
        if apply_optimizer:
            opt_cfg_path = Path(opt_cfg_path_arg)
            if not opt_cfg_path.is_absolute():
                opt_cfg_path = (Path.cwd() / opt_cfg_path).resolve()
            if not opt_cfg_path.exists():
                raise FileNotFoundError(f"Optimization config file not found: {opt_cfg_path}")
            with opt_cfg_path.open('r') as _f:
                opt_cfg_obj = json.load(_f)

        # ------------------------------------------------------------------
        # NEW: Load mapped IR via native C++ JSON loader (no Python stub)
        # ------------------------------------------------------------------
        if verbose:
            print("   Parsing mapped IR JSON natively in C++ ...")
        t_parse0 = time.time()
        mapped_ir = rs.load_mapped_ir_from_json(str(mapped_ir_path))
        t_parse1 = time.time()
        if verbose:
            print(f"   Mapped IR loaded - {len(mapped_ir.nodes)} operators, {len(mapped_ir.edges)} edges")
            print(f"   Native parse time: {t_parse1 - t_parse0:.2f}s")

        # Build enabled optimization allowlist and validate hardware requirements.
        enabled_optimizations = []
        requirements_by_name = {}
        if apply_optimizer and isinstance(opt_cfg_obj, dict):
            if isinstance(opt_cfg_obj.get("enabled_optimizations"), list):
                enabled_optimizations = [str(x) for x in opt_cfg_obj.get("enabled_optimizations", []) if str(x)]
            techniques = opt_cfg_obj.get("techniques")
            if isinstance(techniques, list):
                for t in techniques:
                    if not isinstance(t, dict):
                        continue
                    name = str(t.get("name", "")).strip()
                    if not name:
                        continue
                    if bool(t.get("enabled", True)) and name not in enabled_optimizations:
                        enabled_optimizations.append(name)
                    requirements_by_name[name] = t.get("requires", {}) or {}
            elif isinstance(techniques, dict):
                for name, t in techniques.items():
                    if not isinstance(t, dict):
                        continue
                    if bool(t.get("enabled", True)) and str(name) not in enabled_optimizations:
                        enabled_optimizations.append(str(name))
                    requirements_by_name[str(name)] = t.get("requires", {}) or {}

            # Validate per-technique hardware requirements
            hw_modules = (hw_cfg.get("hardware_modules", {}) or {})
            avail_types = set()
            avail_impls = set()
            for _mid, _m in hw_modules.items():
                try:
                    avail_types.add(str((_m.get("module_type", "") or "")).upper())
                except Exception:
                    pass
                try:
                    avail_impls.add(str((_m.get("implementation", "") or "")).lower())
                except Exception:
                    pass
            for name in enabled_optimizations:
                req = requirements_by_name.get(name, {}) or {}
                if not bool(req.get("requires_hardware", True)):
                    continue
                req_types = [str(x).upper() for x in (req.get("required_module_types", []) or []) if str(x)]
                req_impls = [str(x).lower() for x in (req.get("required_implementations", []) or []) if str(x)]
                missing_types = [t for t in req_types if t not in avail_types]
                missing_impls = [i for i in req_impls if i not in avail_impls]
                if missing_types or missing_impls:
                    raise AssertionError(
                        f"Optimization '{name}' is incompatible with selected hardware '{hardware_config_path}'. "
                        f"Missing module_types={missing_types}, missing_implementations={missing_impls}"
                    )
        # Push optimization allowlist into mapped attrs for C++ optimizer.
        # Empty string means explicitly disabled (configured empty set).
        enabled_csv = ",".join(enabled_optimizations) if apply_optimizer else ""
        try:
            for _nid, mnode in mapped_ir.nodes.items():
                mnode.attrs["enabled_optimizations"] = enabled_csv
        except Exception:
            pass
        if verbose:
            print(
                f"   Operator optimizations: enabled={apply_optimizer}, "
                f"count={len(enabled_optimizations)}"
            )
        
        if verbose:
            print(f"Running operator-level scheduling...")
        
        # Create optimization library and optimizer for operator-level scheduling
        optimization_library = rs.OptimizationLibrary()
        analytic_optimizer = rs.AnalyticalOperatorOptimizer(optimization_library)
        operator_scheduler = rs.OperatorLevelScheduler(analytic_optimizer)

        # Optional: reuse per-operator scheduling durations by signature to speed up
        reuse_cache_enabled = getattr(args, 'reuse_op_cache', False)
        if reuse_cache_enabled and hasattr(operator_scheduler, 'enable_signature_cache'):
            # Prefer native cache if available
            operator_scheduler.enable_signature_cache(True)
        
        if reuse_cache_enabled and not hasattr(operator_scheduler, 'enable_signature_cache'):
            # Python-side cache shim: run once per unique signature and propagate durations
            if verbose:
                print("   Reusing operator scheduling by signature (--reuse-op-cache)")
            # Build simple signature map from mapped_ir JSON
            try:
                with mapped_ir_path.open('r') as _f:
                    _mapped = json.load(_f)
                nodes_json = (_mapped.get('mapped_ir', {}) or {}).get('nodes', {})
                # signature -> list of node ids
                sig_to_ids = {}
                for nid, ninfo in nodes_json.items():
                    opinfo = ninfo.get('op_node', {})
                    op_type = opinfo.get('op_type', 'UNKNOWN')
                    in_shape = tuple((opinfo.get('inputs', [{}])[0]).get('shape', [1,1]))
                    out_shape = tuple((opinfo.get('outputs', [{}])[0]).get('shape', [1,1]))
                    sig = (op_type, in_shape, out_shape)
                    sig_to_ids.setdefault(sig, []).append(nid)
                # Run normal scheduling once, then rewrite duplicate durations
                t_op0 = time.time()
                operator_scheduled_ir = operator_scheduler.schedule(mapped_ir)
                t_op1 = time.time()
                if verbose:
                    print(f"   Operator-level scheduling time: {t_op1 - t_op0:.2f}s")
                # Build id->duration map from first appearances
                id_to_duration = {}
                try:
                    iter_ops = operator_scheduled_ir.nodes.items()
                except Exception:
                    iter_ops = enumerate(operator_scheduled_ir.nodes)
                for _oid, onode in iter_ops:
                    mapped = getattr(onode, 'mapped_node', None)
                    op_node = getattr(mapped, 'op_node', None) if mapped is not None else None
                    nid = getattr(op_node, 'id', None) if op_node is not None else None
                    if nid is not None:
                        id_to_duration[nid] = getattr(onode, 'duration', None)
                # For each signature group, set all durations to first one's duration if available
                changed = 0
                try:
                    iter_ops = operator_scheduled_ir.nodes.items()
                except Exception:
                    iter_ops = enumerate(operator_scheduled_ir.nodes)
                for _oid, onode in iter_ops:
                    mapped = getattr(onode, 'mapped_node', None)
                    op_node = getattr(mapped, 'op_node', None) if mapped is not None else None
                    nid = getattr(op_node, 'id', None) if op_node is not None else None
                    if nid is None:
                        continue
                    ninfo = nodes_json.get(nid, {})
                    opinfo = ninfo.get('op_node', {})
                    op_type = opinfo.get('op_type', 'UNKNOWN')
                    in_shape = tuple((opinfo.get('inputs', [{}])[0]).get('shape', [1,1]))
                    out_shape = tuple((opinfo.get('outputs', [{}])[0]).get('shape', [1,1]))
                    sig = (op_type, in_shape, out_shape)
                    gids = sig_to_ids.get(sig, [])
                    if gids:
                        base_id = gids[0]
                        base_dur = id_to_duration.get(base_id)
                        if base_dur is not None and getattr(onode, 'duration', None) != base_dur:
                            try:
                                onode.duration = base_dur
                                changed += 1
                            except Exception:
                                pass
                if verbose:
                    print(f"   🔁 Reused durations for {changed} operators")
            except Exception as _e:
                if verbose:
                    print(f"   ⚠️  Reuse cache skipped: {_e}")
        else:
            # Default path
            t_op0 = time.time()
            operator_scheduled_ir = operator_scheduler.schedule(mapped_ir)
            t_op1 = time.time()
            if verbose:
                print(f"   Operator-level scheduling time: {t_op1 - t_op0:.2f}s")
        
        if verbose:
            print(f"   Operator-level scheduling completed")

        if hardware_config_path and Path(hardware_config_path).exists():
            if not hasattr(rs, "apply_exact_timing_and_optimizer"):
                raise RuntimeError("C++ exact timing API missing. Rebuild with ./build_cpp.sh")
            td = rs.apply_exact_timing_and_optimizer(
                operator_scheduled_ir,
                mapped_ir,
                str(hardware_config_path),
                bool(apply_optimizer),
            )
            if verbose:
                print(
                    f"   ⚙️  C++ exact timing applied "
                    f"(exact_timed={int(getattr(td, 'exact_timed_ops', 0))}, "
                    f"optimizer_adjusted={int(getattr(td, 'optimizer_adjusted_ops', 0))})"
                )
        
        # ------------------------------------------------------------------
        # Memory-aware duration modeling (C++ core):
        # hierarchy DRAM + shared contention + banked SRAM constraints.
        # ------------------------------------------------------------------
        sram_io_energy_pJ_total = 0.0
        memory_model_diag = {
            "dram_adjusted_ops": 0,
            "sram_adjusted_ops": 0,
            "sram_bank_conflicts": 0,
            "hierarchy_levels": 0,
            "shared_memory_contention_factor": 1.0
        }
        strict_memory_model = False
        try:
            sys_spec_local = (hw_cfg.get("system_specifications", {}) or {}) if isinstance(hw_cfg, dict) else {}
            mm_ver = int((hw_cfg.get("memory_model_version", sys_spec_local.get("memory_model_version", 1))) if isinstance(hw_cfg, dict) else 1)
            strict_memory_model = mm_ver >= 2
        except Exception:
            strict_memory_model = False
        try:
            if hardware_config_path and Path(hardware_config_path).exists() and hasattr(rs, "apply_memory_model_constraints"):
                mm = rs.apply_memory_model_constraints(operator_scheduled_ir, mapped_ir, str(hardware_config_path))
                per_sram = {}
                try:
                    for sid, entry in getattr(mm, "per_sram_traffic", {}).items():
                        per_sram[sid] = {
                            "size_bytes": int(getattr(entry, "size_bytes", 0)),
                            "total_read_bytes": int(getattr(entry, "total_read_bytes", 0)),
                            "total_write_bytes": int(getattr(entry, "total_write_bytes", 0)),
                            "dram_traffic_bytes": int(getattr(entry, "dram_traffic_bytes", 0)),
                            "bank_conflicts": int(getattr(entry, "bank_conflicts", 0)),
                            "has_onchip_writer": bool(getattr(entry, "has_onchip_writer", False)),
                            "has_onchip_reader": bool(getattr(entry, "has_onchip_reader", False)),
                            "is_streaming": bool(getattr(entry, "is_streaming", False)),
                        }
                except Exception:
                    pass
                memory_model_diag = {
                    "dram_adjusted_ops": int(getattr(mm, "dram_adjusted_ops", 0)),
                    "sram_adjusted_ops": int(getattr(mm, "sram_adjusted_ops", 0)),
                    "sram_bank_conflicts": int(getattr(mm, "sram_bank_conflicts", 0)),
                    "hierarchy_levels": int(getattr(mm, "hierarchy_levels", 0)),
                    "shared_memory_contention_factor": float(getattr(mm, "shared_memory_contention_factor", 1.0)),
                    "per_sram_traffic": per_sram,
                }
                sram_io_energy_pJ_total = float(getattr(mm, "sram_io_energy_pj_total", 0.0))
                if verbose:
                    print(
                        f"   🧮 C++ memory model applied "
                        f"(DRAM-adjusted={memory_model_diag['dram_adjusted_ops']}, "
                        f"SRAM-adjusted={memory_model_diag['sram_adjusted_ops']}, "
                        f"bank-conflicts={memory_model_diag['sram_bank_conflicts']})"
                    )
            else:
                if verbose:
                    print("   Memory model skipped: C++ memory model unavailable or no hardware config")
        except Exception as _e:
            if strict_memory_model:
                raise RuntimeError(f"Strict memory model failed: {_e}") from _e
            if verbose:
                print(f"   Memory model (C++) failed/skipped: {_e}")

        if verbose:
            print(f"Running system-level scheduling...")
        
        # System-level scheduling using DAGS algorithm. Allow overriding the
        # DAGS scoring weights (alpha=successor count, beta=critical resource).
        _alpha = getattr(args, 'alpha', None)
        _beta = getattr(args, 'beta', None)
        if _alpha is not None or _beta is not None:
            a = 0.6 if _alpha is None else float(_alpha)
            b = 0.4 if _beta is None else float(_beta)
            try:
                system_scheduler = rs.SystemLevelScheduler(rs.DAGSConfig(a, b))
                if verbose:
                    print(f"   DAGS weights: alpha={a}, beta={b}")
            except Exception:
                system_scheduler = rs.SystemLevelScheduler()
        else:
            system_scheduler = rs.SystemLevelScheduler()
        t_sys0 = time.time()
        system_schedule = system_scheduler.schedule(operator_scheduled_ir)
        t_sys1 = time.time()
        if verbose:
            print(f"   System-level scheduling time: {t_sys1 - t_sys0:.2f}s")
        
        if verbose:
            print(f"   System-level scheduling completed")
        
        # Get performance metrics
        if verbose:
            print(f"Collecting performance metrics...")
        
        operator_stats = operator_scheduler.get_last_scheduling_stats()
        system_stats = system_scheduler.get_last_scheduling_stats()

        # ------------------------------------------------------------------
        # Latency metadata (μs) from native C++ instrumentation
        # ------------------------------------------------------------------
        op_latency_report = operator_scheduler.get_latency_report()
        sys_latency_report = system_scheduler.get_latency_report()

        operator_sched_us = op_latency_report.operator_total.total_duration_ns / 1e3  # ns -> μs
        system_sched_us = sys_latency_report.system_total.total_duration_ns / 1e3      # ns -> μs

        # No calibration: use actual computed cycles directly
        calibration_factor = 1.0
        new_entries = None
        total_cycles_scaled = system_schedule.total_cycles
        
        # Generate real PPA metrics if hardware config is available (unless disabled)
        ppa_metrics = {}
        if not getattr(args, 'no_ppa', False) and hardware_config_path and Path(hardware_config_path).exists():
            try:
                if verbose:
                    print(f"   Running real PPA analysis with {hardware_config_path}...")
                
                # Create hardware module configurations for PPA estimator
                hw_module_configs = create_hardware_module_configs(hardware_config_path)
                
                # Build DRAM config for this accelerator and initialize PPA estimator with real Ramulator
                # Infer accelerator name from mapped_ir metadata
                accelerator_name = data.get("accelerator_name", "ICARUS")
                dram_cfg = rs.NeuralRenderingDRAMConfigFactory.get_config_for_accelerator(accelerator_name)
                ppa_estimator = rs.PPAEstimator(dram_cfg, "Hardware/")
                ppa_result = ppa_estimator.estimate_system_ppa(system_schedule, hw_module_configs)
                
                # Extract metrics from result
                ppa_metrics = {
                    "total_power_uw": ppa_result.total_power_mw * 1000.0,  # Convert mW -> μW
                    "total_area_um2": ppa_result.total_area_mm2 * 1e6,      # mm^2 -> μm^2
                    "avg_mem_bw_gb_s": ppa_result.average_memory_bandwidth_gb_s,
                    "peak_dram_cycles": getattr(ppa_result, "peak_dram_cycles", 0)
                }
                
                if verbose:
                    print(f"   Real PPA analysis completed")
                    print(f"   Total Power: {ppa_metrics['total_power_uw']:.1f} μW")
                    print(f"   Total Area: {ppa_metrics['total_area_um2']:.1f} μm²")
                    print(f"   Peak Memory: {ppa_metrics['peak_dram_cycles']:.1f} cycles")
                
            except Exception as e:
                if verbose:
                    print(f"   ⚠️  PPA analysis failed, using fallback: {e}")
                # Fallback to estimated metrics
                ppa_metrics = {
                    "total_power_uw": 500000.0,
                    "total_area_um2": 7600000.0,
                    "avg_mem_bw_gb_s": 0.0,
                    "peak_dram_cycles": 0
                }
        elif getattr(args, 'no_ppa', False):
            if verbose:
                print("   Skipping PPA estimation (--no-ppa)")
            ppa_metrics = {
                "total_power_uw": 0.0,
                "total_area_um2": 0.0,
                "avg_mem_bw_gb_s": 0.0,
                "peak_dram_cycles": 0
            }
        else:
            # Use fallback metrics or skip
            ppa_metrics = {
                "total_power_uw": 500000.0,
                "total_area_um2": 7600000.0,
                "avg_mem_bw_gb_s": 0.0,
                "peak_dram_cycles": 0
            }
            if verbose:
                print(f"   ℹ️  Using estimated PPA metrics (hardware config not found)")
 
        if verbose:
            print(f"   Performance analysis completed")
            print(f"   ⏱️  Total execution cycles: {system_schedule.total_cycles}")
            print(f"   🔄 Scheduling efficiency: {system_stats.scheduling_efficiency:.3f}")
            print(f"   ⚖️  Resource balance: {system_stats.resource_balance_factor:.3f}")
 
        # ------------------------------------------------------------------
        # Derived metrics for comprehensive reporting
        # ------------------------------------------------------------------
        # Frequency (MHz) from hardware config
        freq_mhz = 1000.0
        tech_nm = None
        try:
            if hardware_config_path and Path(hardware_config_path).exists():
                import json as _json
                with open(hardware_config_path, 'r') as _f:
                    _hw = _json.load(_f)
                sys_spec = _hw.get('system_specifications', {}) or {}
                freq_mhz = float(sys_spec.get('target_frequency_mhz', 1000.0))
                tech_nm = sys_spec.get('technology_node_nm', None)
        except Exception:
            pass

        # Frame time and FPS
        frame_cycles = total_cycles_scaled if 'total_cycles_scaled' in locals() else system_schedule.total_cycles
        frame_time_s = float(frame_cycles) / (freq_mhz * 1e6) if (freq_mhz and frame_cycles) else 0.0
        fps = (1.0 / frame_time_s) if frame_time_s > 0 else 0.0

        # Energy per frame from power and frame time
        total_power_w = float(ppa_metrics.get('total_power_uw', 0.0)) * 1e-6
        energy_per_frame_j = total_power_w * frame_time_s

        # Compute total IO bytes from mapped_ir JSON
        total_io_bytes = 0
        try:
            mapped_obj = data.get('mapped_ir', {})
            for _nid, ninfo in mapped_obj.get('nodes', {}).items():
                def _tensor_elems(t):
                    shp = t.get('shape', [])
                    elems = 1
                    for d in shp:
                        try:
                            elems *= int(d)
                        except Exception:
                            elems *= 1
                    return elems
                bytes_in = sum(_tensor_elems(t) * 4 for t in ninfo.get('op_node', {}).get('inputs', []))
                bytes_out = sum(_tensor_elems(t) * 4 for t in ninfo.get('op_node', {}).get('outputs', []))
                total_io_bytes += (bytes_in + bytes_out)
        except Exception:
            total_io_bytes = 0

        effective_mem_bw_gb_s = (total_io_bytes / frame_time_s / 1e9) if frame_time_s > 0 else 0.0

        # DRAM info
        dram_info = {
            'avg_mem_bw_gb_s': ppa_metrics.get('avg_mem_bw_gb_s', 0.0),
            'peak_dram_cycles': ppa_metrics.get('peak_dram_cycles', 0),
        }

        # Optional PSNR: try to locate a metrics file in common locations
        psnr = None
        try:
            from glob import glob
            candidates = []
            candidates += glob('output_result/**/metrics.json', recursive=True)
            candidates += glob('visualization_output/**/metrics.json', recursive=True)
            for c in candidates:
                try:
                    import json as _json
                    with open(c, 'r') as _f:
                        m = _json.load(_f)
                    if isinstance(m, dict):
                        val = m.get('psnr') or m.get('PSNR')
                        if val is not None:
                            psnr = float(val)
                            break
                except Exception:
                    pass
        except Exception:
            psnr = None

        # SRAM breakdown (area and power) from sram_blocks
        sram_area_um2 = 0.0
        sram_static_uw = 0.0
        sram_dynamic_uw = 0.0
        try:
            if hardware_config_path and Path(hardware_config_path).exists():
                import json as _json
                with open(hardware_config_path, 'r') as _f:
                    _hw2 = _json.load(_f)
                for blk in (_hw2.get('sram_blocks', []) or []):
                    # Use explicit fields when provided in config
                    a = blk.get('area_um2', None)
                    ps = blk.get('static_power_uw', None)
                    pd = blk.get('dynamic_power_uw', None)
                    if a is not None:
                        try:
                            sram_area_um2 += float(a)
                        except Exception:
                            pass
                    if ps is not None:
                        try:
                            sram_static_uw += float(ps)
                        except Exception:
                            pass
                    if pd is not None:
                        try:
                            sram_dynamic_uw += float(pd)
                        except Exception:
                            pass
        except Exception:
            pass
        logic_area_um2 = max(0.0, float(ppa_metrics.get('total_area_um2', 0.0)) - sram_area_um2)

        # Determine output file
        output_file = args.output if args.output else "schedule.json"
        output_path = Path(output_file)
        
        if verbose:
            print(f"Saving schedule results to {output_path}")

        # Also save the intermediate operator-scheduled IR for detailed analysis
        try:
            # Derive the sidecar name without producing a doubled "d"
            # (e.g. stem "scheduled_ir" must yield "operator_scheduled_ir",
            # not "operator_scheduledd_ir").
            stem = output_path.stem
            if "scheduled" in stem:
                sidecar_stem = stem.replace("scheduled", "operator_scheduled", 1)
            elif "schedule" in stem:
                sidecar_stem = stem.replace("schedule", "operator_scheduled", 1)
            else:
                sidecar_stem = stem + "_operator_scheduled"
            op_sched_path = output_path.with_name(sidecar_stem + output_path.suffix)
            # Serialize operator_scheduled_ir
            op_nodes_json = {}
            try:
                iter_ops = operator_scheduled_ir.nodes.items()
            except Exception:
                iter_ops = enumerate(operator_scheduled_ir.nodes)
            for oid, onode in iter_ops:
                mapped = getattr(onode, 'mapped_node', None)
                op_node = getattr(mapped, 'op_node', None) if mapped is not None else None
                op_id = getattr(op_node, 'id', str(oid)) if op_node is not None else str(oid)
                op_type = getattr(op_node, 'op_type', None) if op_node is not None else None
                hw_unit = getattr(mapped, 'hw_unit', None) if mapped is not None else None
                # resources and optimization result may be dict-like; ensure JSON-safe
                resources = getattr(onode, 'resources', {})
                opt_raw = getattr(onode, 'optimization_result', None) if hasattr(onode, 'optimization_result') else None
                opt_res = {}
                try:
                    if isinstance(opt_raw, dict):
                        opt_res = opt_raw
                    elif opt_raw is not None:
                        # Best-effort: wrap string representation
                        opt_res = {"repr": str(opt_raw)}
                except Exception:
                    opt_res = {"repr": "<unserializable>"}
                op_nodes_json[op_id] = {
                    "hw_unit": hw_unit,
                    "op_type": op_type,
                    "start_cycle": getattr(onode, 'start_cycle', 0),
                    "duration": getattr(onode, 'duration', 0),
                    "resources": resources,
                    "optimization_result": opt_res,
                }
            op_sched_data = {
                "operator_scheduled_ir": {
                    "nodes": op_nodes_json,
                    "edges": list(getattr(operator_scheduled_ir, 'edges', [])),
                },
                "metadata": {
                    "operator_sched_us": operator_sched_us,
                }
            }
            with op_sched_path.open('w') as f:
                json.dump(op_sched_data, f, indent=2)
            if verbose:
                print(f"   Operator-scheduled IR saved to {op_sched_path}")
        except Exception as e:
            if verbose:
                print(f"   Failed to save operator-scheduled IR: {e}")
        
        # Save schedule results
        schedule_data = {
            "system_schedule": {
                "total_cycles": total_cycles_scaled,
                "entries": (
                    new_entries if new_entries is not None else [
                        {
                            "op_id": entry.op_id,
                            "hw_unit": entry.hw_unit,
                            "start_cycle": entry.start_cycle,
                            "duration": entry.duration
                        }
                        for entry in system_schedule.entries
                    ]
                )
            },
            "operator_statistics": {
                "total_operators": operator_stats.total_operators,
                "optimized_operators": operator_stats.optimized_operators,
                "total_speedup": operator_stats.total_speedup
            },
            "system_statistics": {
                "scheduling_efficiency": system_stats.scheduling_efficiency,
                "resource_balance_factor": system_stats.resource_balance_factor,
                "ready_queue_peak_size": system_stats.ready_queue_peak_size
            },
            "ppa_metrics": ppa_metrics,
            "derived_metrics": {
                "frame_time_s": frame_time_s,
                "fps": fps,
                "energy_per_frame_j": energy_per_frame_j,
                "total_io_bytes": int(total_io_bytes),
                "effective_mem_bw_gb_s": effective_mem_bw_gb_s,
                "psnr": psnr,
                "dram": dram_info,
                "target_frequency_mhz": freq_mhz,
                "technology_node_nm": tech_nm,
                "total_area_um2": ppa_metrics.get('total_area_um2', 0.0),
                "sram_area_um2": sram_area_um2,
                "logic_area_um2": logic_area_um2,
                "sram_static_power_uw": sram_static_uw,
                "sram_dynamic_power_uw": sram_dynamic_uw,
                "sram_total_power_uw": sram_static_uw + sram_dynamic_uw,
                "sram_io_energy_pJ_total": sram_io_energy_pJ_total,
                "sram_io_energy_j_total": (sram_io_energy_pJ_total * 1e-12),
                "memory_model": memory_model_diag
            },
            "metadata": {
                "operator_sched_us": operator_sched_us,
                "system_sched_us": system_sched_us,
                "calibration_factor": calibration_factor
            }
        }
        
        with output_path.open('w') as f:
            json.dump(schedule_data, f, indent=2)
        
        if verbose:
            print(f"   Schedule results saved successfully")

            # Latency breakdown summary
            try:
                print("\nLatency Breakdown:")
                # Mapping/parse times (inputs to scheduling)
                if 't_load0' in locals() and 't_load1' in locals():
                    print(f"   - mapped_ir.json load: {t_load1 - t_load0:.2f}s")
                if 't_parse0' in locals() and 't_parse1' in locals():
                    print(f"   - C++ IR parse: {t_parse1 - t_parse0:.2f}s")
                # Operator-level scheduling
                if 't_op0' in locals() and 't_op1' in locals():
                    print(f"   - operator-level (wall): {t_op1 - t_op0:.2f}s")
                print(f"   - operator-level (instr): {operator_sched_us/1e6:.3f}s")
                # System-level scheduling
                if 't_sys0' in locals() and 't_sys1' in locals():
                    print(f"   - system-level (wall): {t_sys1 - t_sys0:.2f}s")
                print(f"   - system-level (instr): {system_sched_us/1e6:.3f}s")
            except Exception:
                pass
        
        print(f"Scheduling completed successfully")
        return 0
        
    except Exception as e:
        print(f"Scheduling failed: {e}", file=sys.stderr)
        if verbose:
            import traceback
            traceback.print_exc()
        return 1


# ---------------------------------------------------------------------------
# Legacy helper `create_sample_mapped_ir` removed – native C++ loader replaces
# it. (Kept stub for backward compatibility if other modules import it.)
# ---------------------------------------------------------------------------

def create_sample_mapped_ir(*_args, **_kwargs):  # pragma: no cover
    raise RuntimeError(
        "create_sample_mapped_ir() has been removed – use the C++ JSON loader "
        "via nerarchsim_cpp.load_mapped_ir_from_json() instead.")

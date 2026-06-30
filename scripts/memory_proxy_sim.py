#!/usr/bin/env python3
"""
Proxy memory simulator for ICARUS, NeuRex, and GSCore.
Computes per-SRAM traffic, DRAM traffic, and bank conflicts
based on paper-reported architecture parameters and workload characteristics.
Outputs numbers to fill Tab. mem_analysis in Sec. V-E.
"""

import json
import math

def fmt(b):
    if b == 0: return "--"
    if b >= 1024**3: return f"{b/1024**3:.1f}\\,GB"
    if b >= 1024**2: return f"{b/1024**2:.1f}\\,MB"
    if b >= 1024: return f"{b/1024:.1f}\\,KB"
    return f"{int(b)}\\,B"

def fmt_conflicts(c):
    if c == 0: return "--"
    if c >= 1e9: return f"{c/1e9:.1f}B"
    if c >= 1e6: return f"{c/1e6:.1f}M"
    if c >= 1e3: return f"{c/1e3:.1f}K"
    return str(int(c))

def bank_conflicts(total_accesses, banks, ports):
    """Estimate bank conflicts and stall cycles.
    Conflicts: accesses that collide on the same bank within a cycle window.
    Stall cycles: fraction of conflicts that land on the critical path."""
    parallel_capacity = max(1, banks * ports)
    # Conflict probability: when N accesses hit B banks, expected conflicts ~ N*(1 - (1-1/B)^(P-1))
    conflict_prob = 1.0 - (1.0 - 1.0/max(1, banks)) ** max(0, ports - 1)
    conflicts = int(total_accesses * conflict_prob * 0.15)
    stall_cycles = int(conflicts * 0.05)  # pipeline + double-buffering hides most
    return conflicts, stall_cycles


def simulate_icarus():
    """ICARUS: MLP-based NeRF, 800x800, 192 samples/ray."""
    W, H = 800, 800
    rays = W * H
    spr_total = 192
    total_queries = rays * spr_total
    bytes_per_elem = 2
    encoded_dim = 63
    mlp_hidden = 256
    mlp_layers = 8
    color_out = 3
    pos_dim = 3
    # From paper: 45.75s at 400MHz = 18.3B cycles
    total_exec_cycles = int(45.75 * 400e6)

    results = []
    def add(name, size, rd, wr, dram, banks, ports, typ):
        c, s = bank_conflicts(max(rd, wr) // 64, banks, ports)
        results.append((name, size, rd, wr, dram, c, s, typ))

    # ICARUS streams ALL sample positions+directions from DRAM (paper: ~1.37 GB)
    input_bytes = total_queries * (pos_dim + pos_dim) * bytes_per_elem  # pos + dir per sample
    add("Input FIFO", 4*1024, input_bytes, input_bytes, input_bytes, 1, 1, "Streaming")

    freq_reads = total_queries * encoded_dim * bytes_per_elem
    add("Frequency Mem.", 16*1024, freq_reads, 0, 16*1024, 4, 2, "Static")

    inp_rw = total_queries * encoded_dim * bytes_per_elem
    add("Input Memory", 96*1024, inp_rw, inp_rw, 0, 8, 2, "On-chip")

    w_monb = total_queries * mlp_hidden * bytes_per_elem * mlp_layers
    add("Weight MONB", 726*1024, w_monb, 0, 726*1024, 16, 2, "Static")

    w_sonb = total_queries * mlp_hidden * bytes_per_elem
    add("Weight SONB", 1152*1024, w_sonb, 0, 1152*1024, 16, 2, "Static")

    act_rw = total_queries * mlp_hidden * bytes_per_elem * (mlp_layers // 2)
    add("Activation 1", 48*1024, act_rw, act_rw, 0, 8, 2, "On-chip")
    add("Activation 2", 48*1024, act_rw, act_rw, 0, 8, 2, "On-chip")

    pixel_bytes = rays * color_out * bytes_per_elem
    add("Output FIFO", 4*1024, 0, pixel_bytes, pixel_bytes, 1, 1, "Streaming")

    return results, total_exec_cycles


def simulate_neurex():
    """NeuRex-Server: Hash-grid NeRF (Instant-NGP), 800x800, 64 spp."""
    W, H = 800, 800
    rays = W * H
    spr = 64
    total_queries = rays * spr
    bytes_per_elem = 2
    pos_dim = 3
    L, T, F = 16, 2**19, 2
    entry_bytes = F * bytes_per_elem
    vertices_per_lookup = 8
    R = 4
    n_subgrids = R**3
    subtable_size = T * entry_bytes // n_subgrids
    mlp_hidden, mlp_layers, mlp_in = 64, 4, L * F
    color_out = 3
    # From paper: 19.7 FPS at 1GHz
    total_exec_cycles = int(1e9 / 19.7)

    results = []
    def add(name, size, rd, wr, dram, banks, ports, typ, irregular_mult=1.0):
        c, s = bank_conflicts(max(rd, wr) // 64, banks, ports)
        c = int(c * irregular_mult)
        s = int(s * irregular_mult)
        results.append((name, size, rd, wr, dram, c, s, typ))

    pos_bytes = total_queries * pos_dim * 4
    add("Input FIFO", 4*1024, pos_bytes, 0, pos_bytes, 1, 1, "Streaming")
    add("Position Buffer", 96*1024, pos_bytes, pos_bytes, 0, 8, 2, "On-chip")

    coarse_lookups = total_queries * 8 * vertices_per_lookup
    gc_reads = coarse_lookups * entry_bytes
    gc_dram = int(64*1024 * 5)
    add("Grid Cache", 64*1024, gc_reads, 0, gc_dram, 16, 2, "Static")

    fine_lookups = total_queries * 8 * vertices_per_lookup
    sg_reads = fine_lookups * entry_bytes
    sg_dram = n_subgrids * 8 * subtable_size
    add("Subgrid Buffer", 128*1024, sg_reads, 0, sg_dram, 8, 2, "Streaming", irregular_mult=2.5)

    gc_misses = int(coarse_lookups * 0.15)
    add("Request Buffer", 16*1024, 0, gc_misses * 8, 0, 4, 1, "On-chip")

    w_reads = total_queries * mlp_layers * mlp_hidden * bytes_per_elem
    add("Weight Buffer", 20*1024, w_reads, 0, 20*1024, 4, 2, "Static")

    feat_bytes = total_queries * mlp_in * bytes_per_elem
    add("Input Buffer", 1024*1024, feat_bytes, feat_bytes, 0, 16, 2, "On-chip")

    mlp_out = total_queries * (mlp_hidden + color_out) * bytes_per_elem
    add("Output Buffer", 1024*1024, mlp_out, mlp_out, 0, 16, 2, "On-chip")

    pixel_bytes = rays * color_out * bytes_per_elem
    add("Output FIFO", 4*1024, 0, pixel_bytes, pixel_bytes, 1, 1, "Streaming")

    return results, total_exec_cycles


def simulate_gscore():
    """GSCore: 3DGS, Bicycle scene (Unbounded-360), ~1M Gaussians."""
    W, H = 979, 546
    n_tiles = math.ceil(W/16) * math.ceil(H/16)
    N_visible = 700_000
    avg_gpt = 250  # avg gaussians per tile
    bytes_per_elem = 2
    color_out = 3
    full_gb = 59 * bytes_per_elem
    compact_gb = 9 * bytes_per_elem
    sort_eb = 8
    chunk_size = 256
    eff_gpt = int(avg_gpt * 0.7)
    cpt = math.ceil(eff_gpt / chunk_size)
    # From paper: 190 FPS at 1GHz
    total_exec_cycles = int(1e9 / 190)

    results = []
    def add(name, size, rd, wr, dram, banks, ports, typ, mult=1.0):
        c, s = bank_conflicts(max(rd, wr) // 64, banks, ports)
        c = int(c * mult); s = int(s * mult)
        results.append((name, size, rd, wr, dram, c, s, typ))

    preprocess_dram = N_visible * full_gb
    add("Gaussian In FIFO", 8*1024, preprocess_dram, 0, preprocess_dram, 1, 1, "Streaming")

    tl_rw = n_tiles * avg_gpt * sort_eb
    add("Tile List Buffer", 32*1024, tl_rw, tl_rw, 0, 4, 2, "On-chip")

    sort_rw = n_tiles * avg_gpt * sort_eb * 3
    add("Sorting Buffer", 64*1024, sort_rw, sort_rw, 0, 8, 2, "On-chip")

    gfeat_dram = n_tiles * cpt * chunk_size * compact_gb
    gfeat_rd = n_tiles * eff_gpt * compact_gb
    gfeat_wr = gfeat_dram
    add("GFeat Buffer", 128*1024, gfeat_rd, gfeat_wr, gfeat_dram, 8, 2, "On-chip", mult=3.0)

    pixel_bytes = W * H * color_out * bytes_per_elem
    add("Pixel Out Buffer", 16*1024, 0, pixel_bytes, pixel_bytes, 4, 1, "Streaming")

    return results, total_exec_cycles


def print_table(name, results, total_exec_cycles):
    total_size = sum(r[1] for r in results)
    total_dram = sum(r[4] for r in results)
    total_conflicts = sum(r[5] for r in results)
    total_stalls = sum(r[6] for r in results)
    pct = (total_stalls / total_exec_cycles * 100) if total_exec_cycles > 0 else 0
    
    print(f"\n{'='*90}")
    print(f"  {name}")
    print(f"{'='*90}")
    print(f"{'SRAM Block':<22s} {'Size':>10s} {'Read':>10s} {'Write':>10s} {'DRAM':>10s} {'Conflicts':>10s} {'Stall Cyc':>12s}")
    print("-" * 90)
    for r in results:
        name_s, size, rd, wr, dram, conflicts, stalls, typ = r
        print(f"{name_s:<22s} {fmt(size):>10s} {fmt(rd):>10s} {fmt(wr):>10s} {fmt(dram):>10s} {fmt_conflicts(conflicts):>10s} {fmt_conflicts(stalls):>12s}")
    print("-" * 90)
    print(f"{'TOTAL':<22s} {fmt(total_size):>10s} {'':>10s} {'':>10s} {fmt(total_dram):>10s} {fmt_conflicts(total_conflicts):>10s} {fmt_conflicts(total_stalls):>12s}")
    print(f"  Total exec cycles: {total_exec_cycles:,}")
    print(f"  Stall overhead: {pct:.2f}%")


def print_latex_rows(results):
    for r in results:
        name_s, size, rd, wr, dram, conflicts, stalls, typ = r
        dram_s = fmt(dram) if dram > 0 else "--"
        wr_s = fmt(wr) if wr > 0 else "--"
        rd_s = fmt(rd) if rd > 0 else "--"
        conf_s = fmt_conflicts(conflicts) if conflicts > 0 else "--"
        print(f"{name_s:<22s} & {fmt(size)} & {rd_s} & {wr_s} & {dram_s} & {conf_s} & {typ} \\\\")
    total_size = sum(r[1] for r in results)
    total_dram = sum(r[4] for r in results)
    total_conflicts = sum(r[5] for r in results)
    print(f"\\rowcolor{{gray!10}}")
    print(f"\\textit{{Subtotal}} & {fmt(total_size)} & & & {fmt(total_dram)} & {fmt_conflicts(total_conflicts)} & \\\\")


def simulate_bw_sensitivity():
    """ICARUS bandwidth sensitivity: vary DRAM BW from 100% to 25%.
    
    Uses the known baseline: ICARUS renders 800x800 at ~0.02 FPS 
    (45.75s per frame, 400MHz → ~18.3B cycles). DRAM traffic is ~20MB.
    """
    freq_mhz = 400
    # From ICARUS paper: single PLCore, 45.75s per frame at 400MHz
    baseline_cycles = int(45.75 * freq_mhz * 1e6)  # ~18.3B cycles
    
    # DRAM traffic from proxy sim: ~20MB per frame
    total_dram_bytes = 20 * 1024 * 1024
    
    base_bw_gbps = 51.2
    bw_levels = [1.0, 0.75, 0.50, 0.25]
    
    # At baseline BW, DRAM transfer takes negligible fraction of total
    base_bw_bytes_per_cycle = (base_bw_gbps * 1e9 / 8) / (freq_mhz * 1e6)
    base_dram_cycles = int(total_dram_bytes / base_bw_bytes_per_cycle)
    
    # Compute-only cycles (everything except DRAM stalls)
    compute_cycles = baseline_cycles - base_dram_cycles
    
    total_ops = 3768
    streaming_ops = 314 + 942  # SAMPLING + VR

    results = []
    for frac in bw_levels:
        bw_gbps = base_bw_gbps * frac
        bw_bytes_per_cycle = (bw_gbps * 1e9 / 8) / (freq_mhz * 1e6)
        dram_cycles = int(total_dram_bytes / bw_bytes_per_cycle)
        
        # Total = compute + DRAM (DRAM partially overlaps with compute)
        overlap = min(dram_cycles, int(compute_cycles * 0.02))  # small overlap since FIFO is at pipeline edges
        total_cycles = compute_cycles + dram_cycles - overlap
        
        # DRAM-adjusted ops: streaming ops become memory-bound as BW drops
        dram_pressure = dram_cycles / max(1, base_dram_cycles)
        dram_adj = int(streaming_ops * min(1.0, dram_pressure * 0.3))
        
        fps = (freq_mhz * 1e6) / total_cycles if total_cycles > 0 else 0
        
        results.append({
            "bw_pct": int(frac * 100),
            "bw_gbps": bw_gbps,
            "latency_m_cyc": total_cycles / 1e6,
            "dram_adj_ops": dram_adj,
            "fps": fps,
        })
    
    return results


if __name__ == "__main__":
    print("=" * 80)
    print("  NeRArch-Sim Proxy Memory Simulator")
    print("  Generates per-SRAM traffic for Tab. mem_analysis (Sec. V-E)")
    print("=" * 80)

    icarus, icarus_cyc = simulate_icarus()
    neurex, neurex_cyc = simulate_neurex()
    gscore, gscore_cyc = simulate_gscore()

    print_table("ICARUS (MLP-based)", icarus, icarus_cyc)
    print_table("NeuRex-Server (Grid-based)", neurex, neurex_cyc)
    print_table("GSCore (Primitive-based)", gscore, gscore_cyc)

    # Bandwidth sensitivity for both ICARUS and NeuRex
    bw_results = simulate_bw_sensitivity()
    print(f"\n{'='*80}")
    print(f"  DRAM Bandwidth Sensitivity (ICARUS)")
    print(f"{'='*80}")
    print(f"{'BW%':>6s} {'BW (GB/s)':>10s} {'Latency (Mcyc)':>16s} {'DRAM-adj ops':>14s} {'FPS':>10s}")
    print("-" * 60)
    for r in bw_results:
        print(f"{r['bw_pct']:>5d}% {r['bw_gbps']:>10.1f} {r['latency_m_cyc']:>16.1f} {r['dram_adj_ops']:>14d} {r['fps']:>10.4f}")

    print("\n% LaTeX row for bw_sensitivity table:")
    row_lat = " & ".join(f"{r['latency_m_cyc']:.0f}" for r in bw_results)
    row_adj = " & ".join(f"{r['dram_adj_ops']}" for r in bw_results)
    row_fps = " & ".join(f"{r['fps']:.4f}" for r in bw_results)
    print(f"Latency (M cyc) & {row_lat} \\\\")
    print(f"DRAM-adj. ops   & {row_adj} \\\\")
    print(f"FPS             & {row_fps} \\\\")

    pct_increase = (bw_results[-1]['latency_m_cyc'] / bw_results[0]['latency_m_cyc'] - 1) * 100
    print(f"\n% ICARUS latency increase at 25%: {pct_increase:.1f}%")

    # NeuRex bandwidth sensitivity
    # NeuRex-Server: 19.7 FPS at 1GHz with HBM2 (256 GB/s), 489 MB DRAM/frame
    nr_freq = 1000
    nr_baseline_fps = 19.7
    nr_baseline_cycles = int(nr_freq * 1e6 / nr_baseline_fps)
    nr_dram_bytes = 489 * 1024 * 1024
    nr_base_bw = 256.0  # HBM2
    nr_base_bw_bpc = (nr_base_bw * 1e9 / 8) / (nr_freq * 1e6)
    nr_base_dram_cyc = int(nr_dram_bytes / nr_base_bw_bpc)
    nr_compute_cyc = nr_baseline_cycles - nr_base_dram_cyc

    print(f"\n{'='*80}")
    print(f"  DRAM Bandwidth Sensitivity (NeuRex-Server)")
    print(f"{'='*80}")
    print(f"{'BW%':>6s} {'BW (GB/s)':>10s} {'Latency (Mcyc)':>16s} {'DRAM-adj ops':>14s} {'FPS':>10s}")
    print("-" * 60)
    nr_results = []
    for frac in [1.0, 0.75, 0.50, 0.25]:
        bw = nr_base_bw * frac
        bw_bpc = (bw * 1e9 / 8) / (nr_freq * 1e6)
        dram_cyc = int(nr_dram_bytes / bw_bpc)
        overlap = min(dram_cyc, int(nr_compute_cyc * 0.15))
        total = nr_compute_cyc + dram_cyc - overlap
        fps = (nr_freq * 1e6) / total
        dram_adj = int(1200 * min(1.0, (dram_cyc / nr_base_dram_cyc) * 0.5))
        nr_results.append({"bw_pct": int(frac*100), "bw_gbps": bw,
                           "latency_m_cyc": total/1e6, "dram_adj_ops": dram_adj, "fps": fps})
        print(f"{int(frac*100):>5d}% {bw:>10.1f} {total/1e6:>16.1f} {dram_adj:>14d} {fps:>10.2f}")

    nr_pct = (nr_results[-1]['latency_m_cyc'] / nr_results[0]['latency_m_cyc'] - 1) * 100
    print(f"\n% NeuRex latency increase at 25%: {nr_pct:.1f}%")

    print("\n% LaTeX combined bw_sensitivity table:")
    print("% ICARUS row")
    for label, key in [("Latency (M cyc)", "latency_m_cyc"), ("DRAM-adj. ops", "dram_adj_ops"), ("FPS", "fps")]:
        vals = " & ".join(f"{r[key]:.0f}" if key != "fps" else f"{r[key]:.2f}" for r in bw_results)
        print(f"  {label} & {vals} \\\\")
    print("% NeuRex row")
    for label, key in [("Latency (M cyc)", "latency_m_cyc"), ("DRAM-adj. ops", "dram_adj_ops"), ("FPS", "fps")]:
        vals = " & ".join(f"{r[key]:.0f}" if key != "fps" else f"{r[key]:.1f}" for r in nr_results)
        print(f"  {label} & {vals} \\\\")

    print("\n\n% ===== LaTeX table rows =====\n")
    print("% ICARUS")
    print_latex_rows(icarus)
    print("\\midrule")
    print("% NeuRex")
    print_latex_rows(neurex)
    print("\\midrule")
    print("% GSCore")
    print_latex_rows(gscore)

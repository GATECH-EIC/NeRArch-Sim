#include "NerArchSim/memory_model.hpp"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace rendersim {

using json = nlohmann::json;

static int64_t tensor_elems(const TensorDesc& t) {
    int64_t elems = 1;
    for (int32_t d : t.shape) elems *= std::max<int32_t>(1, d);
    return std::max<int64_t>(1, elems);
}

struct LevelCfg {
    std::string name;
    double latency_cycles = 0.0;
    double bandwidth_gbps = 0.0;
    double hit_rate = 0.0;
    bool is_dram = false;
};

struct SramInstCfg {
    std::string id;
    std::string unit;
    int banks = 1;
    int read_ports = 1;
    int write_ports = 1;
    double read_bw_gbps = 0.0;
    double write_bw_gbps = 0.0;
    int read_latency_cycles = 0;
    int write_latency_cycles = 0;
    double read_pj = 0.0;
    double write_pj = 0.0;
    bool has_read_pj = false;
    bool has_write_pj = false;
};

static std::string to_upper(std::string s) {
    std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c){ return std::toupper(c); });
    return s;
}

MemoryModelDiagnostics apply_memory_model_constraints(
    OperatorScheduledIR& op_scheduled_ir,
    const MappedIR& mapped_ir,
    const std::string& hardware_config_path
) {
    MemoryModelDiagnostics diag;

    if (hardware_config_path.empty()) return diag;

    json hw;
    {
        std::ifstream ifs(hardware_config_path);
        if (!ifs.is_open()) return diag;
        try { ifs >> hw; } catch (...) { return diag; }
    }

    const auto& sys_spec = hw.contains("system_specifications") ? hw["system_specifications"] : json::object();
    const int memory_model_version = hw.value("memory_model_version", sys_spec.value("memory_model_version", 1));
    const bool strict_sram_mode = (memory_model_version >= 2);
    const double freq_mhz = sys_spec.value("target_frequency_mhz", 1000.0);
    const double cycles_per_sec = std::max(1.0, freq_mhz * 1e6);

    // Build per-op bytes map from mapped IR
    std::unordered_map<std::string, int64_t> read_bytes;
    std::unordered_map<std::string, int64_t> write_bytes;
    std::unordered_map<std::string, std::string> op_type_by_id;
    for (const auto& p : mapped_ir.nodes) {
        const std::string& op_id = p.first;
        const auto& op = p.second.op_node;
        int64_t rb = 0, wb = 0;
        for (const auto& t : op.inputs) rb += tensor_elems(t) * 4;   // fp32 baseline
        for (const auto& t : op.outputs) wb += tensor_elems(t) * 4;
        read_bytes[op_id] = std::max<int64_t>(0, rb);
        write_bytes[op_id] = std::max<int64_t>(0, wb);
        op_type_by_id[op_id] = op.op_type;
    }

    // ---------------- Hierarchy model ----------------
    std::vector<LevelCfg> levels;
    const auto& mh = hw.contains("memory_hierarchy") ? hw["memory_hierarchy"] : json::object();
    if (mh.contains("levels") && mh["levels"].is_array()) {
        for (const auto& lv : mh["levels"]) {
            LevelCfg c;
            c.name = lv.value("name", "L?");
            c.latency_cycles = lv.value("latency_cycles", 0.0);
            c.bandwidth_gbps = lv.value("bandwidth_gbps", 0.0);
            c.hit_rate = lv.value("hit_rate", 0.0);
            c.is_dram = lv.value("is_dram", false);
            levels.push_back(c);
        }
    } else {
        if (mh.contains("l1_cache") && mh["l1_cache"].is_object()) {
            const auto& l1 = mh["l1_cache"];
            LevelCfg c;
            c.name = "L1";
            c.latency_cycles = l1.value("latency_cycles", 1.0);
            c.bandwidth_gbps = l1.value("bandwidth_gbps", mh.value("bandwidth_gbps", 0.0));
            c.hit_rate = l1.value("hit_rate", l1.value("hit_probability", 0.0));
            c.is_dram = false;
            levels.push_back(c);
        }
        if (mh.contains("l2_cache") && mh["l2_cache"].is_object()) {
            const auto& l2 = mh["l2_cache"];
            LevelCfg c;
            c.name = "L2";
            c.latency_cycles = l2.value("latency_cycles", 10.0);
            c.bandwidth_gbps = l2.value("bandwidth_gbps", mh.value("bandwidth_gbps", 0.0));
            c.hit_rate = l2.value("hit_rate", l2.value("hit_probability", 0.0));
            c.is_dram = false;
            levels.push_back(c);
        }
        if (mh.contains("main_memory") && mh["main_memory"].is_object()) {
            const auto& mm = mh["main_memory"];
            LevelCfg c;
            c.name = "DRAM";
            c.latency_cycles = mm.value("latency_cycles", 200.0);
            c.bandwidth_gbps = mm.value("bandwidth_gbps", 0.0);
            c.hit_rate = 0.0;
            c.is_dram = true;
            levels.push_back(c);
        }
    }
    diag.hierarchy_levels = static_cast<int32_t>(levels.size());
    const double shared_factor = std::max(1.0, sys_spec.value("shared_memory_contention_factor", 1.0));
    const double bg_dram_gbps = std::max(0.0, sys_spec.value("shared_dram_background_gbps", 0.0));
    diag.shared_memory_contention_factor = shared_factor;

    auto expected_mem_cycles = [&](int64_t bytes) -> int64_t {
        if (bytes <= 0 || levels.empty()) return 0;
        double p_reach = 1.0;
        double total_s = 0.0;
        for (size_t i = 0; i < levels.size(); ++i) {
            const auto& lv = levels[i];
            double bw_gbps = std::max(0.0, lv.bandwidth_gbps);
            if (lv.is_dram) bw_gbps = std::max(0.0, bw_gbps - bg_dram_gbps);
            const double bw_Bps = std::max(1.0, bw_gbps * 1e9 / 8.0);
            const double access_s = (lv.latency_cycles / cycles_per_sec) + (static_cast<double>(bytes) / bw_Bps);
            const bool is_last = (i + 1 == levels.size());
            if (is_last || lv.is_dram) {
                total_s += p_reach * access_s;
                p_reach = 0.0;
                break;
            }
            const double hit = std::clamp(lv.hit_rate, 0.0, 1.0);
            total_s += p_reach * hit * access_s;
            p_reach *= (1.0 - hit);
        }
        total_s *= shared_factor;
        return std::max<int64_t>(1, static_cast<int64_t>(std::llround(total_s * cycles_per_sec)));
    };

    for (auto& p : op_scheduled_ir.nodes) {
        const std::string& op_id = p.first;
        auto& n = p.second;
        const int64_t bytes = read_bytes[op_id] + write_bytes[op_id];
        const int64_t mem_c = expected_mem_cycles(bytes);
        if (mem_c > n.duration) {
            n.duration = mem_c;
            diag.dram_adjusted_ops++;
        }
    }

    // ---------------- Banked SRAM model ----------------
    const auto& sram_io = sys_spec.contains("sram_io") ? sys_spec["sram_io"] : json::object();
    const int granule = std::max(1, sram_io.value("granule_bytes", 64));
    const double def_r_bw = sram_io.value("read_bw_gbps", 0.0);
    const double def_w_bw = sram_io.value("write_bw_gbps", 0.0);
    const int def_r_lat = sram_io.value("read_latency_cycles", 0);
    const int def_w_lat = sram_io.value("write_latency_cycles", 0);
    const auto& sram_energy = sram_io.contains("energy") ? sram_io["energy"] : json::object();
    const bool def_has_r_pj = sram_energy.contains("read_pJ");
    const bool def_has_w_pj = sram_energy.contains("write_pJ");
    const double def_r_pj = sram_energy.value("read_pJ", 0.0);
    const double def_w_pj = sram_energy.value("write_pJ", 0.0);

    std::unordered_map<std::string, SramInstCfg> sram_instances;
    if (hw.contains("sram_blocks") && hw["sram_blocks"].is_array()) {
        int idx = 0;
        for (const auto& blk : hw["sram_blocks"]) {
            if (!blk.is_object()) continue;
            SramInstCfg c;
            c.id = blk.value("id", blk.value("name", std::string("sram_") + std::to_string(idx++)));
            c.unit = blk.value("unit", "");
            c.banks = std::max(1, blk.value("banks", 1));
            c.read_ports = std::max(1, blk.value("read_ports", 1));
            c.write_ports = std::max(1, blk.value("write_ports", 1));
            c.read_bw_gbps = blk.value("read_bw_gbps", blk.value("bank_bw_gbps", def_r_bw));
            c.write_bw_gbps = blk.value("write_bw_gbps", blk.value("bank_bw_gbps", def_w_bw));
            c.read_latency_cycles = blk.value("read_latency_cycles", blk.value("bank_latency_cycles", def_r_lat));
            c.write_latency_cycles = blk.value("write_latency_cycles", blk.value("bank_latency_cycles", def_w_lat));
            c.has_read_pj = blk.contains("read_energy_pJ") || def_has_r_pj;
            c.has_write_pj = blk.contains("write_energy_pJ") || def_has_w_pj;
            c.read_pj = blk.value("read_energy_pJ", def_r_pj);
            c.write_pj = blk.value("write_energy_pJ", def_w_pj);
            sram_instances[c.id] = c;
        }
    }

    std::unordered_map<std::string, json> mem_bindings;
    if (hw.contains("memory_bindings") && hw["memory_bindings"].is_object()) {
        for (auto it = hw["memory_bindings"].begin(); it != hw["memory_bindings"].end(); ++it) {
            mem_bindings[to_upper(it.key())] = it.value();
        }
    }
    if (strict_sram_mode && mem_bindings.empty() && !sram_instances.empty()) {
        throw std::runtime_error(
            "memory_model_version>=2 requires explicit memory_bindings for SRAM modeling."
        );
    }

    auto bound_instances = [&](const std::string& op_type, const std::string& hw_unit, bool is_read) {
        std::vector<std::string> out;
        auto bit = mem_bindings.find(to_upper(op_type));
        if (bit != mem_bindings.end()) {
            const auto& b = bit->second;
            if (b.is_array()) {
                for (const auto& x : b) {
                    std::string id = x.get<std::string>();
                    if (sram_instances.count(id)) out.push_back(id);
                }
            } else if (b.is_object()) {
                const char* key = is_read ? "read" : "write";
                if (b.contains(key) && b[key].is_array()) {
                    for (const auto& x : b[key]) {
                        std::string id = x.get<std::string>();
                        if (sram_instances.count(id)) out.push_back(id);
                    }
                }
            }
        }
        if (!out.empty()) return out;
        if (strict_sram_mode) {
            // In strict mode there is no implicit fallback. Binding must be explicit.
            return out;
        }
        const std::string hwu = to_upper(hw_unit);
        for (const auto& p : sram_instances) {
            const std::string u = to_upper(p.second.unit);
            if (!u.empty() && (hwu.find(u) != std::string::npos || u.find(hwu) != std::string::npos)) {
                out.push_back(p.first);
            }
        }
        if (!out.empty()) return out;
        for (const auto& p : sram_instances) out.push_back(p.first);
        return out;
    };

    auto simulate_instance_cycles = [&](int64_t bytes_amt, bool is_read, const SramInstCfg& inst) {
        struct R { int64_t cycles; int64_t nacc; int64_t conflicts; };
        if (bytes_amt <= 0) return R{0,0,0};
        const int banks = std::max(1, inst.banks);
        const int ports = std::max(1, is_read ? inst.read_ports : inst.write_ports);
        const double bw_gbps = std::max(0.0, is_read ? inst.read_bw_gbps : inst.write_bw_gbps);
        if (strict_sram_mode && bw_gbps <= 0.0) {
            throw std::runtime_error(
                std::string("SRAM block '") + inst.id + "' has non-positive " +
                (is_read ? "read_bw_gbps" : "write_bw_gbps") +
                " in strict memory model mode."
            );
        }
        const double bw_Bps = std::max(1.0, bw_gbps * 1e9 / 8.0);
        const int lat_c = std::max(0, is_read ? inst.read_latency_cycles : inst.write_latency_cycles);
        const int64_t service_bw_c = std::max<int64_t>(1, static_cast<int64_t>(std::llround((static_cast<double>(granule) / bw_Bps) * cycles_per_sec)));
        const int64_t nacc = (bytes_amt + granule - 1) / granule;
        std::vector<std::vector<int64_t>> bank_ports(banks, std::vector<int64_t>(ports, 0));
        int64_t finish_max = 0, conflicts = 0;
        for (int64_t a = 0; a < nacc; ++a) {
            const int b = static_cast<int>(a % banks);
            int pidx = 0;
            for (int p = 1; p < ports; ++p) {
                if (bank_ports[b][p] < bank_ports[b][pidx]) pidx = p;
            }
            const int64_t start = bank_ports[b][pidx];
            if (start > 0) conflicts++;
            const int64_t finish = start + lat_c + service_bw_c;
            bank_ports[b][pidx] = finish;
            finish_max = std::max(finish_max, finish);
        }
        return R{finish_max, nacc, conflicts};
    };

    // Determine which SRAMs have on-chip readers/writers from memory_bindings
    std::unordered_set<std::string> sram_has_reader;
    std::unordered_set<std::string> sram_has_writer;
    for (const auto& mb : mem_bindings) {
        const auto& b = mb.second;
        auto collect = [&](const char* key, std::unordered_set<std::string>& target) {
            if (b.is_array()) {
                for (const auto& x : b) target.insert(x.get<std::string>());
            } else if (b.is_object() && b.contains(key) && b[key].is_array()) {
                for (const auto& x : b[key]) target.insert(x.get<std::string>());
            }
        };
        collect("read", sram_has_reader);
        collect("write", sram_has_writer);
    }

    // Per-SRAM byte accumulators
    std::unordered_map<std::string, int64_t> sram_read_total;
    std::unordered_map<std::string, int64_t> sram_write_total;
    std::unordered_map<std::string, int64_t> sram_conflicts_total;

    if (!sram_instances.empty()) {
        for (auto& p : op_scheduled_ir.nodes) {
            const std::string& op_id = p.first;
            auto& n = p.second;
            const int64_t rb = read_bytes[op_id];
            const int64_t wb = write_bytes[op_id];
            if (rb <= 0 && wb <= 0) continue;
            const std::string op_type = op_type_by_id[op_id];
            const std::string hw_unit = n.mapped_node.hw_unit;
            int64_t r_cycles = 0, w_cycles = 0;
            if (rb > 0) {
                auto insts = bound_instances(op_type, hw_unit, true);
                if (strict_sram_mode && insts.empty()) {
                    throw std::runtime_error(
                        std::string("No explicit SRAM read binding for op_type='") + op_type +
                        "' hw_unit='" + hw_unit + "' in strict memory model mode."
                    );
                }
                if (!insts.empty()) {
                    const int64_t chunk = (rb + static_cast<int64_t>(insts.size()) - 1) / static_cast<int64_t>(insts.size());
                    for (const auto& iid : insts) {
                        const auto it = sram_instances.find(iid);
                        if (it == sram_instances.end()) continue;
                        auto rr = simulate_instance_cycles(chunk, true, it->second);
                        r_cycles = std::max(r_cycles, rr.cycles);
                        diag.sram_bank_conflicts += rr.conflicts;
                        sram_read_total[iid] += chunk;
                        sram_conflicts_total[iid] += rr.conflicts;
                        if (it->second.has_read_pj) diag.sram_io_energy_pj_total += it->second.read_pj * rr.nacc;
                    }
                }
            }
            if (wb > 0) {
                auto insts = bound_instances(op_type, hw_unit, false);
                if (strict_sram_mode && insts.empty()) {
                    throw std::runtime_error(
                        std::string("No explicit SRAM write binding for op_type='") + op_type +
                        "' hw_unit='" + hw_unit + "' in strict memory model mode."
                    );
                }
                if (!insts.empty()) {
                    const int64_t chunk = (wb + static_cast<int64_t>(insts.size()) - 1) / static_cast<int64_t>(insts.size());
                    for (const auto& iid : insts) {
                        const auto it = sram_instances.find(iid);
                        if (it == sram_instances.end()) continue;
                        auto rr = simulate_instance_cycles(chunk, false, it->second);
                        w_cycles = std::max(w_cycles, rr.cycles);
                        diag.sram_bank_conflicts += rr.conflicts;
                        sram_write_total[iid] += chunk;
                        sram_conflicts_total[iid] += rr.conflicts;
                        if (it->second.has_write_pj) diag.sram_io_energy_pj_total += it->second.write_pj * rr.nacc;
                    }
                }
            }
            const int64_t sram_c = std::max(r_cycles, w_cycles);
            if (sram_c > n.duration) {
                n.duration = sram_c;
                diag.sram_adjusted_ops++;
            }
        }
    }

    // Compute per-SRAM DRAM traffic classification
    for (const auto& sp : sram_instances) {
        const std::string& sid = sp.first;
        const auto& inst = sp.second;
        SramTrafficEntry entry;
        entry.sram_id = sid;

        // Size from config
        int64_t size_kb = 0;
        if (hw.contains("sram_blocks") && hw["sram_blocks"].is_array()) {
            for (const auto& blk : hw["sram_blocks"]) {
                std::string bid = blk.value("id", blk.value("name", std::string("")));
                if (bid == sid) {
                    size_kb = blk.value("size_kb", 0);
                    break;
                }
            }
        }
        entry.size_bytes = size_kb * 1024;
        entry.total_read_bytes = sram_read_total[sid];
        entry.total_write_bytes = sram_write_total[sid];
        entry.bank_conflicts = sram_conflicts_total[sid];
        entry.has_onchip_reader = sram_has_reader.count(sid) > 0;
        entry.has_onchip_writer = sram_has_writer.count(sid) > 0;

        // Classify: streaming FIFO, read-only (DRAM-filled), or on-chip intermediate
        const std::string sid_lower = [&]{
            std::string s = sid;
            std::transform(s.begin(), s.end(), s.begin(), [](unsigned char c){ return std::tolower(c); });
            return s;
        }();
        entry.is_streaming = (sid_lower.find("fifo") != std::string::npos);

        if (entry.is_streaming) {
            entry.dram_traffic_bytes = entry.total_read_bytes + entry.total_write_bytes;
        } else if (entry.has_onchip_reader && !entry.has_onchip_writer) {
            // Read-only (weights/tables): loaded once from DRAM
            entry.dram_traffic_bytes = entry.size_bytes;
        } else if (entry.has_onchip_reader && entry.has_onchip_writer) {
            // On-chip intermediate (activations): no DRAM traffic
            entry.dram_traffic_bytes = 0;
        } else {
            entry.dram_traffic_bytes = entry.size_bytes;
        }

        diag.per_sram_traffic[sid] = entry;
    }

    return diag;
}

} // namespace rendersim


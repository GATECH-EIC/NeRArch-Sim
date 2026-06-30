#include "NerArchSim/timing_model.hpp"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <string>
#include <unordered_map>

namespace rendersim {

using json = nlohmann::json;

static std::string trim_quotes(std::string v) {
    if (v.size() >= 2 && v.front() == '"' && v.back() == '"') {
        return v.substr(1, v.size() - 2);
    }
    return v;
}

static bool parse_double_attr(const std::unordered_map<std::string, std::string>& attrs,
                              const std::string& key,
                              double& out) {
    auto it = attrs.find(key);
    if (it == attrs.end()) return false;
    try {
        out = std::stod(trim_quotes(it->second));
        return true;
    } catch (...) {
        return false;
    }
}

static bool parse_int_attr(const std::unordered_map<std::string, std::string>& attrs,
                           const std::string& key,
                           int64_t& out) {
    double d = 0.0;
    if (!parse_double_attr(attrs, key, d)) return false;
    out = static_cast<int64_t>(std::llround(d));
    return true;
}

static int64_t tensor_elems(const TensorDesc& t) {
    if (t.shape.empty()) return 1;
    int64_t elems = 1;
    for (int32_t d : t.shape) elems *= std::max<int32_t>(1, d);
    return std::max<int64_t>(1, elems);
}

static int64_t batch_points_from_inputs(const OperatorNode& op) {
    if (op.inputs.empty()) return -1;
    const auto& s = op.inputs[0].shape;
    if (s.size() < 2) return -1;
    return std::max<int64_t>(1, s[0]) * std::max<int64_t>(1, s[1]);
}

static bool parse_weight_shapes_flops(const std::string& spec, int64_t points, int64_t& out_flops) {
    // Format: "in0xout0;in1xout1;..."
    int64_t per_point = 0;
    size_t start = 0;
    bool any = false;
    while (start < spec.size()) {
        size_t end = spec.find(';', start);
        if (end == std::string::npos) end = spec.size();
        std::string tok = spec.substr(start, end - start);
        size_t x = tok.find('x');
        if (x != std::string::npos) {
            try {
                int64_t in_d = std::max<int64_t>(1, std::stoll(tok.substr(0, x)));
                int64_t out_d = std::max<int64_t>(1, std::stoll(tok.substr(x + 1)));
                per_point += 2 * in_d * out_d;
                any = true;
            } catch (...) {}
        }
        start = end + 1;
    }
    if (!any || per_point <= 0) return false;
    out_flops = (points > 0) ? std::max<int64_t>(1, per_point * points) : per_point;
    return true;
}

static std::vector<std::pair<int64_t, int64_t>> parse_weight_shapes(const std::string& spec) {
    std::vector<std::pair<int64_t, int64_t>> layers;
    size_t start = 0;
    while (start < spec.size()) {
        size_t end = spec.find(';', start);
        if (end == std::string::npos) end = spec.size();
        std::string tok = spec.substr(start, end - start);
        size_t x = tok.find('x');
        if (x != std::string::npos) {
            try {
                int64_t in_d = std::max<int64_t>(1, std::stoll(tok.substr(0, x)));
                int64_t out_d = std::max<int64_t>(1, std::stoll(tok.substr(x + 1)));
                layers.emplace_back(in_d, out_d);
            } catch (...) {}
        }
        start = end + 1;
    }
    return layers;
}

static bool derive_mlp_flops(const std::unordered_map<std::string, std::string>& attrs,
                             const OperatorNode& op,
                             int64_t& out_flops) {
    auto it = attrs.find("mlp_layer_weight_shapes");
    if (it != attrs.end()) {
        const int64_t pts = batch_points_from_inputs(op);
        if (parse_weight_shapes_flops(trim_quotes(it->second), pts, out_flops)) {
            return true;
        }
    }

    int64_t in_dim = 0, out_dim = 0, num_layers = 0, width = 0;
    if (!parse_int_attr(attrs, "mlp_in_dim", in_dim)) return false;
    if (!parse_int_attr(attrs, "mlp_out_dim", out_dim)) return false;
    if (!parse_int_attr(attrs, "mlp_num_layers", num_layers)) return false;
    if (!parse_int_attr(attrs, "mlp_layer_width", width)) return false;
    in_dim = std::max<int64_t>(1, in_dim);
    out_dim = std::max<int64_t>(1, out_dim);
    num_layers = std::max<int64_t>(1, num_layers);
    width = std::max<int64_t>(1, width);

    int64_t per_point = 2 * in_dim * width;
    if (num_layers > 2) per_point += (num_layers - 2) * (2 * width * width);
    if (num_layers >= 2) per_point += 2 * width * out_dim;
    int64_t pts = batch_points_from_inputs(op);
    out_flops = (pts > 0) ? std::max<int64_t>(1, per_point * pts) : per_point;
    return true;
}

static bool derive_mlp_cycles_with_array_model(const std::unordered_map<std::string, std::string>& attrs,
                                               const OperatorNode& op,
                                               int64_t array_rows,
                                               int64_t array_cols,
                                               double ideal_thr,
                                               int64_t& out_cycles) {
    if (array_rows <= 0 || array_cols <= 0) return false;
    auto it = attrs.find("mlp_layer_weight_shapes");
    if (it == attrs.end()) return false;
    const auto layers = parse_weight_shapes(trim_quotes(it->second));
    if (layers.empty()) return false;
    const int64_t points = std::max<int64_t>(1, batch_points_from_inputs(op));
    ideal_thr = std::max(1e-9, ideal_thr);

    double total_cycles = 0.0;
    for (const auto& l : layers) {
        const int64_t in_d = l.first;
        const int64_t out_d = l.second;
        const int64_t in_tiles = (in_d + array_cols - 1) / array_cols;
        const int64_t out_tiles = (out_d + array_rows - 1) / array_rows;
        const double padded_in = static_cast<double>(in_tiles * array_cols);
        const double padded_out = static_cast<double>(out_tiles * array_rows);
        const double util = std::max(1e-6, (static_cast<double>(in_d) * static_cast<double>(out_d)) / (padded_in * padded_out));
        const double eff_thr = std::max(1e-9, ideal_thr * util);
        const double flops = 2.0 * static_cast<double>(in_d) * static_cast<double>(out_d) * static_cast<double>(points);
        total_cycles += flops / eff_thr;
    }
    out_cycles = std::max<int64_t>(1, static_cast<int64_t>(std::llround(total_cycles)));
    return true;
}

TimingModelDiagnostics apply_exact_timing_and_optimizer(
    OperatorScheduledIR& op_scheduled_ir,
    const MappedIR& /*mapped_ir*/,
    const std::string& hardware_config_path,
    bool apply_optimizer
) {
    TimingModelDiagnostics diag;
    if (hardware_config_path.empty()) return diag;

    json hw;
    {
        std::ifstream ifs(hardware_config_path);
        if (!ifs.is_open()) return diag;
        try { ifs >> hw; } catch (...) { return diag; }
    }

    struct PerfCfg {
        int64_t lat = 1;
        double thr = 1.0;
        int64_t ii = -1;
        int64_t array_rows = -1;
        int64_t array_cols = -1;
    };
    std::unordered_map<std::string, PerfCfg> perf_by_unit;
    const auto& mods = hw.contains("hardware_modules") ? hw["hardware_modules"] : json::object();
    for (auto it = mods.begin(); it != mods.end(); ++it) {
        const std::string mid = it.key();
        const auto& m = it.value();
        const auto& p = m.contains("performance") ? m["performance"] : json::object();
        PerfCfg cfg;
        cfg.lat = std::max<int64_t>(1, p.value("latency_cycles", 1));
        cfg.thr = std::max(1e-9, p.value("throughput_ops_per_cycle", 1.0));
        if (p.contains("initiation_interval_cycles")) cfg.ii = std::max<int64_t>(1, p["initiation_interval_cycles"].get<int64_t>());
        else if (p.contains("ii_cycles")) cfg.ii = std::max<int64_t>(1, p["ii_cycles"].get<int64_t>());
        const auto& specs = m.contains("specifications") ? m["specifications"] : json::object();
        if (specs.contains("array_rows")) {
            try { cfg.array_rows = std::max<int64_t>(1, specs["array_rows"].get<int64_t>()); } catch (...) {}
        }
        if (specs.contains("array_cols")) {
            try { cfg.array_cols = std::max<int64_t>(1, specs["array_cols"].get<int64_t>()); } catch (...) {}
        }
        if ((cfg.array_rows <= 0 || cfg.array_cols <= 0) && specs.contains("array_size")) {
            try {
                if (specs["array_size"].is_string()) {
                    std::string s = specs["array_size"].get<std::string>();
                    size_t x = s.find('x');
                    if (x == std::string::npos) x = s.find('X');
                    if (x != std::string::npos) {
                        cfg.array_rows = std::max<int64_t>(1, std::stoll(s.substr(0, x)));
                        cfg.array_cols = std::max<int64_t>(1, std::stoll(s.substr(x + 1)));
                    }
                } else if (specs["array_size"].is_array() && specs["array_size"].size() >= 2) {
                    cfg.array_rows = std::max<int64_t>(1, specs["array_size"][0].get<int64_t>());
                    cfg.array_cols = std::max<int64_t>(1, specs["array_size"][1].get<int64_t>());
                }
            } catch (...) {}
        }
        const int count = std::max(1, m.value("count", 1));
        if (count > 1) {
            for (int i = 0; i < count; ++i) perf_by_unit[mid + "_" + std::to_string(i)] = cfg;
        } else {
            perf_by_unit[mid] = cfg;
        }
    }

    for (auto& pr : op_scheduled_ir.nodes) {
        auto& n = pr.second;
        auto pit = perf_by_unit.find(n.mapped_node.hw_unit);
        if (pit == perf_by_unit.end()) continue;
        const PerfCfg& perf = pit->second;

        const auto& attrs = n.mapped_node.attrs;
        int64_t work = 1;
        bool got_work = false;

        // For FIELD_COMPUTATION on array-backed engines, prefer shape-aware MLP cycles.
        if (n.mapped_node.op_node.op_type == "FIELD_COMPUTATION") {
            int64_t shape_cycles = 0;
            if (derive_mlp_cycles_with_array_model(
                    attrs,
                    n.mapped_node.op_node,
                    perf.array_rows,
                    perf.array_cols,
                    perf.thr,
                    shape_cycles) && shape_cycles > 0) {
                work = shape_cycles;
                got_work = true;
            }
        }

        double flops = 0.0;
        if (!got_work && parse_double_attr(attrs, "flop_count", flops) && flops > 0.0) {
            work = std::max<int64_t>(1, static_cast<int64_t>(std::llround(flops)));
            got_work = true;
        }
        if (!got_work) {
            int64_t mlp_flops = 0;
            if (derive_mlp_flops(attrs, n.mapped_node.op_node, mlp_flops) && mlp_flops > 0) {
                work = mlp_flops;
                got_work = true;
            }
        }
        if (!got_work) {
            int64_t w = 0;
            if (parse_int_attr(attrs, "work_elems", w) && w > 0) {
                work = w;
                got_work = true;
            }
        }
        if (!got_work) {
            if (!n.mapped_node.op_node.inputs.empty()) work = tensor_elems(n.mapped_node.op_node.inputs[0]);
            else work = 1;
        }

        const int64_t work_cycles = std::max<int64_t>(1, static_cast<int64_t>(std::ceil(static_cast<double>(work) / perf.thr)));
        const int64_t exact_duration = std::max<int64_t>(perf.lat, work_cycles);
        n.duration = std::max<int64_t>(1, exact_duration);
        n.mapped_node.attrs["hw_latency_cycles"] = std::to_string(perf.lat);
        n.mapped_node.attrs["hw_throughput_ops_per_cycle"] = std::to_string(perf.thr);
        n.mapped_node.attrs["exact_hw_duration_cycles"] = std::to_string(exact_duration);
        int64_t ii = perf.ii;
        if (ii <= 0) ii = std::max<int64_t>(1, static_cast<int64_t>(std::llround(1.0 / perf.thr)));
        n.mapped_node.attrs["issue_interval_cycles"] = std::to_string(ii);
        diag.exact_timed_ops++;
    }

    if (apply_optimizer) {
        for (auto& pr : op_scheduled_ir.nodes) {
            auto& n = pr.second;
            double sf = n.optimization_result.speedup_factor;
            if (!(sf > 0.0)) sf = 1.0;
            const int64_t base = std::max<int64_t>(1, n.duration);
            const int64_t final_d = std::max<int64_t>(1, static_cast<int64_t>(std::llround(base * sf)));
            if (final_d != base) {
                n.duration = final_d;
                diag.optimizer_adjusted_ops++;
            }
            n.mapped_node.attrs["optimizer_speedup_factor"] = std::to_string(sf);
            n.mapped_node.attrs["duration_after_optimizer_cycles"] = std::to_string(final_d);
        }
    }

    return diag;
}

} // namespace rendersim


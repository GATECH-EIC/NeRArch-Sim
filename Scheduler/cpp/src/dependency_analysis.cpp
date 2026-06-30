#include "NerArchSim/dependency_analysis.hpp"

#include <nlohmann/json.hpp>

#include <algorithm>
#include <cmath>
#include <fstream>
#include <map>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

namespace rendersim {

using json = nlohmann::json;

static std::string normalize_op_type(const std::string& t) {
    std::string u = t;
    std::transform(u.begin(), u.end(), u.begin(), [](unsigned char c){ return std::toupper(c); });
    if (u == "BLENDING") return "VOLUME_RENDERING";
    return u.empty() ? "UNKNOWN" : u;
}

static double parse_double_attr(const json& attrs, const std::string& key, double def_v = std::nan("")) {
    if (!attrs.is_object() || !attrs.contains(key)) return def_v;
    try {
        if (attrs[key].is_number()) return attrs[key].get<double>();
        if (attrs[key].is_boolean()) return attrs[key].get<bool>() ? 1.0 : 0.0;
        if (attrs[key].is_string()) return std::stod(attrs[key].get<std::string>());
    } catch (...) {}
    return def_v;
}

static int parse_int_attr(const json& attrs, const std::string& key, int def_v = -1) {
    const double d = parse_double_attr(attrs, key, std::nan(""));
    if (!std::isfinite(d)) return def_v;
    return static_cast<int>(std::llround(d));
}

static json first_shape(const json& op_node, const char* key) {
    if (!op_node.is_object() || !op_node.contains(key) || !op_node[key].is_array() || op_node[key].empty()) {
        return json::array();
    }
    const auto& t = op_node[key][0];
    if (!t.is_object() || !t.contains("shape") || !t["shape"].is_array()) return json::array();
    return t["shape"];
}

std::string generate_dependency_analysis_json_from_paths(
    const std::string& mapped_ir_path,
    const std::string& scheduled_ir_path
) {
    json mapped;
    json sched;
    {
        std::ifstream mf(mapped_ir_path);
        std::ifstream sf(scheduled_ir_path);
        if (!mf.is_open() || !sf.is_open()) {
            throw std::runtime_error("Failed to open mapped/scheduled IR JSON paths");
        }
        mf >> mapped;
        sf >> sched;
    }

    const json m_ir = mapped.value("mapped_ir", json::object());
    const json nodes = m_ir.value("nodes", json::object());
    const json edges = m_ir.value("edges", json::array());
    const json entries = sched.value("system_schedule", json::object()).value("entries", json::array());

    std::unordered_map<std::string, std::string> op_type;
    std::unordered_map<std::string, int64_t> start_cycle;
    std::unordered_map<std::string, int64_t> duration;
    std::map<std::string, int64_t> node_type_counts;
    std::map<std::string, int64_t> transition_counts;

    for (auto it = nodes.begin(); it != nodes.end(); ++it) {
        const std::string nid = it.key();
        const json ninfo = it.value();
        const json op_node = ninfo.value("op_node", json::object());
        const std::string t = normalize_op_type(op_node.value("op_type", "UNKNOWN"));
        op_type[nid] = t;
        node_type_counts[t] += 1;
    }
    const int64_t total_nodes = static_cast<int64_t>(op_type.size());

    for (const auto& e : entries) {
        const std::string op_id = e.value("op_id", "");
        start_cycle[op_id] = e.value("start_cycle", 0LL);
        duration[op_id] = e.value("duration", 0LL);
    }

    json field_to_encoding_violations = json::array();
    json order_violations = json::array();

    for (const auto& e : edges) {
        if (!e.is_array() || e.size() != 2) continue;
        const std::string src = e[0].is_string() ? e[0].get<std::string>() : "";
        const std::string dst = e[1].is_string() ? e[1].get<std::string>() : "";
        const std::string src_t = op_type.count(src) ? op_type[src] : "UNKNOWN";
        const std::string dst_t = op_type.count(dst) ? op_type[dst] : "UNKNOWN";
        transition_counts[src_t + "->" + dst_t] += 1;

        if (src_t == "FIELD_COMPUTATION" &&
            (dst_t == "ENCODING" || dst_t == "POSITIONAL_ENCODE" || dst_t == "HASH_ENCODE")) {
            if (field_to_encoding_violations.size() < 20) field_to_encoding_violations.push_back({src, dst});
        }

        if (start_cycle.count(src) && start_cycle.count(dst)) {
            const int64_t src_finish = start_cycle[src] + duration[src];
            if (src_finish > start_cycle[dst] && order_violations.size() < 20) {
                order_violations.push_back({src, dst, src_finish, start_cycle[dst]});
            }
        }
    }

    auto c = [&](const char* a, const char* b) -> int64_t {
        const std::string k = std::string(a) + "->" + std::string(b);
        auto it = transition_counts.find(k);
        return (it == transition_counts.end()) ? 0 : it->second;
    };
    json chain_counts = {
        {"sampling_to_encoding", c("SAMPLING","ENCODING") + c("SAMPLING","POSITIONAL_ENCODE") + c("SAMPLING","HASH_ENCODE")},
        {"encoding_to_field_computation", c("ENCODING","FIELD_COMPUTATION") + c("POSITIONAL_ENCODE","FIELD_COMPUTATION") + c("HASH_ENCODE","FIELD_COMPUTATION")},
        {"field_computation_to_volume_rendering", c("FIELD_COMPUTATION","VOLUME_RENDERING")},
    };

    std::vector<std::pair<std::string, int64_t>> sorted_transitions(transition_counts.begin(), transition_counts.end());
    std::sort(sorted_transitions.begin(), sorted_transitions.end(),
              [](const auto& a, const auto& b){ return a.second > b.second; });
    json top_transitions = json::array();
    for (size_t i = 0; i < sorted_transitions.size() && i < 20; ++i) {
        top_transitions.push_back({{"transition", sorted_transitions[i].first}, {"count", sorted_transitions[i].second}});
    }

    // Trait grouping
    struct GroupAgg {
        std::string op_type;
        json input_shape = json::array();
        json output_shape = json::array();
        json mlp_signature = json::object();
        bool has_flop_count = false;
        int64_t count = 0;
        std::map<std::string, int64_t> hw_counts;
        std::vector<std::string> samples;
        double flop_min = std::numeric_limits<double>::infinity();
        double flop_max = -std::numeric_limits<double>::infinity();
        bool has_flop_range = false;
    };
    std::unordered_map<std::string, GroupAgg> groups;

    struct PerTypeAgg {
        int64_t count = 0;
        int64_t with_flop = 0;
        int64_t with_mlp = 0;
        std::set<std::string> in_shapes;
        std::set<std::string> out_shapes;
    };
    std::map<std::string, PerTypeAgg> per_type;

    for (auto it = nodes.begin(); it != nodes.end(); ++it) {
        const std::string nid = it.key();
        const json ninfo = it.value();
        const json op_node = ninfo.value("op_node", json::object());
        const json attrs = ninfo.value("attrs", json::object());
        const std::string t = normalize_op_type(op_node.value("op_type", "UNKNOWN"));
        const std::string hw = ninfo.value("hw_unit", "UNKNOWN");
        const json in_s = first_shape(op_node, "inputs");
        const json out_s = first_shape(op_node, "outputs");

        const int mlp_in = parse_int_attr(attrs, "mlp_in_dim", -1);
        const int mlp_layers = parse_int_attr(attrs, "mlp_num_layers", -1);
        const int mlp_w = parse_int_attr(attrs, "mlp_layer_width", -1);
        const int mlp_out = parse_int_attr(attrs, "mlp_out_dim", -1);
        const bool has_mlp = (mlp_in >= 0 || mlp_layers >= 0 || mlp_w >= 0 || mlp_out >= 0);
        const double flop = parse_double_attr(attrs, "flop_count", std::nan(""));
        const bool has_flop = std::isfinite(flop) && flop > 0.0;

        std::string key = t + "|" + in_s.dump() + "|" + out_s.dump() + "|" +
                          std::to_string(mlp_in) + "|" + std::to_string(mlp_layers) + "|" +
                          std::to_string(mlp_w) + "|" + std::to_string(mlp_out) + "|" +
                          (has_flop ? "1" : "0");
        auto& g = groups[key];
        if (g.count == 0) {
            g.op_type = t;
            g.input_shape = in_s;
            g.output_shape = out_s;
            g.mlp_signature = {
                {"mlp_in_dim", mlp_in >= 0 ? json(mlp_in) : json(nullptr)},
                {"mlp_num_layers", mlp_layers >= 0 ? json(mlp_layers) : json(nullptr)},
                {"mlp_layer_width", mlp_w >= 0 ? json(mlp_w) : json(nullptr)},
                {"mlp_out_dim", mlp_out >= 0 ? json(mlp_out) : json(nullptr)},
            };
            g.has_flop_count = has_flop;
        }
        g.count += 1;
        g.hw_counts[hw] += 1;
        if (g.samples.size() < 5) g.samples.push_back(nid);
        if (has_flop) {
            g.has_flop_range = true;
            g.flop_min = std::min(g.flop_min, flop);
            g.flop_max = std::max(g.flop_max, flop);
        }

        auto& pt = per_type[t];
        pt.count += 1;
        if (has_flop) pt.with_flop += 1;
        if (has_mlp) pt.with_mlp += 1;
        pt.in_shapes.insert(in_s.dump());
        pt.out_shapes.insert(out_s.dump());
    }

    std::vector<GroupAgg> sorted_groups;
    sorted_groups.reserve(groups.size());
    for (const auto& kv : groups) sorted_groups.push_back(kv.second);
    std::sort(sorted_groups.begin(), sorted_groups.end(),
              [](const GroupAgg& a, const GroupAgg& b){ return a.count > b.count; });

    json top_grouped_traits = json::array();
    for (size_t i = 0; i < sorted_groups.size() && i < 30; ++i) {
        const auto& g = sorted_groups[i];
        json hw_counts = json::object();
        std::string dom_hw = "UNKNOWN";
        int64_t dom_c = -1;
        for (const auto& hc : g.hw_counts) {
            hw_counts[hc.first] = hc.second;
            if (hc.second > dom_c) {
                dom_c = hc.second;
                dom_hw = hc.first;
            }
        }
        top_grouped_traits.push_back({
            {"op_type", g.op_type},
            {"count", g.count},
            {"input_shape", g.input_shape},
            {"output_shape", g.output_shape},
            {"mlp_signature", g.mlp_signature},
            {"has_flop_count", g.has_flop_count},
            {"dominant_hw_unit", dom_hw},
            {"hw_unit_counts", hw_counts},
            {"sample_op_ids", g.samples},
            {"flop_count_min", g.has_flop_range ? json(g.flop_min) : json(nullptr)},
            {"flop_count_max", g.has_flop_range ? json(g.flop_max) : json(nullptr)},
        });
    }

    json per_type_out = json::object();
    for (const auto& kv : per_type) {
        const std::string& t = kv.first;
        const auto& pt = kv.second;
        const int64_t denom = std::max<int64_t>(1, pt.count);
        json top_for_t = json::array();
        int taken = 0;
        for (const auto& g : top_grouped_traits) {
            if (g.value("op_type", "") == t) {
                top_for_t.push_back(g);
                taken++;
                if (taken >= 5) break;
            }
        }
        per_type_out[t] = {
            {"count", pt.count},
            {"nodes_with_flop_count", pt.with_flop},
            {"nodes_with_mlp_metadata", pt.with_mlp},
            {"flop_count_coverage_ratio", static_cast<double>(pt.with_flop) / static_cast<double>(denom)},
            {"mlp_metadata_coverage_ratio", static_cast<double>(pt.with_mlp) / static_cast<double>(denom)},
            {"unique_input_shape_count", static_cast<int64_t>(pt.in_shapes.size())},
            {"unique_output_shape_count", static_cast<int64_t>(pt.out_shapes.size())},
            {"top_trait_groups", top_for_t},
        };
    }

    json node_type_distribution = json::object();
    for (const auto& kv : node_type_counts) {
        node_type_distribution[kv.first] = {
            {"count", kv.second},
            {"ratio", total_nodes > 0 ? static_cast<double>(kv.second) / static_cast<double>(total_nodes) : 0.0}
        };
    }

    json transition_counts_json = json::object();
    for (const auto& kv : transition_counts) transition_counts_json[kv.first] = kv.second;

    json out = {
        {"total_nodes", total_nodes},
        {"total_edges", static_cast<int64_t>(edges.size())},
        {"node_type_counts", node_type_counts},
        {"node_type_distribution", node_type_distribution},
        {"operator_trait_summary", {
            {"trait_group_count", static_cast<int64_t>(sorted_groups.size())},
            {"top_grouped_traits", top_grouped_traits},
            {"per_type", per_type_out}
        }},
        {"canonical_chain_counts", chain_counts},
        {"transition_counts", transition_counts_json},
        {"top_transitions", top_transitions},
        {"checks", {
            {"field_to_encoding_violation_count", static_cast<int64_t>(field_to_encoding_violations.size())},
            {"dependency_order_violation_count", static_cast<int64_t>(order_violations.size())},
        }},
        {"samples", {
            {"field_to_encoding_violations", field_to_encoding_violations},
            {"dependency_order_violations", order_violations},
        }},
    };

    return out.dump(2);
}

} // namespace rendersim


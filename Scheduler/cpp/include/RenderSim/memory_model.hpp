#pragma once

#include "operator_scheduler.hpp"
#include <string>
#include <unordered_map>

namespace rendersim {

struct SramTrafficEntry {
    std::string sram_id;
    int64_t size_bytes = 0;
    int64_t total_read_bytes = 0;
    int64_t total_write_bytes = 0;
    int64_t dram_traffic_bytes = 0;
    int64_t bank_conflicts = 0;
    bool has_onchip_writer = false;
    bool has_onchip_reader = false;
    bool is_streaming = false;
};

struct MemoryModelDiagnostics {
    int64_t dram_adjusted_ops = 0;
    int64_t sram_adjusted_ops = 0;
    int64_t sram_bank_conflicts = 0;
    int32_t hierarchy_levels = 0;
    double shared_memory_contention_factor = 1.0;
    double sram_io_energy_pj_total = 0.0;
    std::unordered_map<std::string, SramTrafficEntry> per_sram_traffic;
};

// Apply hierarchy/DRAM + banked SRAM constraints to op durations in-place.
MemoryModelDiagnostics apply_memory_model_constraints(
    OperatorScheduledIR& op_scheduled_ir,
    const MappedIR& mapped_ir,
    const std::string& hardware_config_path
);

} // namespace rendersim

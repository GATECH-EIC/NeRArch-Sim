#pragma once

#include "operator_scheduler.hpp"
#include <string>

namespace rendersim {

struct TimingModelDiagnostics {
    int64_t exact_timed_ops = 0;
    int64_t optimizer_adjusted_ops = 0;
};

// Apply exact per-op timing from hardware latency/throughput metadata and
// then apply optimizer speedup factors on top of that baseline.
TimingModelDiagnostics apply_exact_timing_and_optimizer(
    OperatorScheduledIR& op_scheduled_ir,
    const MappedIR& mapped_ir,
    const std::string& hardware_config_path,
    bool apply_optimizer = true
);

} // namespace rendersim


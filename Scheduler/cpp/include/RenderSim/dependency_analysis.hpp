#pragma once

#include <string>

namespace rendersim {

// Generate dependency-analysis JSON from mapped/scheduled IR JSON files.
// Returns a pretty-printed JSON string.
std::string generate_dependency_analysis_json_from_paths(
    const std::string& mapped_ir_path,
    const std::string& scheduled_ir_path
);

} // namespace rendersim


#ifndef FOURDGS_TEMPORAL_CULLING_H
#define FOURDGS_TEMPORAL_CULLING_H

#include "LUMINAPackDef.h"
#include <ac_channel.h>
#include <nvhls_connections.h>

// Temporal Culling Unit for 4D Gaussian Splatting
// Filters 4D Gaussians (x, y, z, t) based on whether their temporal
// extent [t_min, t_max] overlaps the target rendering timestamp.
// Gaussians outside the temporal range are discarded.

#pragma hls_design block
class TemporalCulling : public match::Module {
    SC_HAS_PROCESS(TemporalCulling);
public:
    Connections::In<GAUSSIAN_4D_TYPE>       GaussianIn;
    Connections::Out<TEMPORAL_CULL_OUT_TYPE> GaussianOut;
    Connections::In<FP16_TYPE>              TargetTimestamp;

    TemporalCulling(sc_module_name name) : match::Module(name),
                                           GaussianIn("GaussianIn"),
                                           GaussianOut("GaussianOut"),
                                           TargetTimestamp("TargetTimestamp") {
        SC_THREAD(CullProcess);
        sensitive << clk.pos();
        async_reset_signal_is(rst, false);
    }

    void CullProcess() {
        GaussianIn.Reset();
        GaussianOut.Reset();
        TargetTimestamp.Reset();
        wait();

        FP16_TYPE target_t = FP16_TYPE(0);

        while (1) {
            wait();

            if (TargetTimestamp.PopNB(target_t)) {
                // Update target timestamp when available
            }

            GAUSSIAN_4D_TYPE g4d = GaussianIn.Pop();

            TEMPORAL_CULL_OUT_TYPE out;
            // Check temporal overlap: t_min <= target_t <= t_max
            bool in_range = (g4d.t_min <= target_t) && (target_t <= g4d.t_max);
            out.x = g4d.x;
            out.y = g4d.y;
            out.z = g4d.z;
            out.valid = in_range;

            if (in_range) {
                GaussianOut.Push(out);
            }
        }
    }
};

#endif // FOURDGS_TEMPORAL_CULLING_H

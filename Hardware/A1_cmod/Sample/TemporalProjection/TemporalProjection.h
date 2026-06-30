#ifndef FOURDGS_TEMPORAL_PROJECTION_H
#define FOURDGS_TEMPORAL_PROJECTION_H

#include "LUMINAPackDef.h"
#include <ac_channel.h>
#include <nvhls_connections.h>

// Temporal Projection Unit for 4D Gaussian Splatting
// Evaluates temporal basis functions at the target timestamp to extract
// standard 3D Gaussian parameters from 4D Gaussian representations.
// After projection, the output is a standard 3D Gaussian that can be
// processed by the existing 3DGS pipeline (frustum culling, sorting,
// rasterization).

#pragma hls_design block
class TemporalProjection : public match::Module {
    SC_HAS_PROCESS(TemporalProjection);
public:
    Connections::In<TEMPORAL_CULL_OUT_TYPE>  ProjectionIn;
    Connections::Out<TEMPORAL_CULL_OUT_TYPE> ProjectionOut;
    Connections::In<FP16_TYPE>              TargetTimestamp;

    TemporalProjection(sc_module_name name) : match::Module(name),
                                              ProjectionIn("ProjectionIn"),
                                              ProjectionOut("ProjectionOut"),
                                              TargetTimestamp("TargetTimestamp") {
        SC_THREAD(ProjectProcess);
        sensitive << clk.pos();
        async_reset_signal_is(rst, false);
    }

    void ProjectProcess() {
        ProjectionIn.Reset();
        ProjectionOut.Reset();
        TargetTimestamp.Reset();
        wait();

        FP16_TYPE target_t = FP16_TYPE(0);

        while (1) {
            wait();

            if (TargetTimestamp.PopNB(target_t)) {
                // Update target timestamp
            }

            TEMPORAL_CULL_OUT_TYPE g3d = ProjectionIn.Pop();

            // Temporal basis evaluation: interpolate 3D position at target_t
            // For 4D-Rotor Gaussian: apply rotation and translation based on
            // temporal deformation field evaluated at target_t.
            // Simplified: pass through position (full implementation would
            // evaluate deformation MLP or polynomial basis)
            TEMPORAL_CULL_OUT_TYPE out;
            out.x = g3d.x;
            out.y = g3d.y;
            out.z = g3d.z;
            out.valid = g3d.valid;

            ProjectionOut.Push(out);
        }
    }
};

#endif // FOURDGS_TEMPORAL_PROJECTION_H

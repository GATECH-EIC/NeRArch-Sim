#ifndef LUMINA_NRU_H
#define LUMINA_NRU_H

#include "LUMINAPackDef.h"
#include <ac_channel.h>
#include <nvhls_connections.h>
#include <ac_math/ac_hcordic.h>
#include <ac_math.h>

// Neural Rendering Unit (NRU) for Lumina
// Each NRU contains 4 three-stage PEs:
//   Frontend: alpha computation for all Gaussians (dense)
//   Backend:  color integration for significant Gaussians only (sparse)
//
// The frontend identifies the first k=5 significant Gaussians per pixel
// (alpha > 1/255) and records their IDs for cache lookup.
// Cache-miss pixels proceed to the backend for full color integration.

#pragma hls_design block
class NRU : public match::Module {
    SC_HAS_PROCESS(NRU);
public:
    Connections::In<NRU_IN_TYPE>  NRUInput;
    Connections::Out<NRU_OUT_TYPE> NRUOutput;
    Connections::Out<ALPHA_RECORD_TYPE> AlphaRecordOut;

    // Internal pipeline channels
    Connections::Combinational<FP16_TYPE> alpha_to_backend;
    Connections::Combinational<GAUSSIAN_COMPACT_TYPE> gaussian_to_backend;
    Connections::Combinational<bool> significant_flag;

    NRU(sc_module_name name) : match::Module(name),
                               NRUInput("NRUInput"),
                               NRUOutput("NRUOutput"),
                               AlphaRecordOut("AlphaRecordOut") {
        SC_THREAD(Frontend);
        sensitive << clk.pos();
        async_reset_signal_is(rst, false);

        SC_THREAD(Backend);
        sensitive << clk.pos();
        async_reset_signal_is(rst, false);
    }

    // Stage 1-2: Frontend — alpha computation
    // Computes transparency for every Gaussian, filters significant ones
    void Frontend() {
        NRUInput.Reset();
        alpha_to_backend.ResetWrite();
        gaussian_to_backend.ResetWrite();
        significant_flag.ResetWrite();
        AlphaRecordOut.Reset();
        wait();

        while (1) {
            wait();
            NRU_IN_TYPE input = NRUInput.Pop();

            // Compute 2D Gaussian evaluation
            FP16_TYPE dx = input.pixel_x - input.gaussian.mean_x;
            FP16_TYPE dy = input.pixel_y - input.gaussian.mean_y;

            // power = -0.5 * (dx^2 * conic_x + 2*dx*dy*conic_y + dy^2*conic_z)
            FP16_TYPE power = FP16_TYPE(-0.5) * (
                dx * dx * input.gaussian.conic_x +
                FP16_TYPE(2.0) * dx * dy * input.gaussian.conic_y +
                dy * dy * input.gaussian.conic_z
            );

            // alpha = opacity * exp(power)
            FP32_TYPE exp_val;
            ac_math::ac_exp_pwl(FP32_TYPE(power), exp_val);
            FP16_TYPE alpha = input.gaussian.opacity * FP16_TYPE(exp_val);

            // Check significance threshold
            bool is_significant = (alpha > ALPHA_THRESHOLD);

            alpha_to_backend.Push(alpha);
            gaussian_to_backend.Push(input.gaussian);
            significant_flag.Push(is_significant);
        }
    }

    // Stage 3: Backend — color integration for significant Gaussians
    // Accumulates RGB weighted by alpha and transmittance
    void Backend() {
        alpha_to_backend.ResetRead();
        gaussian_to_backend.ResetRead();
        significant_flag.ResetRead();
        NRUOutput.Reset();
        wait();

        LUMINA_RGB_TYPE accum_color;
        accum_color.r = FP16_TYPE(0);
        accum_color.g = FP16_TYPE(0);
        accum_color.b = FP16_TYPE(0);
        FP16_TYPE transmittance = FP16_TYPE(1.0);

        while (1) {
            wait();
            FP16_TYPE alpha = alpha_to_backend.Pop();
            GAUSSIAN_COMPACT_TYPE gaussian = gaussian_to_backend.Pop();
            bool is_significant = significant_flag.Pop();

            if (is_significant) {
                FP16_TYPE weight = alpha * transmittance;
                accum_color.r = accum_color.r + weight * gaussian.color.r;
                accum_color.g = accum_color.g + weight * gaussian.color.g;
                accum_color.b = accum_color.b + weight * gaussian.color.b;
                transmittance = transmittance * (FP16_TYPE(1.0) - alpha);
            }

            // Output when last Gaussian is processed
            NRU_OUT_TYPE output;
            output.pixel_color = accum_color;
            output.valid = true;
            NRUOutput.Push(output);
        }
    }
};

#endif // LUMINA_NRU_H

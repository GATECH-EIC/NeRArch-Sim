#include "TemporalProjection.h"
#include <systemc.h>
int sc_main(int argc, char* argv[]) {
    sc_report_handler::set_actions(SC_WARNING, SC_DO_NOTHING);
    sc_signal<bool> clk, rst;
    TemporalProjection dut("dut");
    dut.clk(clk); dut.rst(rst);
    rst = false; sc_start(1, SC_NS);
    rst = true;  sc_start(1, SC_NS);
    rst = false; sc_start(10, SC_NS);
    return 0;
}

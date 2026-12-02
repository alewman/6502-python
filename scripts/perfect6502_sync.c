// SPDX-License-Identifier: MIT
/* perfect6502 (the visual6502 netlist; MIT, Steil and the Silvermans), run as
 * a closed box: SYNC in every cycle through the power-on reset, BRK, an NMI
 * entry and JAM (docs/validation.md, "SO and SYNC against perfect6502").
 * Build as scripts/perfect6502_so.c says. One line per cycle, sampled in phi2:
 * cycle, address, read or Write, SYNC, data, P, IR. */
#include <stdio.h>
#include <string.h>
#include "types.h"
#include "netlist_sim.h"
#include "perfect6502.h"

enum { N_NMI = 1297, N_SYNC = 539, N_CLK0 = 1171, N_RW = 1156 };

int main(void) {
    memset(memory, 0xEA, sizeof memory);                 /* NOP everywhere */
    memory[0xFFFC] = 0x00; memory[0xFFFD] = 0x02;
    memory[0xFFFE] = 0x00; memory[0xFFFF] = 0x04;
    memory[0xFFFA] = 0x00; memory[0xFFFB] = 0x05;
    memory[0x0210] = 0x00; memory[0x0211] = 0x00;        /* BRK */
    memory[0x0400] = 0x40;                               /* RTI */
    memory[0x0500] = 0x40;                               /* RTI */
    memory[0x0228] = 0x02;                               /* JAM */
    state_t *s = initAndResetChip();
    int c = 0;
    for (int h = 0; h < 2 * 130; h++) {
        step(s);
        if (!isNodeHigh(s, N_CLK0)) continue;
        c++;
        if (c == 70) { setNode(s, N_NMI, 0); recalcNodeList(s); }
        if (c == 74) { setNode(s, N_NMI, 1); recalcNodeList(s); }
        printf("%3d %04X %c sync=%d data=%02X P=%02X IR=%02X\n", c, readAddressBus(s),
               isNodeHigh(s, N_RW) ? 'r' : 'W', isNodeHigh(s, N_SYNC), readDataBus(s), readP(s),
               readIR(s));
    }
    destroyChip(s);
    return 0;
}

// SPDX-License-Identifier: MIT
/* perfect6502 (the visual6502 netlist; MIT, Steil and the Silvermans), run as
 * a closed box: when a falling edge on SO sets V, against every instruction
 * that reads or writes V (docs/validation.md, "SO and SYNC against
 * perfect6502"). Build against a perfect6502 checkout (pinned 09fc542):
 *
 *   P=/path/to/perfect6502
 *   gcc -O2 -I$P -o p6502_so scripts/perfect6502_so.c $P/netlist_sim.c $P/perfect6502.c
 *   ./p6502_so
 *
 * Cycle 0 is the phi2 sample of the opcode fetch of X at $0210 (SYNC high).
 * SO, held high, is pulled low just before half-step h0 + k, so k = 2n - 1
 * and k = 2n put the edge in cycle n (its phi1 and its phi2). Per k: the
 * first cycle whose P shows V, V at the fetch of $0218 (or of the branch
 * target $0230), whether the branch went, and the V bit of the last byte
 * pushed. The last two tables take an IRQ right after ADC #0 and run BRK. */
#include <stdio.h>
#include <string.h>
#include "types.h"
#include "netlist_sim.h"
#include "perfect6502.h"

enum { N_SO = 1672, N_SYNC = 539, N_CLK0 = 1171, N_RW = 1156, N_IRQ = 103 };

static int h0, decimal, irq;

static void setup(const unsigned char *x, int n) {
    memset(memory, 0xEA, sizeof memory);                 /* NOP everywhere */
    memory[0xFFFC] = 0x00; memory[0xFFFD] = 0x02;
    memory[0xFFFE] = 0x00; memory[0xFFFF] = 0x04;        /* IRQ/BRK: $0400, NOPs */
    memory[0x0200] = 0xA9; memory[0x0201] = 0x00;        /* LDA #0 */
    memory[0x0202] = 0xB8;                               /* CLV */
    memory[0x0203] = decimal ? 0xF8 : 0x58;              /* SED, or CLI */
    memory[0x01BE] = 0x00; memory[0x01BF] = 0x17; memory[0x01C0] = 0x02; /* PLP, RTI */
    memory[0x0300] = 0x00;                               /* BIT operand: bit 6 clear */
    memcpy(memory + 0x0210, x, n);
}

static int trial(const unsigned char *x, int n, int k, int *first, int *taken, int *pushed) {
    setup(x, n);
    state_t *s = initAndResetChip();
    setNode(s, N_SO, 1); recalcNodeList(s);
    int c = -1, v_after = -1; *first = 99; *taken = 0; *pushed = -1;
    for (int h = 0; h < 2 * 200; h++) {
        if (h0 >= 0 && h == h0 + k) { setNode(s, N_SO, 0); recalcNodeList(s); }
        if (irq && h0 >= 0 && h == h0 - 2) { setNode(s, N_IRQ, 0); recalcNodeList(s); }
        step(s);
        if (!isNodeHigh(s, N_CLK0)) continue;
        unsigned a = readAddressBus(s);
        int sync = isNodeHigh(s, N_SYNC);
        if (sync && a == 0x0210 && c < 0) {
            c = 0;
            if (h0 < 0) { h0 = h; destroyChip(s); return -2; }
        } else if (c >= 0) c++;
        if (c >= 0 && (readP(s) & 0x40) && *first == 99) *first = c;
        if (c >= 0 && !isNodeHigh(s, N_RW) && (a & 0xFF00) == 0x0100) *pushed = (readDataBus(s) >> 6) & 1;
        if (c >= 0 && sync && a == 0x0230) *taken = 1;
        if (c > 0 && sync && (a == 0x0218 || a == 0x0230 || a == 0x0402)) {
            v_after = (readP(s) >> 6) & 1;
            break;
        }
    }
    destroyChip(s);
    return v_after;
}

static void table(const char *name, const unsigned char *b, int n, int dec, int with_irq) {
    int f, t, p;
    decimal = dec; irq = with_irq; h0 = -1;
    trial(b, n, 0, &f, &t, &p);
    printf("X = %s%s%s\n  k  cyc  first  V_after  taken  pushedV\n", name,
           dec ? " (D set)" : "", with_irq ? " (IRQ taken after it)" : "");
    for (int k = -5; k <= 14; k++) {
        int v = trial(b, n, k, &f, &t, &p);
        printf("%3d  %3d  %5d  %7d  %5d  %7d\n", k, (k + 1) >> 1, f, v, t, p);
    }
}

int main(void) {
    struct { const char *name; unsigned char b[3]; int n; } xs[] = {
        {"NOP", {0xEA}, 1}, {"CLV", {0xB8}, 1}, {"BVS +$1E", {0x70, 0x1E}, 2},
        {"BVC +$1E", {0x50, 0x1E}, 2}, {"PHP", {0x08}, 1},
        {"ADC #0", {0x69, 0x00}, 2}, {"SBC #0", {0xE9, 0x00}, 2}, {"USBC #0", {0xEB, 0x00}, 2},
        {"BIT $0300", {0x2C, 0x00, 0x03}, 3}, {"PLP", {0x28}, 1}, {"RTI", {0x40}, 1},
        {"ARR #0", {0x6B, 0x00}, 2}, {"RRA $20", {0x67, 0x20}, 2}, {"ISC $20", {0xE7, 0x20}, 2},
        {"INC $20", {0xE6, 0x20}, 2}, {"BRK", {0x00, 0x00}, 2},
    };
    for (unsigned i = 0; i < sizeof xs / sizeof *xs; i++) table(xs[i].name, xs[i].b, xs[i].n, 0, 0);
    table("ADC #0", (const unsigned char *)"\x69\x00", 2, 1, 0);
    table("SBC #0", (const unsigned char *)"\xE9\x00", 2, 1, 0);
    table("ARR #0", (const unsigned char *)"\x6B\x00", 2, 1, 0);
    table("ADC #0", (const unsigned char *)"\x69\x00", 2, 0, 1);
    return 0;
}

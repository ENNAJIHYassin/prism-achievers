// SPDX-License-Identifier: GPL-3.0-or-later
/* A made-up 32-bit game for the locate tests (tests/data/squad_game.json), with a layout
   invented for these tests:
   static -> A (+0x2c) -> World
   World +0x140 -> LevelInfo (+0x088 level id "M2K7", +0x094 difficulty)
   World +0x148 -> Missions (+0x1b0.. objective flags)
   World +0x154 -> Squad (+0x0a0 -> Stats [+0x2d4 kills], +0x210 recruits, +0x21c bar, +0x224 level)
   World +0x168 -> Player (+0x310 weapon, +0x3a4 max health f32, +0x3a8 health f32)
   Plus a busy heap full of small numbers and pointers.
   Built with -DPC_SHIFT it mimics a build that differs from the notes: the player is linked at
   World +0x174 with every field 0x10 further on, the stats at Squad +0x0ac with fields 0x8 further,
   and the old link slots point at unrelated objects. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static char *alloc(size_t n) { return calloc(1, n); }
#define U32(p, off) (*(uint32_t *)((char *)(p) + (off)))
#define F32(p, off) (*(float *)((char *)(p) + (off)))
#define PTR(p, off) (*(char **)((char *)(p) + (off)))
#ifdef PC_SHIFT
#define PL 0x174
#define PF 0x10
#define SL 0x0ac
#define SF 0x8
#else
#define PL 0x168
#define PF 0
#define SL 0x0a0
#define SF 0
#endif

char *g_engine = (char *)1;  /* in .data, like the game's static */

int main(void) {
    srand(99);
    for (int i = 0; i < 150000; i++) { uint32_t *n = (uint32_t *)alloc(64); for (int k = 0; k < 16; k++) n[k] = rand() % 13; }
    char *A = alloc(0x100), *W = alloc(0x400), *S = alloc(0x400), *P = alloc(0x500);
    char *L = alloc(0x200), *M = alloc(0x300), *T = alloc(0x400);
    g_engine = A; PTR(A, 0x2c) = W;
    PTR(W, 0x140) = L; PTR(W, 0x148) = M; PTR(W, 0x154) = S; PTR(W, PL) = P;
#ifdef PC_SHIFT
    PTR(W, 0x168) = alloc(0x500); PTR(S, 0x0a0) = alloc(0x400); U32(PTR(S, 0x0a0), 0x2d4) = 0xdeadbeef;
    U32(PTR(W, 0x168), 0x3a4) = 0x61f00000; U32(PTR(W, 0x168), 0x3a8) = 0x61f00008;
    U32(L, 0x088) = 0xbbbb797c;
#endif
    #ifndef PC_SHIFT
    memcpy(L + 0x088, "M2K7\0\0", 6);
#endif
    U32(L, 0x094) = 1;
    PTR(S, SL) = T; U32(S, 0x210) = 3; U32(S, 0x21c) = 40; U32(S, 0x224) = 4;
    U32(P, 0x310 + PF) = 4; F32(P, 0x3a4 + PF) = 100.0f; F32(P, 0x3a8 + PF) = 100.0f;
    U32(T, 0x2d4 + SF) = 0;
    printf("ready\n"); fflush(stdout);
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "recruits ", 9)) U32(S, 0x210) = atoi(line + 9);
        else if (!strncmp(line, "leader ", 7)) U32(S, 0x224) = atoi(line + 7);
        else if (!strncmp(line, "hurt ", 5)) F32(P, 0x3a8 + PF) -= (float)atof(line + 5);
        else if (!strncmp(line, "kill", 4)) U32(T, 0x2d4 + SF) += 1;
        else if (!strncmp(line, "flag", 4)) U32(M, 0x1b4) = 1;   /* the objective's flag */
        else if (!strncmp(line, "reload", 6)) {   /* checkpoint reload: squad + player objects are recreated */
            char *S2 = alloc(0x400), *P2 = alloc(0x500); memcpy(S2, S, 0x400); memcpy(P2, P, 0x500);
            F32(P2, 0x3a8 + PF) = F32(P2, 0x3a4 + PF); S = S2; P = P2; PTR(W, 0x154) = S; PTR(W, PL) = P;
        } else if (!strncmp(line, "where", 5)) { printf("%p\n", (void *)(P + 0x3a8 + PF)); fflush(stdout); continue; }
        else if (!strncmp(line, "quit", 4)) break;
        printf("ok\n"); fflush(stdout);
    }
    return 0;
}

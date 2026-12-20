// SPDX-License-Identifier: GPL-3.0-or-later
/* A made-up 32-bit game for the locate tests (tests/data/squad_game.json), laid out like published
   code notes:
   static -> A (+0x5c) -> World
   World +0x1d78 -> LevelInfo (+0x460 level id "C01A", +0x478 difficulty)
   World +0x1d7c -> Missions (+0x8fc.. objective flags)
   World +0x1d90 -> Squad (+0x1d14 -> Stats [+0x90c kills], +0x1fbc recruits, +0x1fc4 bar, +0x1fc8 level)
   World +0x1da0 -> Player (+0x678 weapon, +0x848 max health f32, +0x84c health f32)
   Plus a busy heap full of small numbers and pointers.
   Built with -DPC_SHIFT it mimics a build that differs from the notes: the player is linked at
   World +0x1dac with every field 0x10 further on, the stats at Squad +0x1d20 with fields 0x8 further,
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
#define PL 0x1dac
#define PF 0x10
#define SL 0x1d20
#define SF 0x8
#else
#define PL 0x1da0
#define PF 0
#define SL 0x1d14
#define SF 0
#endif

char *g_engine = (char *)1;  /* in .data, like the game's static */

int main(void) {
    srand(99);
    for (int i = 0; i < 150000; i++) { uint32_t *n = (uint32_t *)alloc(64); for (int k = 0; k < 16; k++) n[k] = rand() % 13; }
    char *A = alloc(0x100), *W = alloc(0x1e00), *S = alloc(0x2000), *P = alloc(0x900);
    char *L = alloc(0x500), *M = alloc(0xa00), *T = alloc(0x930);
    g_engine = A; PTR(A, 0x5c) = W;
    PTR(W, 0x1d78) = L; PTR(W, 0x1d7c) = M; PTR(W, 0x1d90) = S; PTR(W, PL) = P;
#ifdef PC_SHIFT
    PTR(W, 0x1da0) = alloc(0x900); PTR(S, 0x1d14) = alloc(0x930); U32(PTR(S, 0x1d14), 0x90c) = 0xdeadbeef;
    U32(PTR(W, 0x1da0), 0x848) = 0x61f00000; U32(PTR(W, 0x1da0), 0x84c) = 0x61f00008;
    U32(L, 0x460) = 0xbbbb797c;
#endif
    #ifndef PC_SHIFT
    memcpy(L + 0x460, "C03A\0\0", 6);
#endif
    U32(L, 0x478) = 1;
    PTR(S, SL) = T; U32(S, 0x1fbc) = 3; U32(S, 0x1fc4) = 40; U32(S, 0x1fc8) = 4;
    U32(P, 0x678 + PF) = 4; F32(P, 0x848 + PF) = 100.0f; F32(P, 0x84c + PF) = 100.0f;
    U32(T, 0x90c + SF) = 0;
    printf("ready\n"); fflush(stdout);
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "recruits ", 9)) U32(S, 0x1fbc) = atoi(line + 9);
        else if (!strncmp(line, "leader ", 7)) U32(S, 0x1fc8) = atoi(line + 7);
        else if (!strncmp(line, "hurt ", 5)) F32(P, 0x84c + PF) -= (float)atof(line + 5);
        else if (!strncmp(line, "kill", 4)) U32(T, 0x90c + SF) += 1;
        else if (!strncmp(line, "flag", 4)) U32(M, 0x918) = 1;   /* the objective's flag */
        else if (!strncmp(line, "reload", 6)) {   /* checkpoint reload: squad + player objects are recreated */
            char *S2 = alloc(0x2000), *P2 = alloc(0x900); memcpy(S2, S, 0x2000); memcpy(P2, P, 0x900);
            F32(P2, 0x84c + PF) = F32(P2, 0x848 + PF); S = S2; P = P2; PTR(W, 0x1d90) = S; PTR(W, PL) = P;
        } else if (!strncmp(line, "where", 5)) { printf("%p\n", (void *)(P + 0x84c + PF)); fflush(stdout); continue; }
        else if (!strncmp(line, "quit", 4)) break;
        printf("ok\n"); fflush(stdout);
    }
    return 0;
}

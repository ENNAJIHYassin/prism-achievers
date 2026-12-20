// SPDX-License-Identifier: GPL-3.0-or-later
/* Harder stand-in: a 5-pointer chain inside busy, pointer-heavy memory (like a real engine).
   g_root (.data) -> Engine +0x20 -> World +0x8 -> Squad mgr +0x30 -> Player +0x18 -> count +0x8 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

typedef struct Node { struct Node *a, *b, *c, *d; uint32_t v[8]; } Node;   /* noise objects */
typedef struct { uint32_t hp; uint32_t ammo; uint32_t squad; uint32_t kills; } Player;
typedef struct { char pad[0x18]; Player *player; char more[0x40]; } SquadMgr;
typedef struct { char pad[0x30]; SquadMgr *mgr; char more[0x40]; } World;
typedef struct { char pad[0x8]; World *world; char more[0x40]; } Level;
typedef struct { char pad[0x20]; Level *level; char more[0x40]; } Engine;

Engine *g_root = (Engine *)1;
Node *g_noise_roots[64] = {(Node *)1};   /* many statics pointing into the noise graph */

int main(void) {
    srand(1234);
    enum { N = 200000 };
    Node **all = malloc(sizeof(Node *) * N);
    for (int i = 0; i < N; i++) { all[i] = calloc(1, sizeof(Node)); for (int k = 0; k < 8; k++) all[i]->v[k] = rand() % 6; }
    for (int i = 0; i < N; i++) {  /* dense random pointer graph: tons of short fake chains */
        all[i]->a = all[rand() % N]; all[i]->b = all[rand() % N]; all[i]->c = all[rand() % N]; all[i]->d = all[rand() % N];
    }
    for (int i = 0; i < 64; i++) g_noise_roots[i] = all[rand() % N];
    g_root = calloc(1, sizeof(Engine));
    g_root->level = calloc(1, sizeof(Level));
    g_root->level->world = calloc(1, sizeof(World));
    g_root->level->world->mgr = calloc(1, sizeof(SquadMgr));
    g_root->level->world->mgr->player = calloc(1, sizeof(Player));
    Player *p = g_root->level->world->mgr->player;
    p->hp = 100; p->squad = 2;
    /* Put the player right next to noise nodes so plenty of fake paths reach it. */
    for (int i = 0; i < 200; i++) all[rand() % N]->a = (Node *)((char *)p - (rand() % 0x400));
    printf("ready\n"); fflush(stdout);
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "squad ", 6)) g_root->level->world->mgr->player->squad = (uint32_t)atoi(line + 6);
        else if (!strncmp(line, "move", 4)) {   /* area change: player and squad manager move */
            SquadMgr *m = calloc(1, sizeof(SquadMgr)); *m = *g_root->level->world->mgr;
            Player *np = calloc(1, sizeof(Player)); *np = *m->player; m->player = np;
            g_root->level->world->mgr = m;
        } else if (!strncmp(line, "quit", 4)) break;
        printf("ok\n"); fflush(stdout);
    }
    return 0;
}

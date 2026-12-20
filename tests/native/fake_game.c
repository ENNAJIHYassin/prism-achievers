// SPDX-License-Identifier: GPL-3.0-or-later
/* Stand-in for a real game: global pointer -> World (heap) -> Player (heap) -> squad. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

typedef struct { uint32_t hp; uint32_t ammo; uint32_t squad; uint32_t kills; } Player;
typedef struct { char pad[0x10]; Player *player; char more[0x40]; } World;

World *g_world = (World *)1;  /* initialised global: lives in the binary's .data, like a game's statics */

int main(void) {
    /* Allocate some noise so the heap looks busy and small numbers appear everywhere. */
    for (int i = 0; i < 20000; i++) { uint32_t *n = malloc(64); for (int k = 0; k < 16; k++) n[k] = rand() % 4; }
    g_world = calloc(1, sizeof(World));
    g_world->player = calloc(1, sizeof(Player));
    g_world->player->hp = 100; g_world->player->squad = 1;
    printf("ready\n"); fflush(stdout);
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "squad ", 6)) g_world->player->squad = (uint32_t)atoi(line + 6);
        else if (!strncmp(line, "move", 4)) {           /* level load: player struct moves */
            Player *p = calloc(1, sizeof(Player)); *p = *g_world->player; g_world->player = p;
        } else if (!strncmp(line, "quit", 4)) break;
        printf("ok\n"); fflush(stdout);
    }
    return 0;
}

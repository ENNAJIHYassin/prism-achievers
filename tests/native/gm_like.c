// SPDX-License-Identifier: GPL-3.0-or-later
/* Stand-in for a GameMaker 1.4 game (like UNDERTALE.exe) for the tracker's tests.
   - A byte pattern like the runner's room-loading code, with the room variable's address at +7,
     so the tracker's signature scan finds the room number exactly as it does in Undertale.
   - Gold and 8 inventory slots stored like GameMaker values: 16-byte records holding a double.
   Commands on stdin: "room N", "gold N", "item SLOT ID", "load ROOM GOLD" (both at once, as loading a save
   does). Writes the gold/items address to a file. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { double v; int flags; int kind; } RValue;   /* 16 bytes, like GameMaker's */
static int room = 0;
static unsigned char code[] = {0xE8,0x11,0x22,0x33,0x44, 0x8B,0x0D, 0,0,0,0, 0x3B,0xC8,0x75,0x1A,0x6A,0x01,0x68,
                               0x55,0x66,0x77,0x88, 0xE8};

int main(int argc, char **argv) {
    RValue *vars = calloc(16, sizeof(RValue));   /* [0] gold, [1..8] inventory */
    int *p = &room;
    memcpy(code + 7, &p, 4);
    FILE *f = fopen(argv[1], "w"); fprintf(f, "%p\n", (void *)vars); fclose(f);
    printf("ready\n"); fflush(stdout);
    char line[128];
    while (fgets(line, sizeof line, stdin)) {
        if (!strncmp(line, "room ", 5)) room = atoi(line + 5);
        else if (!strncmp(line, "gold ", 5)) vars[0].v = atof(line + 5);
        else if (!strncmp(line, "item ", 5)) { int s, id; sscanf(line + 5, "%d %d", &s, &id); vars[1 + s].v = id; }
        else if (!strncmp(line, "load ", 5)) { int r, g; sscanf(line + 5, "%d %d", &r, &g); room = r; vars[0].v = g; }
        else if (!strncmp(line, "quit", 4)) break;
        printf("ok\n"); fflush(stdout);
    }
    return code[0] == 0;   /* keep the pattern in the binary */
}

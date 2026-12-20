# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds where Fallout 1's variables sit in another build of the .exe, from their addresses in
FALLOUTW.EXE 1.2 (named in Fallout 1 Community Edition): each place the code uses an address is
matched in the other build by its surrounding bytes (other addresses masked).

    python tools/fallout1_xfer.py FALLOUTW.EXE falloutwHR.exe
"""
import re, sys, pefile
A, B = sys.argv[1], sys.argv[2]
pa,pb=pefile.PE(A),pefile.PE(B); da,db=open(A,'rb').read(),open(B,'rb').read()
def code_sec(pe):
    s=[s for s in pe.sections if s.Characteristics & 0x20000000][0]; return s.PointerToRawData, s.PointerToRawData+s.SizeOfRawData
ca=code_sec(pa); cb=code_sec(pb)
def va(pe,off): return pe.get_rva_from_offset(off)+0x400000
def masked(win):
    out=b''; i=0
    while i<len(win):
        if i+4<=len(win):
            v=int.from_bytes(win[i:i+4],'little')
            if 0x401000<=v<0x700000:
                out+=b'....'; i+=4; continue
        out+=re.escape(win[i:i+1]); i+=1
    return out
def transfer(addr, name):
    key=addr.to_bytes(4,'little'); results={}
    for m in re.finditer(re.escape(key), da[ca[0]:ca[1]]):
        off=ca[0]+m.start()
        for before,after in ((12,8),(16,12),(24,16)):
            win=da[off-before:off+4+after]
            pat=masked(win[:before])+b'(....)'+masked(win[before+4:])
            hits=[h for h in re.finditer(pat, db[cb[0]:cb[1]], re.S)]
            if len(hits)==1:
                v=int.from_bytes(hits[0].group(1),'little'); results[v]=results.get(v,0)+1
                break
    print(f"{name:20s} {addr:#x} -> HR {results}")
for a,n in [(0x504fc8,'game_global_vars'),(0x504fcc,'num_gvars'),(0x5078c0,'game_time'),(0x661f1c,'game_difficulty'),(0x661f14,'combat_difficulty'),(0x65f618,'obj_dude'),(0x6302d0,'map_data'),(0x6651fc,'curr_pc_stat'),(0x56bf24,'pc_kill_counts')]:
    transfer(a,n)

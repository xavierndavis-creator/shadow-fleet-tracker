#!/usr/bin/env python3
"""Rebuild data/inland_mask.bin (see scripts/landmask.py). Needs: pip install global-land-mask numpy
Usage: python3 tools/build_inland.py data/inland_mask.bin"""
import numpy as np, zlib, sys
from global_land_mask import globe as g
m=~g._mask  # _mask is True for water; rows lat 90->-90 at 1/120 deg, cols lon -180->180
B=6
R,C=m.shape[0]//B, m.shape[1]//B
allb=m[:R*B,:C*B].reshape(R,B,C,B).all(axis=(1,3))
inl=allb.copy()
for dr in(-1,0,1):
  for dc in(-1,0,1):
    inl&=np.roll(np.roll(allb,dr,0),dc,1)
print(R,C,inl.mean())
bits=np.packbits(inl,axis=None)
open(sys.argv[1],"wb").write(zlib.compress(bits.tobytes(),9))

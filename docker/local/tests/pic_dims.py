"""Read-only: format, width x height and size of picture files, from their headers only (no pixels read, no names printed
beyond the index).   python3 -I pic_dims.py FILE...  """
import struct
import sys


def dims(path):
    with open(path, "rb") as f:
        head = f.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return "png", w, h
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            f.seek(12)
            kind = f.read(4)
            f.seek(20)
            d = f.read(10)
            if kind == b"VP8X":
                return "webp", 1 + int.from_bytes(d[4:7], "little"), 1 + int.from_bytes(d[7:10], "little")
            if kind == b"VP8 ":
                return "webp", struct.unpack("<H", d[6:8])[0] & 0x3FFF, struct.unpack("<H", d[8:10])[0] & 0x3FFF
            return "webp", 0, 0
        if head[:2] == b"\xff\xd8":
            f.seek(2)
            while True:
                m = f.read(2)
                if len(m) < 2 or m[0] != 0xFF:
                    return "jpeg", 0, 0
                if m[1] in (0xC0, 0xC1, 0xC2):
                    f.read(3)
                    h, w = struct.unpack(">HH", f.read(4))
                    return "jpeg", w, h
                (n,) = struct.unpack(">H", f.read(2))
                f.seek(n - 2, 1)
    return "other", 0, 0


import os
for i, p in enumerate(sys.argv[1:]):
    kind, w, h = dims(p)
    print(f"picture {i}: {kind} {w}x{h}, {os.path.getsize(p) / 1048576:.1f} MB")

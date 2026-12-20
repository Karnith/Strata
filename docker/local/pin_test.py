"""LOCAL ADDITION (not upstream). How much RAM the NVIDIA driver lets a container pin under Podman on WSL2, and how fast the
card copies from pinned and from normal RAM. Strata's setup never turns KV streaming on under WSL (docs/DETAILS.md: "The
NVIDIA driver pins only about 1 GB there"); NVIDIA's CUDA on WSL guide lists pinned system memory as limited, with no
number. This measures the number on this PC and driver. Run it with nothing else on the card:

    podman run --rm --device nvidia.com/gpu=all --ulimit memlock=-1:-1 -e CUDA_VISIBLE_DEVICES=0 -e CUDA_DEVICE_ORDER=PCI_BUS_ID \
      -v D:/Strata/docker/local:/t:ro --entrypoint /opt/strata/terminal/python/bin/python3 \
      localhost/strata-qwen4-main:0.2.35-fork-e2 -I /t/pin_test.py [CAP_GIB]

It uses the driver API (libcuda) through ctypes, so it needs nothing the image lacks. It pins 1 GiB blocks one after
another, both ways the engine can (cuMemHostAlloc, and cuMemHostRegister on memory it allocated, the way the engine pins
its KV copy on WSL2), up to CAP_GIB (default 16, and never closer than 8 GiB to the RAM that is free), then frees all.
"""
import ctypes
import mmap
import os
import platform
import resource
import sys
import time

GIB = 1 << 30
cap_gib = int(sys.argv[1]) if len(sys.argv) > 1 else 16


def meminfo():
    out = {}
    for line in open("/proc/meminfo"):
        k, v = line.split(":", 1)
        out[k] = int(v.split()[0]) * 1024
    return out


cuda = None
for name in ("libcuda.so.1", "/usr/lib/wsl/lib/libcuda.so.1", "/usr/lib/x86_64-linux-gnu/libcuda.so.1"):
    try:
        cuda = ctypes.CDLL(name)
        break
    except OSError:
        continue
if cuda is None:
    sys.exit("no libcuda.so.1 in the container: was it started with --device nvidia.com/gpu=all?")

vp, sz = ctypes.c_void_p, ctypes.c_size_t
cuda.cuMemHostAlloc.argtypes = [ctypes.POINTER(vp), sz, ctypes.c_uint]
cuda.cuMemFreeHost.argtypes = [vp]
cuda.cuMemHostRegister_v2.argtypes = [vp, sz, ctypes.c_uint]
cuda.cuMemHostUnregister.argtypes = [vp]
cuda.cuMemAlloc_v2.argtypes = [ctypes.POINTER(ctypes.c_uint64), sz]
cuda.cuMemFree_v2.argtypes = [ctypes.c_uint64]
cuda.cuMemcpyHtoD_v2.argtypes = [ctypes.c_uint64, vp, sz]
cuda.cuGetErrorName.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]


def err(r):
    s = ctypes.c_char_p()
    cuda.cuGetErrorName(r, ctypes.byref(s))
    return (s.value or b"?").decode()


def check(r, what):
    if r != 0:
        sys.exit(f"{what}: {err(r)} ({r})")


check(cuda.cuInit(0), "cuInit")
dev, ctx = ctypes.c_int(), vp()
check(cuda.cuDeviceGet(ctypes.byref(dev), 0), "cuDeviceGet")
name = ctypes.create_string_buffer(128)
cuda.cuDeviceGetName(name, 128, dev)
ver = ctypes.c_int()
cuda.cuDriverGetVersion(ctypes.byref(ver))
check(cuda.cuDevicePrimaryCtxRetain(ctypes.byref(ctx), dev), "cuDevicePrimaryCtxRetain")
check(cuda.cuCtxSetCurrent(ctx), "cuCtxSetCurrent")
mi = meminfo()
cap = min(cap_gib, max(0, (mi["MemAvailable"] - 8 * GIB) // GIB))
soft, hard = resource.getrlimit(resource.RLIMIT_MEMLOCK)
print(f"card {name.value.decode()}, driver API {ver.value // 1000}.{ver.value % 1000 // 10}, kernel {platform.uname().release}")
print(f"RAM {mi['MemTotal'] / GIB:.1f} GiB, free {mi['MemAvailable'] / GIB:.1f} GiB; memlock limit "
      f"{'unlimited' if soft == resource.RLIM_INFINITY else soft}; blocks up to {cap} GiB", flush=True)

# ---- copy speed: 256 MiB to the card, 8 times, from normal RAM and from pinned RAM
CHUNK = 256 << 20
dptr = ctypes.c_uint64()
check(cuda.cuMemAlloc_v2(ctypes.byref(dptr), CHUNK), "cuMemAlloc")


def copy_speed(addr):
    cuda.cuMemcpyHtoD_v2(dptr.value, addr, CHUNK)                  # once to warm up
    t0 = time.perf_counter()
    for _ in range(8):
        r = cuda.cuMemcpyHtoD_v2(dptr.value, addr, CHUNK)
        if r:
            return f"failed: {err(r)}"
    cuda.cuCtxSynchronize()
    return f"{8 * CHUNK / (time.perf_counter() - t0) / 1e9:5.1f} GB/s"


normal = mmap.mmap(-1, CHUNK)
na = ctypes.addressof(ctypes.c_char.from_buffer(normal))
ctypes.memset(na, 1, CHUNK)
print(f"copy to the card from normal RAM:  {copy_speed(na)}", flush=True)
p = vp()
r = cuda.cuMemHostAlloc(ctypes.byref(p), CHUNK, 0)
if r == 0:
    ctypes.memset(p, 1, CHUNK)
    print(f"copy to the card from pinned RAM:  {copy_speed(p)}", flush=True)
    cuda.cuMemFreeHost(p)
else:
    print(f"copy from pinned RAM: cuMemHostAlloc of 256 MiB failed: {err(r)}", flush=True)

# ---- how much can be pinned: 1 GiB blocks until one fails or the cap
for way in ("cuMemHostAlloc", "cuMemHostRegister"):
    held, maps, t_all = [], [], time.perf_counter()
    why = f"stopped at the cap ({cap} GiB)"
    for i in range(cap):
        t0 = time.perf_counter()
        if way == "cuMemHostAlloc":
            p = vp()
            r = cuda.cuMemHostAlloc(ctypes.byref(p), GIB, 0)
            if r == 0:
                ctypes.memset(p, 1, GIB)
                held.append(p)
        else:
            m = mmap.mmap(-1, GIB)
            a = ctypes.addressof(ctypes.c_char.from_buffer(m))
            ctypes.memset(a, 1, GIB)
            r = cuda.cuMemHostRegister_v2(a, GIB, 0)
            if r == 0:
                held.append(vp(a))
                maps.append(m)
        if r != 0:
            why = f"block {i + 1} failed: {err(r)}"
            break
        if i == 0 or (i + 1) % 4 == 0:
            print(f"  {way}: {i + 1} GiB pinned ({time.perf_counter() - t0:.2f} s for the last GiB)", flush=True)
    if held:
        print(f"{way}: {len(held)} GiB pinned in {time.perf_counter() - t_all:.1f} s; {why}; copy from the last block: "
              f"{copy_speed(held[-1])}", flush=True)
    else:
        print(f"{way}: nothing pinned; {why}", flush=True)
    for q in held:
        (cuda.cuMemFreeHost if way == "cuMemHostAlloc" else cuda.cuMemHostUnregister)(q)
    held.clear()
    maps.clear()          # the mmaps stay exported to ctypes until the process ends; they are freed then
print("done", flush=True)
os._exit(0)

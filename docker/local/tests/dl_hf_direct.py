"""Downloads files from Hugging Face into a folder without filling the VM's page cache (2026-12-31, the user: "be mindful
of ram").  Each file is fetched in 2 GiB byte ranges (a failed range is fetched again, up to 5 times); every 256 MiB
written is synced and dropped from the cache (posix_fadvise DONTNEED), and the SHA-256 check reads the same way.  Only
when size and SHA-256 match is <name>.part renamed to <name>.  Progress marks (<name>.part.done-N, tiny) sit next to the
.part file, so a new run resumes at the first range not yet written; they are removed when the file is complete.
Run inside a short-lived helper container that mounts the target volume writable (started with the Windows podman client),
with the image's own Python (/opt/strata/terminal/python/bin/python3.12 in Strata's image):
    python3 -I dl_hf_direct.py DEST_DIR REPO REVISION NAME:SIZE:SHA256 [NAME:SIZE:SHA256 ...]
Prints times, byte counts and checksums only.
"""
import hashlib
import os
import ssl
import sys
import time
import urllib.request

CHUNK = 2 * 1024 ** 3
BLOCK = 4 * 1024 ** 2
FLUSH = 256 * 1024 ** 2


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def context():
    try:
        import certifi                                   # noqa: F401  (Strata's Python may carry it)
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


CTX = context()


def fetch_range(url, fd, start, end):
    """Writes bytes start..end (inclusive) of url at the same offsets of fd; returns how many were written."""
    req = urllib.request.Request(url, headers={"Range": f"bytes={start}-{end}", "User-Agent": "model-downloader/1.0"})
    done, since = 0, 0
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        if r.status != 206:
            raise OSError(f"HTTP {r.status}, not a range answer")
        cr = r.headers.get("Content-Range", "")
        if not cr.startswith(f"bytes {start}-"):
            raise OSError(f"Content-Range {cr!r}")
        while True:
            buf = r.read(BLOCK)
            if not buf:
                break
            os.pwrite(fd, buf, start + done)
            done += len(buf)
            since += len(buf)
            if since >= FLUSH:
                os.fdatasync(fd)
                os.posix_fadvise(fd, start + done - since, since, os.POSIX_FADV_DONTNEED)
                since = 0
    os.fdatasync(fd)
    os.posix_fadvise(fd, start, done, os.POSIX_FADV_DONTNEED)
    return done


def sha256_of(path):
    h = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY)
    try:
        off = 0
        while True:
            buf = os.pread(fd, BLOCK, off)
            if not buf:
                break
            h.update(buf)
            off += len(buf)
            if off % FLUSH == 0:
                os.posix_fadvise(fd, off - FLUSH, FLUSH, os.POSIX_FADV_DONTNEED)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(fd)
    return h.hexdigest()


def one(dest_dir, repo, rev, name, size, sha):
    dest = os.path.join(dest_dir, name)
    part = dest + ".part"
    if os.path.exists(dest):
        log(f"{name}: already there")
        return True
    url = f"https://huggingface.co/{repo}/resolve/{rev}/{name}"
    n = (size + CHUNK - 1) // CHUNK
    log(f"{name}: {size} bytes in {n} ranges")
    fd = os.open(part, os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        for i in range(n):
            mark = f"{part}.done-{i}"
            if os.path.exists(mark):
                continue
            start = i * CHUNK
            end = min(size, start + CHUNK) - 1
            want = end - start + 1
            t0 = time.monotonic()
            for attempt in range(1, 6):
                try:
                    got = fetch_range(url, fd, start, end)
                except Exception as e:                    # a network error: fetch the range again
                    got, err = 0, f"{type(e).__name__}: {str(e)[:120]}"
                else:
                    err = ""
                if got == want:
                    break
                log(f"{name} range {i + 1}/{n}: {got} of {want} bytes ({err}), try {attempt} failed")
                time.sleep(10)
            else:
                log(f"{name}: range {i + 1} failed 5 times, stopping")
                return False
            open(mark, "w").close()
            dt = time.monotonic() - t0
            log(f"{name}: range {i + 1}/{n} done, {want / dt / 1e6:.0f} MB/s")
    finally:
        os.close(fd)
    have = os.path.getsize(part)
    if have != size:
        log(f"{name}: size {have}, want {size}")
        return False
    log(f"{name}: checking SHA-256")
    got = sha256_of(part)
    if got != sha:
        log(f"{name}: SHA-256 {got} does not match {sha}; left as .part")
        return False
    os.replace(part, dest)
    for i in range(n):
        try:
            os.remove(f"{part}.done-{i}")
        except FileNotFoundError:
            pass
    log(f"{name}: OK, SHA-256 {sha}")
    return True


def main():
    dest_dir, repo, rev = sys.argv[1:4]
    ok = True
    for spec in sys.argv[4:]:
        name, size, sha = spec.split(":")
        if not one(dest_dir, repo, rev, name, int(size), sha):
            ok = False
            break
    log(f"finished, {'all OK' if ok else 'FAILED'}")
    sys.exit(0 if ok else 1)


main()

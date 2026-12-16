#!/usr/bin/env python3
"""Divisor sum sprint: sigma(X) for X < 2^62, N <= 128.

Protocol (program/v1): read the single <id>.in file in /input,
write /output/<id>.out with one sigma value per line.
"""
import os
import sys
import random
from math import gcd, isqrt

def _small_primes(limit=200):
    sieve = bytearray(b"\x01") * limit
    sieve[0:2] = b"\x00\x00"
    for i in range(2, isqrt(limit) + 1):
        if sieve[i]:
            sieve[i*i:limit:i] = b"\x00" * ((limit - 1 - i*i) // i + 1)
    return [i for i in range(limit) if sieve[i]]

SMALL_PRIMES = _small_primes(200)
_MR_BASES = (2, 325, 9375, 28178, 450775, 9780504, 1795265022)

def is_prime(n):
    if n < 2:
        return False
    for p in SMALL_PRIMES:
        if p * p > n:
            return True
        if n % p == 0:
            return n == p
    d = n - 1
    s = 0
    while d & 1 == 0:
        d >>= 1
        s += 1
    for a in _MR_BASES:
        a %= n
        if a == 0:
            continue
        x = pow(a, d, n)
        if x == 1 or x == n - 1:
            continue
        for _ in range(s - 1):
            x = (x * x) % n
            if x == n - 1:
                break
        else:
            return False
    return True

def _pollard_brent(n, rng):
    if n % 2 == 0:
        return 2
    if n % 3 == 0:
        return 3
    while True:
        y = rng.randrange(1, n)
        c = rng.randrange(1, n)
        m = 128
        g = r = q = 1
        x = ys = 0
        while g == 1:
            x = y
            for _ in range(r):
                y = (y * y + c) % n
            k = 0
            while k < r and g == 1:
                ys = y
                for _ in range(min(m, r - k)):
                    y = (y * y + c) % n
                    q = q * abs(x - y) % n
                g = gcd(q, n)
                k += m
            r <<= 1
        if g == n:
            while True:
                ys = (ys * ys + c) % n
                g = gcd(abs(x - ys), n)
                if g > 1:
                    break
        if g != n:
            return g

def _factor_into(n, out):
    if n == 1:
        return
    if is_prime(n):
        out.append(n)
        return
    r = isqrt(n)
    if r * r == n:
        _factor_into(r, out)
        _factor_into(r, out)
        return
    rng = random.Random(n ^ 0x9E3779B97F4A7C15)
    d = _pollard_brent(n, rng)
    _factor_into(d, out)
    _factor_into(n // d, out)

def sigma(n):
    if n <= 1:
        return 1 if n == 1 else 0
    factors = {}
    x = n
    for p in SMALL_PRIMES:
        if p * p > x:
            break
        if x % p == 0:
            e = 0
            while x % p == 0:
                x //= p
                e += 1
            factors[p] = e
        if x == 1:
            break
    if x > 1:
        rest = []
        _factor_into(x, rest)
        for p in rest:
            factors[p] = factors.get(p, 0) + 1
    result = 1
    for p, e in factors.items():
        result *= (pow(p, e + 1) - 1) // (p - 1)
    return result

def _compute_unique_parallel(uniq):
    """Fork up to 4 workers over pipes; return dict or None on failure."""
    if not hasattr(os, "fork"):
        return None
    workers = min(4, len(uniq))
    chunks = [uniq[i::workers] for i in range(workers)]
    pipes = []
    pids = []
    try:
        for chunk in chunks:
            rfd, wfd = os.pipe()
            pid = os.fork()
            if pid == 0:  # child
                try:
                    os.close(rfd)
                    payload = "\n".join(str(sigma(v)) for v in chunk).encode()
                    view = memoryview(payload)
                    while view:
                        view = view[os.write(wfd, view):]
                except BaseException:
                    os._exit(1)
                os._exit(0)
            os.close(wfd)
            pipes.append(rfd)
            pids.append(pid)
        result = {}
        for chunk, rfd in zip(chunks, pipes):
            buf = b""
            while True:
                block = os.read(rfd, 65536)
                if not block:
                    break
                buf += block
            os.close(rfd)
            vals = buf.split()
            if len(vals) != len(chunk):
                raise RuntimeError("short worker output")
            for v, s in zip(chunk, vals):
                result[v] = int(s)
        for pid in pids:
            _, status = os.waitpid(pid, 0)
            if status != 0:
                raise RuntimeError("worker failed")
        return result
    except BaseException:
        for rfd in pipes:
            try:
                os.close(rfd)
            except OSError:
                pass
        for pid in pids:
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
        return None

def _compute_all(values):
    uniq = list(dict.fromkeys(values))  # cache duplicates
    hard = [v for v in uniq if v > (1 << 40)]
    cache = None
    if len(hard) >= 16:
        cache = _compute_unique_parallel(uniq)
    if cache is None:  # single-process path / fallback
        cache = {v: sigma(v) for v in uniq}
    return [cache[v] for v in values]

def main():
    in_dir, out_dir = "/input", "/output"
    try:
        names = [f for f in os.listdir(in_dir) if f.endswith(".in")]
    except OSError:
        names = []
    if not names:
        data = sys.stdin.buffer.read().split()
        if not data:
            return
        n = int(data[0])
        values = [int(t) for t in data[1:1 + n]]
        sys.stdout.write("".join(str(s) + "\n" for s in _compute_all(values)))
        return
    name = sorted(names)[0]
    with open(os.path.join(in_dir, name), "rb") as fh:
        data = fh.read().split()
    values = [int(t) for t in data[1:1 + int(data[0])]] if data else []
    results = _compute_all(values)
    os.makedirs(out_dir, exist_ok=True)
    out_name = name[:-3] + ".out"
    with open(os.path.join(out_dir, out_name), "w") as fh:
        fh.write("".join(str(s) + "\n" for s in results))

if __name__ == "__main__":
    main()

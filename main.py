#!/usr/bin/env python3
"""Divisor Sum Sprint: sigma(X) for up to 128 values of X below 2^62.

program/v1 protocol: read the single file in /input (<id>.in), write one
sigma value per line to /output/<id>.out. Standard library only.

Method, per number: strip small prime factors, deterministic Miller-Rabin
for 64-bit integers (Sinclair's base set), a perfect-square shortcut, and
Brent's Pollard rho with a per-number seeded RNG (so both graded runs are
byte-identical, and the polynomial/start differ from the classic x^2+1
from 2 that some inputs are built to defeat). Results are cached, so
repeated inputs cost nothing.

Worst case (many balanced semiprimes) is split across up to 4 forked
workers over plain pipes when at least 16 hard values are present and more
than one CPU is available; total CPU work is unchanged, and any fork/pipe
failure falls back to the single-process path for the affected values.
"""
import os
from math import gcd, isqrt
from random import Random

SMALL_PRIMES = (
    2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61,
    67, 71, 73, 79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131, 137,
    139, 149, 151, 157, 163, 167, 173, 179, 181, 191, 193, 197, 199,
)
# Deterministic for every n < 2^64.
MR_BASES = (2, 325, 9375, 28178, 450775, 9780504, 1795265022)


def is_prime(n):
    if n < 2:
        return False
    for p in SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d = n - 1
    s = 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for a in MR_BASES:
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


def pollard_brent(n, rng):
    """Return a nontrivial factor of composite n."""
    if n % 2 == 0:
        return 2
    while True:
        y = rng.randrange(1, n)
        c = rng.randrange(1, n)
        m = 128
        g = 1
        r = 1
        q = 1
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
            # Batch overshot: replay the last block one step at a time.
            g = 1
            while g == 1:
                ys = (ys * ys + c) % n
                g = gcd(abs(x - ys), n)
        if g != n:
            return g
        # Degenerate polynomial for this n; draw a fresh one and retry.


def factor_into(n, rng, out):
    if n == 1:
        return
    if is_prime(n):
        out[n] = out.get(n, 0) + 1
        return
    root = isqrt(n)
    if root * root == n:
        sub = {}
        factor_into(root, rng, sub)
        for p, e in sub.items():
            out[p] = out.get(p, 0) + 2 * e
        return
    d = pollard_brent(n, rng)
    factor_into(d, rng, out)
    factor_into(n // d, rng, out)


def sigma(x):
    factors = {}
    n = x
    for p in SMALL_PRIMES:
        if p * p > n:
            break
        while n % p == 0:
            factors[p] = factors.get(p, 0) + 1
            n //= p
    if n > 1:
        factor_into(n, Random(x ^ 0x5DEECE66D), factors)
    total = 1
    for p, e in factors.items():
        total *= (pow(p, e + 1) - 1) // (p - 1)
    return total


def is_hard(x):
    """True when x needs Pollard rho on a large composite remainder."""
    n = x
    for p in SMALL_PRIMES:
        if p * p > n:
            return False
        while n % p == 0:
            n //= p
    if n <= 1 or is_prime(n):
        return False
    root = isqrt(n)
    return root * root != n


def compute_all(values):
    """sigma() for each unique value, in input order of first appearance."""
    uniq = list(dict.fromkeys(values))
    result = {}
    hard = [x for x in uniq if is_hard(x)]
    workers = 1
    if len(hard) >= 16 and hasattr(os, "fork"):
        try:
            workers = min(4, len(os.sched_getaffinity(0)), len(hard) // 8)
        except (AttributeError, OSError):
            workers = 1
    if workers > 1:
        # Round-robin over descending values balances uneven rho times.
        chunks = [[] for _ in range(workers)]
        for i, x in enumerate(sorted(hard, reverse=True)):
            chunks[i % workers].append(x)
        pipes = []
        pids = []
        try:
            for chunk in chunks:
                read_fd, write_fd = os.pipe()
                pid = os.fork()
                if pid == 0:  # child: compute, report, exit; never return
                    try:
                        os.close(read_fd)
                        for old_read, _ in pipes:
                            os.close(old_read)
                        payload = "".join(
                            "%d %d\n" % (x, sigma(x)) for x in chunk
                        ).encode()
                        while payload:
                            sent = os.write(write_fd, payload)
                            payload = payload[sent:]
                    finally:
                        os._exit(0)
                os.close(write_fd)
                pipes.append((read_fd, chunk))
                pids.append(pid)
        except OSError:
            pass  # chunks not forked are computed below in-process
        # Easy values overlap with the workers.
        for x in uniq:
            if x not in hard:
                result[x] = sigma(x)
        for read_fd, chunk in pipes:
            data = b""
            try:
                while True:
                    block = os.read(read_fd, 65536)
                    if not block:
                        break
                    data += block
            except OSError:
                data = b""
            finally:
                os.close(read_fd)
            for line in data.splitlines():
                x, value = line.split()
                result[int(x)] = int(value)
        for pid in pids:
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
    for x in uniq:  # single-process path and any fallback remainder
        if x not in result:
            result[x] = sigma(x)
    return [result[x] for x in values]


def main():
    name = os.listdir("/input")[0]
    data = open("/input/" + name, "rb").read().split()
    count = int(data[0])
    values = [int(token) for token in data[1:1 + count]]
    lines = [str(value) for value in compute_all(values)]
    os.makedirs("/output", exist_ok=True)
    with open("/output/" + name[:-3] + ".out", "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()

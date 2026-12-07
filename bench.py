import argparse
import array
import json
import math
import os
import platform
import random
import sys
import threading
import time

import numpy as np

from pq import InvariantError, PriorityQueue, make_lock

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results", "lab5")

N = 3
CAPACITY = 64
P_MAX = 1000
DURATION = 10.0
WARMUP = 1.0
RUNS = 3
DEFAULT_POLICY = "writer"

HIST_EDGES = [round(10 ** (2 + i / 20)) for i in range(121)]


def n_writers(n):
    return (n + 1) // 2


def n_readers(n):
    return n // 2


def save(name, data):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    return path


def percentile(sorted_vals, q):
    if not len(sorted_vals):
        return None
    k = max(1, math.ceil(q * len(sorted_vals)))
    return int(sorted_vals[k - 1])


def histogram(sorted_vals):
    pos = np.searchsorted(sorted_vals, np.array(HIST_EDGES, dtype=np.int64), side="left")
    counts = np.diff(pos).tolist()
    return {"edges_ns": HIST_EDGES, "counts": [int(c) for c in counts], "under": int(pos[0]),
            "over": int(len(sorted_vals) - pos[-1])}


class ThreadStats:
    def __init__(self, tid, role):
        self.tid = tid
        self.role = role
        self.ops = 0
        self.wait_sum = 0
        self.wait_max = 0
        self.hold_sum = 0
        self.durs = array.array("q")
        self.popped = array.array("q")
        self.pushed = 0
        self.kinds = {}
        self.error = None


def writer_loop(q, st, rnd_seed, barrier, bounds):
    pc = time.perf_counter_ns
    rnd = random.Random(rnd_seed).randrange
    durs_append = st.durs.append
    popped_append = st.popped.append
    base = st.tid << 32
    seq = 0
    ops = wait_sum = wait_max = hold_sum = 0
    barrier.wait()
    t_start, t_end = bounds
    try:
        while True:
            p = rnd(P_MAX)
            x = base | seq
            t_call = pc()
            if t_call >= t_end:
                break
            t_acq, t_rel = q.push(p, x)
            t_ret = pc()
            seq += 1
            if t_call >= t_start:
                durs_append(t_ret - t_call)
                w = t_acq - t_call
                wait_sum += w
                if w > wait_max:
                    wait_max = w
                hold_sum += t_rel - t_acq
                ops += 1
            t_call = pc()
            x2, t_acq, t_rel = q.pop()
            t_ret = pc()
            popped_append(x2)
            if t_start <= t_call < t_end:
                durs_append(t_ret - t_call)
                w = t_acq - t_call
                wait_sum += w
                if w > wait_max:
                    wait_max = w
                hold_sum += t_rel - t_acq
                ops += 1
    except Exception as exc:
        st.error = f"{type(exc).__name__}: {exc}"
    st.pushed = seq
    st.ops, st.wait_sum, st.wait_max, st.hold_sum = ops, wait_sum, wait_max, hold_sum


def reader_loop(q, st, rnd_seed, barrier, bounds):
    pc = time.perf_counter_ns
    durs_append = st.durs.append
    peek = q.peek_max
    size = q.size
    ops = wait_sum = wait_max = hold_sum = 0
    k = 0
    barrier.wait()
    t_start, t_end = bounds
    try:
        while True:
            t_call = pc()
            if t_call >= t_end:
                break
            if k & 1:
                _, t_acq, t_rel = size()
            else:
                _, t_acq, t_rel = peek()
            t_ret = pc()
            k += 1
            if t_call >= t_start:
                durs_append(t_ret - t_call)
                w = t_acq - t_call
                wait_sum += w
                if w > wait_max:
                    wait_max = w
                hold_sum += t_rel - t_acq
                ops += 1
    except Exception as exc:
        st.error = f"{type(exc).__name__}: {exc}"
    st.ops, st.wait_sum, st.wait_max, st.hold_sum = ops, wait_sum, wait_max, hold_sum


def check_invariants(q, stats):
    res = {}
    items = q.items()
    res["size_in_range"] = 0 <= len(items) <= q.capacity
    res["heap_order"] = q.verify()
    pk, _, _ = q.peek_max()
    res["peek_max_is_max"] = (pk is None and not items) or (pk is not None and pk[0] == max(p for p, _ in items))
    popped = array.array("q")
    expected_total = 0
    for st in stats:
        if st.role == "write":
            popped.extend(st.popped)
            expected_total += st.pushed
    taken = list(popped) + [x for _, x in items]
    uniq = set(taken)
    expected = set()
    for st in stats:
        if st.role == "write":
            base = st.tid << 32
            expected.update(base | s for s in range(st.pushed))
    res["pushed_total"] = expected_total
    res["popped_total"] = len(popped)
    res["left_in_queue"] = len(items)
    res["each_popped_once"] = len(taken) == len(uniq) == expected_total and uniq == expected
    res["no_thread_errors"] = all(st.error is None for st in stats)
    res["ok"] = all(v for k, v in res.items() if isinstance(v, bool))
    return res


def role_summary(stats, role, duration):
    sts = [s for s in stats if role == "all" or s.role == role]
    if not sts:
        return None
    vals = np.sort(np.concatenate([np.frombuffer(s.durs, dtype=np.int64) for s in sts]))
    ops = [s.ops for s in sts]
    total = sum(ops)
    mu = total / len(ops)
    sigma = math.sqrt(sum((c - mu) ** 2 for c in ops) / len(ops))
    wait_sum = sum(s.wait_sum for s in sts)
    hold_sum = sum(s.hold_sum for s in sts)
    return {
        "threads": len(sts),
        "ops": total,
        "X": total / duration,
        "x_per_thread": total / duration / len(sts),
        "p50_ns": percentile(vals, 0.5),
        "p90_ns": percentile(vals, 0.9),
        "p99_ns": percentile(vals, 0.99),
        "p999_ns": percentile(vals, 0.999),
        "max_ns": int(vals[-1]) if len(vals) else None,
        "mean_ns": float(vals.mean()) if len(vals) else None,
        "wait_sum_ns": wait_sum,
        "wait_max_ns": max(s.wait_max for s in sts),
        "w": wait_sum / (len(sts) * duration * 1e9),
        "hold_sum_ns": hold_sum,
        "hold_mean_ns": hold_sum / total if total else None,
        "mu": mu,
        "sigma": sigma,
        "cv": sigma / mu if mu else None,
        "hist": histogram(vals),
    }


def run_pool(sync, policy, n, duration, warmup, seed, check=False):
    lock = make_lock(sync, policy)
    q = PriorityQueue(CAPACITY, lock, check=check)
    stats = [ThreadStats(i, "write" if i % 2 == 1 else "read") for i in range(1, n + 1)]
    bounds = [0, 0]
    barrier = threading.Barrier(n + 1)
    threads = []
    for st in stats:
        target = writer_loop if st.role == "write" else reader_loop
        t = threading.Thread(target=target, args=(q, st, seed * 1000 + st.tid, barrier, bounds),
                             name=f"t{st.tid}-{st.role}")
        threads.append(t)
        t.start()
    t0 = time.perf_counter_ns()
    bounds[0] = t0 + int(warmup * 1e9)
    bounds[1] = bounds[0] + int(duration * 1e9)
    barrier.wait()
    for t in threads:
        t.join()
    inv = check_invariants(q, stats)
    write = role_summary(stats, "write", duration)
    read = role_summary(stats, "read", duration)
    total = role_summary(stats, "all", duration)
    X = (write["X"] if write else 0) + (read["X"] if read else 0)
    out = {
        "mode": "check" if check else "run", "sync": sync, "policy": policy if sync == "rw" else None,
        "n": n, "n_w": n_writers(n), "n_r": n_readers(n), "capacity": CAPACITY, "p_max": P_MAX,
        "duration_s": duration, "warmup_s": warmup, "seed": seed,
        "threads": [{"id": s.tid, "role": s.role, "ops": s.ops, "wait_sum_ns": s.wait_sum,
                     "wait_max_ns": s.wait_max, "hold_sum_ns": s.hold_sum, "error": s.error} for s in stats],
        "write": write, "read": read, "all": total, "X": X,
        "lock_busy": total["hold_sum_ns"] / (duration * 1e9),
        "phi_w": write["X"] / X if X and write else None, "phi_r": read["X"] / X if X and read else None,
        "invariants": inv,
    }
    return out


def run_single(sync, policy, n, duration, warmup, seed):
    lock = make_lock(sync, policy)
    q = PriorityQueue(CAPACITY, lock)
    nw, nr = n_writers(n), n_readers(n)
    pattern = []
    for i in range(max(nw, nr)):
        if i < nw:
            pattern.append("w")
        if i < nr:
            pattern.append("r")
    pc = time.perf_counter_ns
    rnd = random.Random(seed).randrange
    t0 = pc()
    t_start = t0 + int(warmup * 1e9)
    t_end = t_start + int(duration * 1e9)
    cnt = {"w": 0, "r": 0}
    hold = {"w": 0, "r": 0}
    seq = 0
    k = 0
    pending = False
    popped = 0
    while True:
        for kind in pattern:
            t_call = pc()
            if t_call >= t_end and not pending:
                break
            if kind == "w":
                if not pending:
                    t_acq, t_rel = q.push(rnd(P_MAX), seq)
                    seq += 1
                    pending = True
                else:
                    _, t_acq, t_rel = q.pop()
                    popped += 1
                    pending = False
            else:
                if k & 1:
                    _, t_acq, t_rel = q.size()
                else:
                    _, t_acq, t_rel = q.peek_max()
                k += 1
            if t_start <= t_call < t_end:
                cnt[kind] += 1
                hold[kind] += t_rel - t_acq
        else:
            continue
        break
    total = cnt["w"] + cnt["r"]
    return {
        "mode": "x1", "sync": sync, "policy": policy if sync == "rw" else None, "n": n,
        "pattern": "".join(pattern), "duration_s": duration, "warmup_s": warmup, "seed": seed,
        "ops_write": cnt["w"], "ops_read": cnt["r"], "X1": total / duration,
        "t_cs_w_ns": hold["w"] / cnt["w"] if cnt["w"] else None,
        "t_cs_r_ns": hold["r"] / cnt["r"] if cnt["r"] else None,
        "pushed": seq, "popped": popped, "left_in_queue": q.size()[0],
    }


def timer_overhead():
    pc = time.perf_counter_ns
    best = None
    for _ in range(5):
        t0 = pc()
        for _ in range(200000):
            pc()
        d = (pc() - t0) / 200000
        best = d if best is None else min(best, d)
    res = time.get_clock_info("perf_counter")
    return best, res.resolution


def cmd_info(a):
    ov, resol = timer_overhead()
    gil = getattr(sys, "_is_gil_enabled", None)
    info = {
        "python": sys.version.split()[0], "implementation": platform.python_implementation(),
        "build": sys.version, "gil_enabled": gil() if gil else True,
        "os": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
        "logical_cpus": os.cpu_count(), "switch_interval_s": sys.getswitchinterval(),
        "perf_counter_resolution_s": resol, "perf_counter_ns_call_ns": round(ov, 1),
        "n": a.threads, "n_w": n_writers(a.threads), "n_r": n_readers(a.threads), "capacity": CAPACITY,
    }
    save("info.json", info)
    for k, v in info.items():
        print(f"{k}: {v}")


def fmt_us(ns):
    return "-" if ns is None else f"{ns / 1000:.2f}"


def print_run(r, path):
    print(f"\n[{r['mode']}] sync={r['sync']}" + (f" policy={r['policy']}" if r['policy'] else "") +
          f" n={r['n']} D={r['duration_s']} c  ->  {os.path.relpath(path, ROOT)}")
    for t in r["threads"]:
        print(f"  потік {t['id']} ({'запис' if t['role'] == 'write' else 'читання'}): {t['ops']} операцій"
              + (f", помилка {t['error']}" if t["error"] else ""))
    for role, name in (("write", "запис"), ("read", "читання")):
        s = r[role]
        if not s:
            continue
        print(f"  {name}: X = {s['X']:.0f} оп/с, p50 = {fmt_us(s['p50_ns'])} мкс, p99 = {fmt_us(s['p99_ns'])} мкс, "
              f"w = {s['w']:.3f}, cv = {s['cv']:.3f}, найбільший t_wait = {s['wait_max_ns'] / 1e6:.3f} мс")
    print(f"  X = {r['X']:.0f} оп/с")
    inv = r["invariants"]
    print("  інваріанти: " + ("виконуються" if inv["ok"] else "ПОРУШЕНО") +
          f" (pushed {inv['pushed_total']}, popped {inv['popped_total']}, залишилось {inv['left_in_queue']})")


def cmd_run(a):
    for k in range(1, a.runs + 1):
        r = run_pool(a.sync, a.policy, a.threads, a.duration, a.warmup, seed=k)
        r["run"] = k
        suffix = f"_{a.policy}" if a.sync == "rw" and a.policy != DEFAULT_POLICY else ""
        path = save(f"run_{a.sync}{suffix}_{k}.json", r)
        print_run(r, path)


def cmd_x1(a):
    for k in range(1, a.runs + 1):
        r = run_single(a.sync, a.policy, a.threads, a.duration, a.warmup, seed=k)
        r["run"] = k
        path = save(f"x1_{a.sync}_{k}.json", r)
        print(f"[x1] sync={a.sync} шаблон {r['pattern']}: X_1 = {r['X1']:.0f} оп/с, "
              f"t_cs,w = {fmt_us(r['t_cs_w_ns'])} мкс, t_cs,r = {fmt_us(r['t_cs_r_ns'])} мкс  ->  "
              f"{os.path.relpath(path, ROOT)}")


def cmd_check(a):
    ok = True
    for sync in ("global", "rw"):
        r = run_pool(sync, a.policy, a.threads, a.duration, 0.2, seed=99, check=True)
        path = save(f"check_{sync}.json", r)
        print_run(r, path)
        ok = ok and r["invariants"]["ok"]
    print("\nперевірка з контролем кожної операції: " + ("усі інваріанти виконуються" if ok else "є порушення"))


def cmd_all(a):
    cmd_info(a)
    print("\n== перевірка інваріантів з контролем кожної операції ==")
    b = argparse.Namespace(**vars(a))
    b.duration = 3.0
    cmd_check(b)
    for sync in ("global", "rw"):
        print(f"\n== X_1 і t_cs, {sync} ==")
        b = argparse.Namespace(**vars(a))
        b.sync = sync
        cmd_x1(b)
    for sync in ("global", "rw"):
        print(f"\n== прогони на {a.threads} потоках, {sync} ==")
        b = argparse.Namespace(**vars(a))
        b.sync = sync
        cmd_run(b)
    if not a.no_policies:
        for pol in ("reader", "phase"):
            print(f"\n== RWLock з політикою {pol}, один прогін ==")
            b = argparse.Namespace(**vars(a))
            b.sync, b.policy, b.runs = "rw", pol, 1
            cmd_run(b)
    print("\nготово, далі: python analyze.py")


def main():
    ap = argparse.ArgumentParser(description="Стенд ЛР5: пріоритетна черга С4")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("info", "run", "x1", "check", "all"):
        p = sub.add_parser(name)
        p.add_argument("--threads", type=int, default=N)
        p.add_argument("--duration", type=float, default=DURATION)
        p.add_argument("--warmup", type=float, default=WARMUP)
        p.add_argument("--runs", type=int, default=RUNS)
        p.add_argument("--policy", default=DEFAULT_POLICY, choices=("writer", "reader", "phase"))
        if name in ("run", "x1"):
            p.add_argument("--sync", required=True, choices=("global", "rw"))
        if name == "all":
            p.add_argument("--no-policies", action="store_true")
    a = ap.parse_args()
    {"info": cmd_info, "run": cmd_run, "x1": cmd_x1, "check": cmd_check, "all": cmd_all}[a.cmd](a)


if __name__ == "__main__":
    main()

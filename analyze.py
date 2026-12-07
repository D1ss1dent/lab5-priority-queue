import glob
import json
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "results", "lab5")
DOCS = os.path.join(ROOT, "docs", "lab5")


def load(name):
    p = os.path.join(OUT, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def load_runs(prefix):
    files = sorted(glob.glob(os.path.join(OUT, f"{prefix}_[0-9]*.json")))
    return [json.load(open(f, encoding="utf-8")) for f in files]


def med(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def get(d, path):
    for k in path.split("."):
        if d is None:
            return None
        d = d[k] if isinstance(d, dict) else d[int(k)]
    return d


def mget(runs, path):
    return med([get(r, path) for r in runs])


def f(x, nd=0):
    return "-" if x is None else f"{x:,.{nd}f}".replace(",", " ")


def us(ns, nd=2):
    return "-" if ns is None else f"{ns / 1000:.{nd}f}"


def msec(ns, nd=3):
    return "-" if ns is None else f"{ns / 1e6:.{nd}f}"


def ratio(rw, g, nd=3):
    if rw is None or g is None:
        return "-"
    if g == 0:
        return f"{rw - g:+.{nd}f} (різниця)"
    return f"{rw / g:.{nd}f}"


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def role_row(runs, role, name, extra=None):
    r = [name, f(mget(runs, f"{role}.ops")), f(mget(runs, f"{role}.X")),
         us(mget(runs, f"{role}.p50_ns")), us(mget(runs, f"{role}.p99_ns")),
         msec(mget(runs, f"{role}.wait_max_ns")), f(mget(runs, f"{role}.w"), 3), f(mget(runs, f"{role}.cv"), 3)]
    if extra is not None:
        r.append(extra)
    return r


def plt_mod():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"figure.dpi": 110, "font.size": 9, "axes.grid": True, "grid.alpha": 0.3,
                         "axes.spines.top": False, "axes.spines.right": False})
    return plt


def plot_threads(g, rw, path):
    plt = plt_mod()
    ids = [t["id"] for t in g[0]["threads"]]
    vg = [med([r["threads"][i]["ops"] for r in g]) for i in range(len(ids))]
    vr = [med([r["threads"][i]["ops"] for r in rw]) for i in range(len(ids))]
    roles = ["запис" if t["role"] == "write" else "читання" for t in g[0]["threads"]]
    fig, ax = plt.subplots(figsize=(8, 4.5))
    xs = range(len(ids))
    ax.bar([x - 0.2 for x in xs], vg, width=0.4, label="глобальний замок", color="#1f77b4")
    ax.bar([x + 0.2 for x in xs], vr, width=0.4, label="RWLock", color="#ff7f0e")
    ax.set_xticks(list(xs))
    ax.set_xticklabels([f"{i}\n{r}" for i, r in zip(ids, roles)])
    ax.set_ylabel("операцій за D")
    ax.set_title("Операції кожного потоку за 10 с, медіана трьох прогонів")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_cdf(series, path):
    plt = plt_mod()
    fig, ax = plt.subplots(figsize=(9, 5))
    for label, hist, style in series:
        edges, counts = hist["edges_ns"], hist["counts"]
        total = hist["under"] + sum(counts) + hist["over"]
        if not total:
            continue
        acc = hist["under"]
        xs, ys = [], []
        for e, c in zip(edges[1:], counts):
            acc += c
            left = (total - acc) / total
            if left <= 0:
                break
            xs.append(e / 1000)
            ys.append(left)
        ax.step(xs, ys, style, where="post", label=label)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("тривалість операції τ, мкс")
    ax.set_ylabel("частка операцій з τ більше за значення на осі x")
    ax.axhline(0.5, color="#888", lw=0.7, ls=":")
    ax.axhline(0.01, color="#888", lw=0.7, ls=":")
    ax.text(ax.get_xlim()[0], 0.5, " p50", va="bottom", fontsize=8, color="#555")
    ax.text(ax.get_xlim()[0], 0.01, " p99", va="bottom", fontsize=8, color="#555")
    ax.set_title("Хвіст розподілу тривалості операцій, прогін з медіанним X")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def plot_throughput(items, path):
    plt = plt_mod()
    fig, ax = plt.subplots(figsize=(8, 4.5))
    labels = [k for k, _, _ in items]
    xw = [w for _, w, _ in items]
    xr = [r for _, _, r in items]
    ax.bar(labels, xw, color="#1f77b4", label="запис X_w")
    ax.bar(labels, xr, bottom=xw, color="#2ca02c", label="читання X_r")
    for i, (w, r) in enumerate(zip(xw, xr)):
        ax.annotate(f"{(w + r) / 1000:.0f} тис.", (i, w + r), ha="center", va="bottom", fontsize=8)
    ax.set_ylabel("операцій за секунду")
    ax.set_title("Пропускна здатність структури")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def median_run(runs):
    xs = sorted(runs, key=lambda r: r["X"])
    return xs[len(xs) // 2]


def main():
    os.makedirs(DOCS, exist_ok=True)
    info = load("info.json") or {}
    g, rw = load_runs("run_global"), load_runs("run_rw")
    x1g, x1rw = load_runs("x1_global"), load_runs("x1_rw")
    if not g or not rw or not x1g:
        print("немає результатів прогонів, спершу python bench.py all")
        return 1
    n, nw, nr = g[0]["n"], g[0]["n_w"], g[0]["n_r"]
    D = g[0]["duration_s"]
    sec = []

    X1g, X1rw = mget(x1g, "X1"), mget(x1rw, "X1")
    tcs_w, tcs_r = mget(x1g, "t_cs_w_ns"), mget(x1g, "t_cs_r_ns")
    tcs_bar = (nw * tcs_w + nr * tcs_r) / n
    limit = 1e9 / tcs_bar
    checks = [load("check_global.json"), load("check_rw.json")]
    inv_runs = all(r["invariants"]["ok"] for r in g + rw)
    inv_check = all(c and c["invariants"]["ok"] for c in checks)
    lang = f"Python {info.get('python', '?')}" + ("" if info.get("gil_enabled", True) else ", без GIL")
    sec.append("## Таблиця 1. Стенд\n\n" + table(
        ["n", "n_w", "n_r", "Мова і версія", "Логічних ядер", "X_1, оп/с (глобальний)", "X_1, оп/с (RWLock)",
         "Інваріанти після прогонів кроків 2 і 3"],
        [[n, nw, nr, lang, info.get("logical_cpus", "-"), f(X1g), f(X1rw),
          ("виконуються" if inv_runs else "порушено") + f", {len(g) + len(rw)} прогонів"]]) +
        f"\n\nПеревірка з контролем кожної операції (`check`): {'усі інваріанти виконуються' if inv_check else 'є порушення'}."
        f"\n\nШаблон X_1: `{x1g[0]['pattern']}` (w запис, r читання). Таймер perf_counter: роздільність "
        f"{info.get('perf_counter_resolution_s', '-')} с, виклик perf_counter_ns {info.get('perf_counter_ns_call_ns', '-')} нс. "
        f"Інтервал перемикання GIL {info.get('switch_interval_s', '-')} с.")

    inv_rows = []
    for r in g + rw + [c for c in checks if c]:
        i = r["invariants"]
        inv_rows.append([r["mode"], r["sync"], r.get("run", "-"), i["pushed_total"], i["popped_total"],
                         i["left_in_queue"], "так" if i["size_in_range"] else "ні", "так" if i["heap_order"] else "ні",
                         "так" if i["peek_max_is_max"] else "ні", "так" if i["each_popped_once"] else "ні"])
    sec.append("### Інваріанти\n\n" + table(
        ["Режим", "Замок", "Прогін", "push", "pop", "Залишилось", "Розмір 0..64", "Порядок купи", "peek_max = max",
         "Кожен вийнято один раз"], inv_rows))

    sec.append("## Таблиця 2. Глобальний замок\n\n" + table(
        ["Роль", "Операцій за D", "X, оп/с", "p50, мкс", "p99, мкс", "Найбільший t_wait, мс", "w", "cv", "t_cs, мкс"],
        [role_row(g, "write", "Запис", us(tcs_w, 3)), role_row(g, "read", "Читання", us(tcs_r, 3)),
         role_row(g, "all", "Разом", f"t̄_cs = {us(tcs_bar, 3)}")]) +
        f"\n\nt̄_cs = ({nw} · {us(tcs_w, 3)} + {nr} · {us(tcs_r, 3)}) / {n} = {us(tcs_bar, 3)} мкс, "
        f"1 / t̄_cs = {f(limit)} оп/с.")

    sec.append("## Таблиця 3. RWLock\n\n" + table(
        ["Роль", "Операцій за D", "X, оп/с", "p50, мкс", "p99, мкс", "Найбільший t_wait, мс", "w", "cv"],
        [role_row(rw, "write", "Запис"), role_row(rw, "read", "Читання"), role_row(rw, "all", "Разом")]) +
        f"\n\nПолітика RWLock: {rw[0]['policy']}. t_cs в однопотоковому прогоні з RWLock: запис "
        f"{us(mget(x1rw, 't_cs_w_ns'), 3)} мкс, читання {us(mget(x1rw, 't_cs_r_ns'), 3)} мкс.")

    rows = []
    for i, t in enumerate(g[0]["threads"]):
        rows.append([t["id"], "запис" if t["role"] == "write" else "читання",
                     f(med([r["threads"][i]["ops"] for r in g])), f(med([r["threads"][i]["ops"] for r in rw]))])
    sec.append("## Таблиця 4. Операції потоків за D секунд\n\n" + table(["Потік", "Роль", "Глобальний замок", "RWLock"], rows))

    Xg, Xrw = mget(g, "X"), mget(rw, "X")
    Xwg, Xwrw = mget(g, "write.X"), mget(rw, "write.X")
    Xrg, Xrrw = mget(g, "read.X"), mget(rw, "read.X")
    Sg, Srw = Xg / X1g, Xrw / X1g
    Srw_own = Xrw / X1rw if X1rw else None
    rho = Xg * tcs_bar / 1e9
    sec.append("## Таблиця 5. Метрики прискорення\n\n" + table(["Метрика", "Формула", "Значення"], [
        ["S(n), глобальний замок", "X(G) / X_1", f"{f(Xg)} / {f(X1g)} = {Sg:.3f}"],
        ["E(n), глобальний замок", "S(n) / n", f"{Sg / n:.3f}"],
        ["S(n), RWLock", "X(RW) / X_1", f"{f(Xrw)} / {f(X1g)} = {Srw:.3f}" +
         (f" (від X_1 з RWLock {f(X1rw)}: {Srw_own:.3f})" if Srw_own else "")],
        ["E(n), RWLock", "S(n) / n", f"{Srw / n:.3f}" + (f" ({Srw_own / n:.3f})" if Srw_own else "")],
        ["S_w", "X_w(RW) / X_w(G)", f"{Xwrw / Xwg:.3f}"],
        ["S_r", "X_r(RW) / X_r(G)", f"{Xrrw / Xrg:.3f}"],
        ["S_Σ", "X(RW) / X(G)", f"{Xrw / Xg:.3f}"],
        ["ρ, завантаженість глобального замка", "X(G) · t̄_cs", f"{f(Xg)} · {us(tcs_bar, 3)} мкс = {rho:.3f}"]]) +
        f"\n\nX(G) = {f(Xg)} оп/с, межа 1 / t̄_cs = {f(limit)} оп/с, X(G) / межа = {Xg / limit:.3f}. "
        f"Частка часу, коли глобальний замок утримувався, за сумою (t_rel − t_acq) у прогоні: "
        f"{mget(g, 'lock_busy'):.3f}, середній час утримання в прогоні {us(mget(g, 'all.hold_mean_ns'), 3)} мкс.")

    def cell(runs, path, conv):
        return conv(mget(runs, path))

    metrics = [
        ("X, оп/с", "X", lambda v: f(v), 1),
        ("x, на один потік ролі, оп/с", "x_per_thread", lambda v: f(v), 1),
        ("p50, мкс", "p50_ns", lambda v: us(v), 1e-3),
        ("p99, мкс", "p99_ns", lambda v: us(v), 1e-3),
        ("h = p99 / p50", None, None, None),
        ("Найбільший t_wait, мс", "wait_max_ns", lambda v: msec(v), 1e-6),
        ("w", "w", lambda v: f(v, 3), 1),
        ("cv", "cv", lambda v: f(v, 3), 1),
        ("φ, частка ролі в усіх операціях", None, None, None),
    ]
    rows = []
    for name, key, conv, _ in metrics:
        if name.startswith("h ="):
            vals = [mget(r, f"{role}.p99_ns") / mget(r, f"{role}.p50_ns") for r in (g, rw) for role in ("write", "read")]
            rows.append([name] + [f"{v:.2f}" for v in vals] + [ratio(vals[2], vals[0]), ratio(vals[3], vals[1])])
            continue
        if name.startswith("φ"):
            vals = [mget(g, "phi_w"), mget(g, "phi_r"), mget(rw, "phi_w"), mget(rw, "phi_r")]
            rows.append([name] + [f"{v:.3f}" for v in vals] + [ratio(vals[2], vals[0]), ratio(vals[3], vals[1])])
            continue
        vals = [mget(r, f"{role}.{key}") for r in (g, rw) for role in ("write", "read")]
        rows.append([name] + [conv(v) for v in vals] + [ratio(vals[2], vals[0]), ratio(vals[3], vals[1])])
    sec.append("## Таблиця 6. Порівняння доступу до даних\n\n" + table(
        ["Показник", "Глобальний замок: запис", "Глобальний замок: читання", "RWLock: запис", "RWLock: читання",
         "RW / G: запис", "RW / G: читання"], rows))

    det = []
    for label, runs in (("глобальний", g), ("RWLock", rw)):
        for role, rn in (("write", "запис"), ("read", "читання")):
            det.append([label, rn, us(mget(runs, f"{role}.mean_ns")), us(mget(runs, f"{role}.p90_ns")),
                        us(mget(runs, f"{role}.p999_ns")), msec(mget(runs, f"{role}.max_ns")),
                        us(mget(runs, f"{role}.hold_mean_ns"), 3)])
    sec.append("## Додатково: тривалість операцій\n\n" + table(
        ["Замок", "Роль", "Середнє, мкс", "p90, мкс", "p99.9, мкс", "Найбільша, мс", "Утримання замка, мкс"], det))

    prow = []
    tp = [("глобальний", Xwg, Xrg), (f"RW, {rw[0]['policy']}", Xwrw, Xrrw)]
    base = [("глобальний", g), (f"RW {rw[0]['policy']}", rw)]
    for pol in ("reader", "phase"):
        rs = load_runs(f"run_rw_{pol}")
        if rs:
            base.append((f"RW {pol}", rs))
            tp.append((f"RW, {pol}", mget(rs, "write.X"), mget(rs, "read.X")))
    for label, runs in base:
        prow.append([label, len(runs), f(mget(runs, "write.X")), f(mget(runs, "read.X")), f(mget(runs, "X")),
                     msec(mget(runs, "write.wait_max_ns")), msec(mget(runs, "read.wait_max_ns")),
                     f(mget(runs, "write.w"), 3), f(mget(runs, "read.w"), 3), us(mget(runs, "write.p50_ns")),
                     us(mget(runs, "read.p50_ns"))])
    sec.append("## Додатково: політики RWLock\n\n" + table(
        ["Замок", "Прогонів", "X_w", "X_r", "X", "Найбільший t_wait запису, мс", "Найбільший t_wait читання, мс",
         "w_w", "w_r", "p50 запису, мкс", "p50 читання, мкс"], prow))

    plot_threads(g, rw, os.path.join(DOCS, "ops_per_thread.png"))
    mg, mrw = median_run(g), median_run(rw)
    plot_cdf([("глобальний, запис", mg["write"]["hist"], "-"), ("глобальний, читання", mg["read"]["hist"], "--"),
              ("RWLock, запис", mrw["write"]["hist"], "-"), ("RWLock, читання", mrw["read"]["hist"], "--")],
             os.path.join(DOCS, "latency_tail.png"))
    plot_throughput(tp, os.path.join(DOCS, "throughput.png"))
    for name in ("ops_per_thread.png", "latency_tail.png", "throughput.png"):
        print(f"[analyze] docs/lab5/{name}")

    text = "# Зведення ЛР5\n\n" + "\n\n".join(sec) + "\n"
    with open(os.path.join(OUT, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    print("[analyze] results/lab5/summary.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())

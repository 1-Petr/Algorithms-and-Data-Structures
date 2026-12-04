import numpy as np
import math
import time
import tracemalloc
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.optimize import linprog


def generate_set_cover(m, n, density=0.25, seed=None):
    rng = np.random.default_rng(seed)
    A = (rng.random((m, n)) < density).astype(int)
    for i in range(m):
        if A[i].sum() == 0:
            A[i, rng.integers(n)] = 1
    costs = np.ones(n, dtype=float)
    return A, costs


def greedy_set_cover(A, costs):
    m, n = A.shape
    uncovered = set(range(m))
    chosen = []
    total = 0.0
    while uncovered:
        best_j, best_gain, best_cost = -1, 0, float('inf')
        for j in range(n):
            gain = sum(1 for i in uncovered if A[i, j] == 1)
            if gain == 0:
                continue
            if gain > best_gain or (gain == best_gain and costs[j] < best_cost):
                best_gain, best_j, best_cost = gain, j, costs[j]
        if best_j == -1:
            return None, float('inf')
        chosen.append(best_j)
        total += costs[best_j]
        uncovered -= {i for i in range(m) if A[i, best_j] == 1}
    return chosen, total


def bb_simple(A, costs, initial_best=None, max_nodes=200000):
    m, n = A.shape
    set_sizes = A.sum(axis=0)
    max_size = int(set_sizes.max())

    set_masks = [0] * n
    for j in range(n):
        for i in range(m):
            if A[i, j] == 1:
                set_masks[j] |= (1 << i)
    all_mask = (1 << m) - 1

    best = [float('inf')]
    best_sol = [None]
    nodes = [0]
    stack = []
    timeout = [False]

    if initial_best is not None:
        best[0] = initial_best[0]
        best_sol[0] = list(initial_best[1])

    def dfs(covered, cost, excluded):
        if nodes[0] >= max_nodes:
            timeout[0] = True
            return
        nodes[0] += 1
        if cost >= best[0]:
            return
        if covered == all_mask:
            if cost < best[0]:
                best[0] = cost
                best_sol[0] = stack[:]
            return

        unc = m - bin(covered).count('1')
        lb = cost + math.ceil(unc / max_size)
        if lb >= best[0]:
            return

        best_cands = None
        for i in range(m):
            if covered & (1 << i):
                continue
            cands = [j for j in range(n) if A[i, j] == 1 and j not in excluded]
            if best_cands is None or len(cands) < len(best_cands):
                best_cands = cands
                if not cands:
                    return

        cands = sorted(best_cands, key=lambda j: -set_sizes[j])
        excl = excluded
        for j in cands:
            stack.append(j)
            dfs(covered | set_masks[j], cost + costs[j], excl)
            stack.pop()
            excl = excl | {j}
            if timeout[0]:
                return

    dfs(0, 0.0, frozenset())
    return best_sol[0], best[0], nodes[0], timeout[0]


def solve_lp(A, costs, fixed_zero, fixed_one):
    m, n = A.shape
    bounds = [(0.0, 1.0)] * n
    for j in fixed_zero:
        bounds[j] = (0.0, 0.0)
    for j in fixed_one:
        bounds[j] = (1.0, 1.0)
    try:
        res = linprog(costs, A_ub=-A.astype(float), b_ub=-np.ones(m),
                      bounds=bounds, method='highs')
    except Exception:
        return None, None
    if res.status != 0:
        return None, None
    return res.fun, res.x


def bb_lp(A, costs, initial_best=None, max_nodes=200000):
    m, n = A.shape
    best = [float('inf')]
    best_sol = [None]
    nodes = [0]
    timeout = [False]

    if initial_best is not None:
        best[0] = initial_best[0]
        best_sol[0] = list(initial_best[1])

    def dfs(fixed_zero, fixed_one):
        if nodes[0] >= max_nodes:
            timeout[0] = True
            return
        nodes[0] += 1

        fixed_cost = sum(costs[k] for k in fixed_one)
        if fixed_cost >= best[0]:
            return

        lp_val, x = solve_lp(A, costs, fixed_zero, fixed_one)
        if lp_val is None or lp_val >= best[0] - 1e-9:
            return

        frac = [j for j in range(n) if 1e-6 < x[j] < 1 - 1e-6]
        if not frac:
            sol = [j for j in range(n) if x[j] > 0.5]
            cost = sum(costs[j] for j in sol)
            if cost < best[0]:
                best[0] = cost
                best_sol[0] = sol
            return

        j = max(frac, key=lambda k: min(x[k], 1 - x[k]))
        dfs(fixed_zero + [j], fixed_one)
        if timeout[0]:
            return
        dfs(fixed_zero, fixed_one + [j])

    dfs([], [])
    return best_sol[0], best[0], nodes[0], timeout[0]


def measure(func, *args, **kwargs):
    """Возвращает (результат, время в с, пиковая память в КБ).
    Время и память меряются в разных запусках: tracemalloc замедляет программу."""
    t0 = time.perf_counter()
    res = func(*args, **kwargs)
    t = time.perf_counter() - t0
    tracemalloc.start()
    func(*args, **kwargs)
    peak = tracemalloc.get_traced_memory()[1] / 1024
    tracemalloc.stop()
    return res, t, peak


def run_experiments(sizes_m, sizes_n, seeds, density=0.25, max_nodes=200000):
    results = []
    for m, n in zip(sizes_m, sizes_n):
        for seed in seeds:
            A, costs = generate_set_cover(m, n, density=density, seed=seed)

            (g_sol, g_cost), t_g, m_g = measure(greedy_set_cover, A, costs)

            (s_sol, s_cost, s_nodes, s_to), t_s, m_s = measure(
                bb_simple, A, costs, initial_best=(g_cost, g_sol), max_nodes=max_nodes)

            (l_sol, l_cost, l_nodes, l_to), t_l, m_l = measure(
                bb_lp, A, costs, initial_best=(g_cost, g_sol), max_nodes=max_nodes)

            # корневые оценки и теоретическая гарантия жадного: H(d), d = max |S_j|
            d = int(A.sum(axis=0).max())
            h_bound = sum(1.0 / k for k in range(1, d + 1))
            root_simple = math.ceil(m / d)
            root_lp = solve_lp(A, costs, [], [])[0]

            opt = s_cost if not s_to else (l_cost if not l_to else None)
            dev = None
            if opt is not None and g_cost is not None and opt > 0:
                dev = (g_cost - opt) / opt * 100

            results.append({
                'm': m, 'n': n, 'seed': seed,
                'g_cost': g_cost, 'g_time': t_g, 'g_mem': m_g, 's_mem': m_s, 'l_mem': m_l,
                's_cost': s_cost, 's_time': t_s, 's_nodes': s_nodes, 's_to': s_to,
                'l_cost': l_cost, 'l_time': t_l, 'l_nodes': l_nodes, 'l_to': l_to,
                'opt': opt, 'dev': dev, 'h_bound': h_bound,
                'root_simple': root_simple, 'root_lp': root_lp,
            })

            dev_txt = f"{dev:.1f}%" if dev is not None else "n/a"
            print(f"m={m:2d} n={n:2d} seed={seed} | "
                  f"greedy={g_cost:.0f} ({t_g:.4f}s, {m_g:.0f} КБ) | "
                  f"simple={'-' if s_to else f'{s_cost:.0f}'} "
                  f"({s_nodes} узлов, {t_s:.4f}s, {m_s:.0f} КБ) | "
                  f"lp={'-' if l_to else f'{l_cost:.0f}'} "
                  f"({l_nodes} узлов, {t_l:.4f}s, {m_l:.0f} КБ) | "
                  f"dev={dev_txt}")

    return results


def plot_results(results, filename='experiment_results.png'):
    agg = {}
    for r in results:
        m = r['m']
        d = agg.setdefault(m, {'g_time': [], 's_time': [], 'l_time': [],
                               's_nodes': [], 'l_nodes': [], 'devs': []})
        d['g_time'].append(r['g_time'])
        if not r['s_to']:
            d['s_time'].append(r['s_time'])
            d['s_nodes'].append(r['s_nodes'])
        if not r['l_to']:
            d['l_time'].append(r['l_time'])
            d['l_nodes'].append(r['l_nodes'])
        if r['dev'] is not None:
            d['devs'].append(r['dev'])

    ms = sorted(agg.keys())

    fig, axes = plt.subplots(1, 3, figsize=(15, 4))

    ax = axes[0]
    ax.plot(ms, [np.mean(agg[m]['g_time']) for m in ms], 'o-', label='Жадный')
    ax.plot(ms, [np.mean(agg[m]['s_time']) if agg[m]['s_time'] else np.nan for m in ms],
            's-', label='Простой B&B')
    ax.plot(ms, [np.mean(agg[m]['l_time']) if agg[m]['l_time'] else np.nan for m in ms],
            '^-', label='B&B + LP')
    ax.set_xlabel('m (элементов)'); ax.set_ylabel('Время, с')
    ax.set_title('Время работы'); ax.legend(); ax.grid(True); ax.set_yscale('log')

    ax = axes[1]
    ax.plot(ms, [np.mean(agg[m]['devs']) if agg[m]['devs'] else np.nan for m in ms],
            'o-', color='red')
    ax.set_xlabel('m (элементов)'); ax.set_ylabel('Отклонение, %')
    ax.set_title('Отклонение жадного от оптимума'); ax.grid(True)

    ax = axes[2]
    ax.plot(ms, [np.mean(agg[m]['s_nodes']) if agg[m]['s_nodes'] else np.nan for m in ms],
            's-', label='Простой B&B')
    ax.plot(ms, [np.mean(agg[m]['l_nodes']) if agg[m]['l_nodes'] else np.nan for m in ms],
            '^-', label='B&B + LP')
    ax.set_xlabel('m (элементов)'); ax.set_ylabel('Число узлов')
    ax.set_title('Размер дерева поиска'); ax.legend(); ax.grid(True); ax.set_yscale('log')

    plt.tight_layout()
    plt.savefig(filename, dpi=100)
    print(f"\nГрафик сохранён: {filename}")


if __name__ == '__main__':
    sizes_m = [8, 12, 16, 20]
    sizes_n = [12, 18, 24, 30]
    seeds   = list(range(5))

    results = run_experiments(sizes_m, sizes_n, seeds, density=0.25, max_nodes=200000)
    plot_results(results)

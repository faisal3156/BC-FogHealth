"""Discrete-event simulation of the BC-FogHealth ledger policy on synthetic streams (no patient data).
Checks the transaction bound of Property 1 on steady, sparse and bursty streams and with an alarm,
and measures end-to-end delay (detection queue + batch wait + flush + QBFT inclusion) and the clinical priority path.
Inclusion latency is sampled from a log-normal fitted to the measured Besu values at 10 tx/s (mean 0.98 s, p95 1.56 s).
Usage: python policy_sim.py <output.csv>"""
import sys, math, heapq, numpy as np, pandas as pd

MEAN_INC, P95_INC = 0.982, 1.561
SIG = (math.log(P95_INC) - math.log(MEAN_INC)) / 1.645 * 1.0
MU = math.log(MEAN_INC) - SIG ** 2 / 2

def simulate(name, devices=100, rate=1.0, dur=600.0, N=100, W=100, delta=1.0, p_fp=0.05, p_crit=0.01, p_crit_flag=0.5,
             attack=None, alarm_dev=None, workers=2, svc=0.0179, seed=0, bucket=(30, 12.0, 50)):
    rng = np.random.default_rng(seed)
    # arrivals: (time, device, is_attack, is_critical)
    ev = []
    for d in range(devices):
        t = rng.uniform(0, 1 / rate)
        while t < dur:
            ev.append((t, d, False)); t += rng.exponential(1 / rate)
    if attack:                                      # bursty attacker: (device, start, end, rate)
        d, s, e, r = attack; t = s
        while t < e: ev.append((t, d, True)); t += 1 / r
    ev.sort()
    # token bucket of Sect. 3.2 (deployed setting) before the detector; revocation after D_max drops in 10 s
    if bucket:
        Bc, rho, Dl = bucket; tok, last, drops, rev = {}, {}, {}, set(); kept = []; V = 0
        for (t, d, att) in ev:
            if d in rev: continue
            k = tok.get(d, float(Bc)); l = last.get(d, t); k = min(Bc, k + (t - l) * rho); last[d] = t
            if k >= 1: tok[d] = k - 1; kept.append((t, d, att))
            else:
                tok[d] = k; q_ = [x for x in drops.get(d, []) if x > t - 10] + [t]; drops[d] = q_
                if len(q_) > Dl: rev.add(d); V += 1
        ev = kept
    else: V = 0
    # detection stage: c identical workers, FIFO
    free = [0.0] * workers; heapq.heapify(free); recs = []
    for (t, d, att) in ev:
        w = heapq.heappop(free); start = max(t, w); done = start + svc; heapq.heappush(free, done)
        crit = rng.random() < p_crit
        flagged = (rng.random() < (0.95 if att else (p_crit_flag if crit else p_fp)))
        recs.append((done, t, d, att, crit, flagged))
    recs.sort()
    inc = lambda: float(rng.lognormal(MU, SIG))
    tx = 0; E = M = F = Q = 0; partial_flushes = 0
    bq, fq = [], []; fq_first = None; fl_count = 0
    delays = {"batched": [], "critical accepted": [], "critical flagged": []}; missed = holds = 0
    def flush_flagged(now):
        nonlocal tx, fq, fq_first, partial_flushes
        if fq:
            if len(fq) < N: partial_flushes += 1
            tx += 1; s = now + inc()
            for (arr, crit) in fq:
                if crit: delays["critical flagged"].append(s - arr)
            fq = []; fq_first = None
    for (now, arr, d, att, crit, flagged) in recs:
        if fq_first is not None and now - fq_first >= delta: flush_flagged(fq_first + delta)
        under_alarm = alarm_dev is not None and d == alarm_dev[0] and now >= alarm_dev[1]
        if under_alarm or (flagged and crit):          # flagged batch
            Q += 1; fq.append((arr, crit)); fq_first = fq_first if fq_first is not None else now
            if len(fq) >= N: flush_flagged(now)
            if flagged: fl_count += 1
        elif flagged:                                  # quarantine + alert per W flags
            F += 1; fl_count += 1
            if F % W == 0: tx += 1
        elif crit:                                     # accepted and critical: individual write
            E += 1; tx += 1; delays["critical accepted"].append(now + inc() - arr)
        else:                                          # accepted: Merkle batch
            M += 1; bq.append(arr)
            if len(bq) >= N:
                tx += 1; s = now + inc(); delays["batched"] += [s - a for a in bq]; bq = []
    if fq: flush_flagged(fq_first + delta)
    if F % W: tx += 1                                  # final partial alert window
    if bq: tx += 1; delays["batched"] += [dur + inc() - a for a in bq]
    tx += V
    bound = E + math.ceil(M / N) + math.ceil(F / W) + math.ceil(Q / N) + dur / delta + V
    crit_d = delays["critical accepted"] + delays["critical flagged"]
    missed = int(sum(1 for x in crit_d if x > 2.0)); n_crit = len(crit_d)
    q = lambda a, p: float(np.percentile(a, p)) if len(a) else float("nan")
    return {"Scenario": name, "N": N, "Workers": workers, "Records": len(recs), "Revocations": V, "Tx": tx, "Bound": bound, "Bound holds": tx <= bound,
            "Tx per accepted batched record": (math.ceil(M / N)) / max(M, 1), "Flagged-batch tx": math.ceil(Q / N) + partial_flushes,
            "Partial flagged flushes": partial_flushes, "Q": Q, "E": E, "M": M, "F": F,
            "Batched delay median (s)": q(delays["batched"], 50), "Batched delay p95 (s)": q(delays["batched"], 95), "Batched delay p99 (s)": q(delays["batched"], 99),
            "Critical readings": n_crit, "Critical delay p99 (s)": q(crit_d, 99), "Critical over 2 s": missed, "Critical never committed": n_crit - len(crit_d),
            "Detection utilisation": len(recs) * svc / (workers * dur)}

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "T48_policy_simulation.csv"
    S = [simulate("steady, N=100"), simulate("steady, N=10", N=10), simulate("sparse flags (p_fp=0.005)", p_fp=0.005),
         simulate("flood 50 req/s for 60 s, rate rule", attack=(0, 200, 260, 50)),
         simulate("flood 15 req/s for 60 s, rate rule", attack=(0, 200, 260, 15)),
         simulate("alarm on one device + flood 15 req/s", attack=(0, 200, 260, 15), alarm_dev=(0, 200)),
         simulate("flood 50 req/s for 60 s, no rate rule", attack=(0, 200, 260, 50), bucket=None),
         simulate("steady, one detection worker", workers=1), simulate("steady, three detection workers", workers=3)]
    df = pd.DataFrame(S); df.to_csv(out, index=False); pd.set_option("display.width", 250); print(df.T)

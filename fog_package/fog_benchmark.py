import argparse, glob, gzip, json, os, pickle, platform, resource, socket, time
import numpy as np, pandas as pd


def pnc(A, b):
    if not (b.get("use_pnc") and b.get("vix")):
        return A
    ix, out = b["vix"], []
    g = lambda k: A[:, ix[k]] if k in ix else None
    hr, pr, sy, di = g("Heart_rate"), g("Pulse_Rate"), g("SYS"), g("DIA")
    if hr is not None and pr is not None:
        out += [np.abs(hr - pr), hr / (np.abs(pr) + 1)]
    if sy is not None and di is not None:
        out += [sy - di, di + (sy - di) / 3, (di >= sy).astype(np.float32)]
    if hr is not None and sy is not None:
        out += [hr / (np.abs(sy) + 1)]
    Z = np.abs((A[:, list(ix.values())] - b["v_med"]) / b["v_iqr"])
    out += [Z.max(1), Z.mean(1), (Z > 3).sum(1).astype(np.float32)]
    return np.hstack([A, np.column_stack(out)]).astype(np.float32)


def transform(b, X):
    A = X[b["columns"]].values.astype(np.float32)
    return pnc(A, b)[:, b["sel"]] if b["kind"] == "proposed" else A


def main():
    ap = argparse.ArgumentParser(description="BC-FogHealth fog-device benchmark")
    ap.add_argument("--pkg", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--out", default=None)
    ap.add_argument("--n", type=int, default=1000)
    a = ap.parse_args()
    res = {"host": socket.gethostname(), "machine": platform.machine(), "processor": platform.processor(),
           "python": platform.python_version(), "models": []}
    for p in sorted(glob.glob(os.path.join(a.pkg, "*_model.pkl.gz"))):
        t0 = time.perf_counter()
        with gzip.open(p, "rb") as f:
            b = pickle.load(f)
        load_s = time.perf_counter() - t0
        X = pd.read_csv(os.path.join(a.pkg, b["dataset"] + "_sample.csv")).head(a.n)
        for i in range(20):
            b["model"].predict_proba(transform(b, X.iloc[[i]]))
        lat = []
        for i in range(len(X)):
            t = time.perf_counter()
            b["model"].predict_proba(transform(b, X.iloc[[i]]))
            lat.append((time.perf_counter() - t) * 1000)
        t = time.perf_counter()
        b["model"].predict_proba(transform(b, X))
        batch_s = time.perf_counter() - t
        lat = np.array(lat)
        res["models"].append({"model": os.path.basename(p), "dataset": b["dataset"], "method": b["method"],
                              "size_KB": os.path.getsize(p) / 1024, "load_s": load_s, "lat_mean_ms": lat.mean(),
                              "lat_p50_ms": np.percentile(lat, 50), "lat_p95_ms": np.percentile(lat, 95),
                              "lat_p99_ms": np.percentile(lat, 99), "throughput_batch_per_s": len(X) / batch_s})
    res["peak_rss_MB"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    out = a.out or os.path.join(a.pkg, "benchmark_" + res["host"] + ".json")
    with open(out, "w") as f:
        json.dump(res, f, indent=1)
    print(pd.DataFrame(res["models"]).round(3).to_string())
    print("peak RSS (MB):", round(res["peak_rss_MB"], 1))
    print("saved:", out)


if __name__ == "__main__":
    main()

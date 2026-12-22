# BC-FogHealth

Code, models and results for the paper **"BC-FogHealth: An Attack-Gated Blockchain Ledger for Secure and Scalable Fog-Based Internet of Medical Things"**.

BC-FogHealth couples a fog intrusion detector with a permissioned ledger. The detector decides what the ledger may store: flagged records are quarantined, clinically critical readings are written at once, and all other accepted records are committed in Merkle batches. This **attack-gated Merkle ledger** bounds unflagged ledger poisoning by the detector's false negatives and makes ledger load follow clinical events rather than attack traffic.

## Repository structure

| Folder | Content |
|---|---|
| `notebook/` | Complete experiment notebook (Google Colab, CPU runtime). It downloads WUSTL-EHMS-2020 and CICIoMT2024, runs every experiment of the paper and writes all tables and figures. Every step is checkpointed, so an interrupted run resumes. |
| `contract/` | Solidity source of the ledger contract (solc 0.8.24), its ABI and the compiled bytecode used in all EVM and Besu measurements. |
| `proverif/` | ProVerif 2.05 models: `bcfoghealth_auth.pv` (signed request, nonce cache) and `bcfoghealth_auth_v36.pv` (authenticated Diffie–Hellman key establishment, signed request, signed acknowledgement). |
| `ledger_benchmark/` | `besu_bench.py`: starts a four-validator Hyperledger Besu QBFT network on one machine, deploys the contract and measures throughput, inclusion latency and fault tolerance. |
| `simulation/` | `policy_sim.py`: discrete-event simulation of the ledger policy on synthetic streams (transaction bound, end-to-end delay, clinical priority path, rate rule). |
| `fog_package/` | Trained fog models (BC-FogHealth-IDS and baseline B1) with small sample inputs and a stand-alone latency benchmark for fog devices. |
| `results/` | Every result table of the final run as CSV (T00–T48). The paper cites these files in square brackets, e.g. [T44b]. |
| `figures/` | Figures of the paper (PDF). |
| `tools/` | `solc_shim.py`: lets Slither use solc-js when a native solc binary cannot be installed. |

## Requirements

- Python 3.10 or later
- Install the Python packages: `pip install -r requirements.txt`
- Optional: [ProVerif 2.05](https://bblanche.gitlabpages.inria.fr/proverif/), [Hyperledger Besu 25.8.0](https://besu.hyperledger.org/) (Java 21), [Slither](https://github.com/crytic/slither)

No GPU is needed.

## Reproducing the results

### 1. Full experiment (notebook)
1. Open `notebook/BC_FogHealth_Colab_v3_7.ipynb` in Google Colab (CPU runtime).
2. Put your own Kaggle API key (`kaggle.json`) in Google Drive. The notebook uses it only to download the public datasets. **Never commit `kaggle.json` to this repository.**
3. Run all cells. Tables are written to `outputs_full/tables`, figures to `outputs_full/figures`.

The notebook can also process a third public dataset (IoMT-TrafficData) when it is available. This dataset is not reported in the paper.

### 2. Formal verification
```bash
proverif proverif/bcfoghealth_auth.pv
proverif proverif/bcfoghealth_auth_v36.pv
```

### 3. Permissioned ledger benchmark
`besu_bench.py` is a module that the notebook calls. To run it on its own:
```python
import json, sys
sys.path.insert(0, "ledger_benchmark")
from besu_bench import bench
c = json.load(open("contract/BCFogHealthV2.compiled.json"))
abi = json.load(open("contract/BCFogHealthV2.abi.json"))
bench("/path/to/besu/bin/besu", "besu_work", abi, c["bytecode"])
```

### 4. Ledger policy simulation
```bash
python simulation/policy_sim.py results/T48_policy_simulation.csv
```

### 5. Fog-device latency benchmark
```bash
cd fog_package
pip install -r requirements.txt
python fog_benchmark.py
```

## Datasets

The datasets are public and are not redistributed here:
- **WUSTL-EHMS-2020**: network flows with patient vital signs (Washington University in St. Louis).
- **CICIoMT2024**: Canadian Institute for Cybersecurity, University of New Brunswick.

Please cite the original dataset papers when you use them.

## Citation

If you use this code, please cite the paper (citation details will be added after publication).

## License

Released under the MIT License (see `LICENSE`).

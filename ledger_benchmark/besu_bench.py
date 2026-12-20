#  M6: measured deployment on a permissioned Hyperledger Besu network (QBFT, 4 validators on one machine).
#  The BC-FogHealth contract v2 is deployed and the ledger transactions of the policy are sent at fixed rates.
#  Reported: inclusion latency (submit -> receipt), block period, sustained throughput, finality (QBFT: final on inclusion),
#  and block production with one validator stopped (f = 1 of n = 4).
import json, os, shutil, signal, subprocess, time, threading, urllib.request
import numpy as np


def _rpc(port, method, params=None, timeout=10):
    req = urllib.request.Request(f"http://127.0.0.1:{port}", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())["result"]


def _alive(procs, work):
    for i, p in enumerate(procs):
        if p.poll() is not None:
            raise RuntimeError(f"Besu node {i} stopped: " + open(f"{work}/node{i}.log").read()[-600:])


def start_network(besu, work, n=4, block_period=1, heap="640m", log=print):
    if os.path.isdir(work): shutil.rmtree(work)
    os.makedirs(work)
    from eth_account import Account
    accts = [Account.create(f"bcfoghealth-fog-{i}") for i in range(8)]   # one sender account per fog node
    acct = accts[0]
    cfg = {"genesis": {"config": {"chainId": 1337, "berlinBlock": 0, "londonBlock": 0, "zeroBaseFee": True,
                                  "qbft": {"blockperiodseconds": block_period, "epochlength": 30000, "requesttimeoutseconds": 4}},
                       "nonce": "0x0", "timestamp": "0x58ee40ba", "gasLimit": "0x1fffffffffffff", "difficulty": "0x1",
                       "mixHash": "0x63746963616c2062797a616e74696e65206661756c7420746f6c6572616e6365",
                       "coinbase": "0x0000000000000000000000000000000000000000",
                       "alloc": {a.address[2:].lower(): {"balance": "0xad78ebc5ac6200000"} for a in accts}},
           "blockchain": {"nodes": {"generate": True, "count": n}}}
    with open(f"{work}/qbftConfigFile.json", "w") as f: json.dump(cfg, f)
    env = {**os.environ, "BESU_OPTS": f"-Xmx{heap}"}
    subprocess.run([besu, "operator", "generate-blockchain-config", f"--config-file={work}/qbftConfigFile.json", f"--to={work}/networkFiles",
                    "--private-key-file-name=key"], check=True, capture_output=True, env=env)
    keys = sorted(os.listdir(f"{work}/networkFiles/keys"))
    enodes = [f"enode://{open(f'{work}/networkFiles/keys/{k}/key.pub').read().strip()[2:]}@127.0.0.1:{30303 + i}" for i, k in enumerate(keys)]
    with open(f"{work}/static-nodes.json", "w") as f: json.dump(enodes, f)
    procs, enode = [], None
    for i, k in enumerate(keys):
        dp = f"{work}/node{i}/data"; os.makedirs(dp)
        for fn in ("key", "key.pub"): shutil.copy(f"{work}/networkFiles/keys/{k}/{fn}", dp)
        args = [besu, f"--data-path={dp}", f"--genesis-file={work}/networkFiles/genesis.json", f"--p2p-port={30303 + i}",
                "--rpc-http-enabled", "--rpc-http-api=ETH,NET,QBFT,TXPOOL", f"--rpc-http-port={8545 + i}", "--host-allowlist=*",
                "--min-gas-price=0", "--profile=ENTERPRISE", "--data-storage-format=FOREST", "--sync-mode=FULL",
                "--logging=WARN", "--tx-pool-max-size=50000", "--p2p-host=127.0.0.1", f"--static-nodes-file={work}/static-nodes.json"]
        if enode: args.append(f"--bootnodes={enode}")
        procs.append(subprocess.Popen(args, stdout=open(f"{work}/node{i}.log", "w"), stderr=subprocess.STDOUT, env=env, start_new_session=True))
        if i == 0:
            pub = open(f"{dp}/key.pub").read().strip()[2:]
            enode = f"enode://{pub}@127.0.0.1:30303"
            for _ in range(180):
                _alive(procs, work)
                try: _rpc(8545, "eth_blockNumber"); break
                except Exception: time.sleep(1)
    # static peering (discovery is off): every node connects to every other one
    for i in range(1, n):
        for _ in range(180):
            _alive(procs, work)
            try: _rpc(8545 + i, "eth_blockNumber"); break
            except Exception: time.sleep(1)
    t0 = time.time()
    while time.time() - t0 < 240:
        try:
            if int(_rpc(8545, "eth_blockNumber"), 16) >= 3 and int(_rpc(8545, "net_peerCount"), 16) >= n - 1: break
        except Exception: pass
        time.sleep(1)
    log(f"Besu QBFT network up: {n} validators, block {int(_rpc(8545, 'eth_blockNumber'), 16)}, peers {int(_rpc(8545, 'net_peerCount'), 16)}")
    return procs, accts


def stop_network(procs):
    for p in procs:
        try: os.killpg(p.pid, signal.SIGTERM)
        except Exception: pass
    for p in procs:
        try: p.wait(timeout=30)
        except Exception:
            try: os.killpg(p.pid, signal.SIGKILL)
            except Exception: pass


def bench(besu, work, abi, bytecode, rates=(10, 50, 100, 150, 200, 300), dur=20, n=4, block_period=1, heap="640m", log=print):
    from web3 import Web3
    procs, accts = start_network(besu, work, n, block_period, heap=heap, log=log); acct = accts[0]
    rows, ft = [], {}
    try:
        w3 = Web3(Web3.HTTPProvider("http://127.0.0.1:8545", request_kwargs={"timeout": 60}))
        me = acct.address; nonce = w3.eth.get_transaction_count(me)
        def send(tx):
            nonlocal nonce
            tx = {**tx, "nonce": nonce, "gasPrice": 0, "chainId": 1337}; nonce += 1
            return w3.eth.send_raw_transaction(acct.sign_transaction(tx).raw_transaction)
        C = w3.eth.contract(abi=abi, bytecode=bytecode)
        h = send(C.constructor().build_transaction({"from": me, "gas": 3_000_000, "gasPrice": 0, "nonce": 0, "chainId": 1337}))
        rc = w3.eth.wait_for_transaction_receipt(h, timeout=120); addr = rc.contractAddress; C = w3.eth.contract(address=addr, abi=abi)
        for a in accts: send(C.functions.addFogNode(a.address).build_transaction({"from": me, "gas": 200_000, "gasPrice": 0, "nonce": 0, "chainId": 1337}))
        time.sleep(3 * block_period)
        rng = np.random.default_rng(42)
        def tx_batch(): return C.functions.storeBatch(rng.bytes(32), 10).build_transaction({"from": me, "gas": 200_000, "gasPrice": 0, "nonce": 0, "chainId": 1337})
        # block period actually produced
        b0, t0 = w3.eth.block_number, time.time(); time.sleep(10); b1, t1 = w3.eth.block_number, time.time()
        period = (t1 - t0) / max(b1 - b0, 1)
        seen, stop = {}, threading.Event()
        def watch():
            last = -1
            while not stop.is_set():
                try:
                    b = int(_rpc(8545, "eth_blockNumber", timeout=5), 16)
                    for x in range(last + 1, b + 1): seen.setdefault(x, time.time())
                    last = b
                except Exception: pass
                time.sleep(0.02)
        th = threading.Thread(target=watch, daemon=True); th.start(); time.sleep(1)
        import concurrent.futures as cf
        nonces = {a.address: (nonce if a is acct else 0) for a in accts}
        def presign(k):
            out = []
            for j in range(k):
                a = accts[j % len(accts)]
                tx = {**tx_batch(), "from": a.address, "nonce": nonces[a.address], "gasPrice": 0, "chainId": 1337}; nonces[a.address] += 1
                out.append(a.sign_transaction(tx).raw_transaction)
            return out
        pool = cf.ThreadPoolExecutor(8)
        for rate in rates:
            raws = presign(int(rate * dur)); sent = [None] * len(raws); t_start = time.time()
            def fire(i):
                target = t_start + i / rate
                if time.time() < target: time.sleep(target - time.time())
                ts = time.time(); sent[i] = (w3.eth.send_raw_transaction(raws[i]), ts)
            list(pool.map(fire, range(len(raws))))
            send_rate = len(raws) / max(max(t for _, t in sent) - t_start, 1e-9)
            lat, last_t = [], 0.0
            for txh, ts in sent:
                r = w3.eth.wait_for_transaction_receipt(txh, timeout=600, poll_latency=0.05)
                tb = seen.get(r.blockNumber, time.time()); lat.append(max(0.0, tb - ts)); last_t = max(last_t, tb)
            # latency = time at which the block holding the transaction was first observed at the RPC node (polled every 20 ms) - send time
            achieved = len(sent) / max(last_t - t_start, 1e-9)
            ok = all(w3.eth.get_transaction_receipt(x).status == 1 for x, _ in sent[:: max(1, len(sent) // 50)])
            rows.append({"Offered load (tx/s)": rate, "Transactions": len(sent), "Achieved send rate (tx/s)": send_rate,
                         "Committed throughput (tx/s)": achieved, "Inclusion latency mean (s)": float(np.mean(lat)),
                         "Inclusion latency p95 (s)": float(np.percentile(lat, 95)), "All transactions succeeded": ok})
            log(f"  Besu QBFT offered {rate:4d} tx/s (sent {send_rate:6.1f}) -> committed {achieved:6.1f} tx/s, latency mean {np.mean(lat):.2f} s, p95 {np.percentile(lat, 95):.2f} s")
        nonce = nonces[acct.address]
        # fault tolerance: stop one validator (f = 1 of 4) and check that blocks are still produced and transactions included
        os.killpg(procs[-1].pid, signal.SIGTERM); procs[-1].wait(timeout=60); time.sleep(2 * block_period + 5)
        b0 = w3.eth.block_number; time.sleep(20); b1 = w3.eth.block_number
        hs = [send(tx_batch()) for _ in range(20)]
        ok = sum(w3.eth.wait_for_transaction_receipt(x, timeout=180).status == 1 for x in hs)
        ft = {"Block period configured (s)": block_period, "Block period measured (s)": period, "Validators": n,
              "Block period with one validator stopped (s)": 20.0 / max(b1 - b0, 1), "Transactions included with one validator stopped": f"{ok}/20",
              "Finality": "immediate (QBFT: a block is final once included)"}
        log("  fault tolerance:", ft)
    finally:
        try: stop.set()
        except Exception: pass
        stop_network(procs)
    return rows, ft

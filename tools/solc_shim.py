#!/usr/bin/env python3
# solc command-line shim over solc-js: answers --version and --combined-json (the interface crytic-compile/Slither use)
import json, subprocess, sys
SJ = None
a = sys.argv[1:]
if "--version" in a:
    print("solc, the solidity compiler commandline interface\nVersion: 0.8.24+commit.e11b9ed9.Linux.g++"); sys.exit(0)
files = [x for x in a if x.endswith(".sol")]
inp = {"language": "Solidity", "sources": {f: {"content": open(f).read()} for f in files},
       "settings": {"optimizer": {"enabled": True, "runs": 200}, "evmVersion": "paris", "outputSelection": {"*": {"*": ["abi", "evm.bytecode", "evm.deployedBytecode", "evm.methodIdentifiers", "userdoc", "devdoc"], "": ["ast"]}}}}
import tempfile, os
td = tempfile.mkdtemp(); open(td + "/in.json", "w").write(json.dumps(inp))
subprocess.run(["node", "/tmp/solcstd.js", td + "/in.json", td + "/out.json"], check=True)
out = json.load(open(td + "/out.json"))
if any(e.get("severity") == "error" for e in out.get("errors", [])): print(json.dumps(out["errors"]), file=sys.stderr); sys.exit(1)
res = {"contracts": {}, "sources": {}, "sourceList": files, "version": "0.8.24"}
for f, cs in out["contracts"].items():
    for n, c in cs.items():
        res["contracts"][f"{f}:{n}"] = {"abi": c["abi"], "bin": c["evm"]["bytecode"]["object"], "bin-runtime": c["evm"]["deployedBytecode"]["object"],
                                       "srcmap": c["evm"]["bytecode"].get("sourceMap", ""), "srcmap-runtime": c["evm"]["deployedBytecode"].get("sourceMap", ""),
                                       "userdoc": c.get("userdoc", {}), "devdoc": c.get("devdoc", {}), "hashes": c["evm"].get("methodIdentifiers", {})}
for f, s in out["sources"].items(): res["sources"][f] = {"AST": s["ast"]}
print(json.dumps(res))

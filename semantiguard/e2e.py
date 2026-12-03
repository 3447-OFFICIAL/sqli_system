"""End-to-end proxy test and latency measurement against a local MySQL in Docker.

    docker run -d --name sqli-mysql -p 127.0.0.1:3316:3306 -e MYSQL_ALLOW_EMPTY_PASSWORD=yes -e MYSQL_DATABASE=shop mysql:8.0
    docker run -d --name sqli-redis -p 127.0.0.1:6390:6379 redis:7-alpine
    python -m semantiguard.e2e            (needs the trained detector; --rules-only checks just the protocol)

The MySQL client runs inside the container and connects back to the proxy on the host. Writes results/e2e.json.
"""
import argparse
import asyncio
import json
import os
import platform
import subprocess
import time

import numpy as np
import pandas as pd
import torch

from . import context, proxy

LISTEN, SERVER, REDIS = ("127.0.0.1", 3317), ("127.0.0.1", 3316), "redis://127.0.0.1:6390/0"
INSIDE = 3306  # MySQL's port as seen by the client inside its own container
SETUP = "CREATE TABLE IF NOT EXISTS users (id INT PRIMARY KEY, name TEXT, role TEXT);" \
        "REPLACE INTO users VALUES (1,'ann','admin'),(2,'bo','user')"
BENIGN = ["SELECT name FROM users WHERE id = 1", "SELECT * FROM users WHERE role = 'user' ORDER BY name",
          "SELECT COUNT(*) FROM users", "UPDATE users SET name = 'O''Brien' WHERE id = 2",
          "SELECT name FROM users WHERE name = 'union street'"]
ATTACKS = ["SELECT name FROM users WHERE id = 1 OR 1=1", "SELECT name FROM users WHERE name = '' OR 'a'='a'",
           "SELECT name FROM users WHERE id = 1 UNION SELECT user()", "SELECT name FROM users WHERE id = 1 AND SLEEP(5)",
           "SELECT name FROM users WHERE id = -1 UNION SELECT table_name FROM information_schema.tables"]


async def mysql(port, sql, host):
    """Run SQL with the container's own client; returns (exit code, error text, seconds)."""
    command = ["docker", "exec", "-i", "sqli-mysql", "mysql", f"-h{host}", f"-P{port}", "-uroot", "--protocol=tcp",
               "--ssl-mode=DISABLED", "--get-server-public-key", "--comments", "--force", "shop"]
    start = time.perf_counter()
    process = await asyncio.create_subprocess_exec(*command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                                   stderr=subprocess.PIPE)
    _, error = await asyncio.wait_for(process.communicate(sql.encode()), 600)
    return process.returncode, error.decode(errors="replace"), time.perf_counter() - start


async def through_proxy(guard):
    code, error, _ = await mysql(INSIDE, SETUP + ";", "127.0.0.1")
    assert code == 0, error
    server = await proxy.serve(guard, LISTEN, SERVER)
    async with server:
        out = {"cases": []}
        for label, queries in ((0, BENIGN), (1, ATTACKS)):
            for query in queries:
                code, error, _ = await mysql(LISTEN[1], f"/*sg endpoint=lookup session=e2e{label}*/ {query};",
                                             "host.docker.internal")
                blocked = "SemantiGuard" in error
                assert blocked or code == 0, f"{query!r} failed for another reason: {error}"
                out["cases"].append({"query": query, "attack": label, "blocked": blocked})
        times, inspect = [], guard.blocks

        async def timed(text):
            start = time.perf_counter()
            verdict = await inspect(text)
            if "session=bench" in text:
                times.append(1000 * (time.perf_counter() - start))
            return verdict

        guard.blocks = timed
        batch = "".join(f"/*sg endpoint=lookup session=bench*/ SELECT name FROM users WHERE id = {i};\n"
                        for i in range(1000))
        direct = (await mysql(INSIDE, batch, "127.0.0.1"))[2]
        _, error, proxied = await mysql(LISTEN[1], batch, "host.docker.internal")
        # ponytail: the two paths also differ by the container-to-host hop, so the difference is an upper bound.
        # What the proxy adds per statement (session store, features, model), timed inside the proxy.
        out["proxy_inspection"] = {"queries": len(times), "median_ms": float(np.median(times)),
                                   "p95_ms": float(np.percentile(times, 95)),
                                   "p99_ms": float(np.percentile(times, 99))}
        out["round_trip_ms_per_query"] = {"direct": direct, "through_proxy": proxied,
                                          "refused_of_1000": error.count("SemantiGuard")}
    out["attacks_blocked"] = sum(c["blocked"] for c in out["cases"] if c["attack"])
    out["benign_blocked"] = sum(c["blocked"] for c in out["cases"] if not c["attack"])
    return out


def latency(folder, device, queries):
    from .detector import Detector

    detector = Detector.load(folder, device)
    endpoints = ["lookup"] * len(queries)
    ctx = context.simulate(queries, endpoints, detector.length_stats)
    detector.score(queries[:5], endpoints[:5], ctx[:5])  # warm-up
    times = []
    for i, query in enumerate(queries):
        start = time.perf_counter()
        detector.score([query], endpoints[i:i + 1], ctx[i:i + 1])
        times.append(1000 * (time.perf_counter() - start))
    return {"queries": len(queries), "median_ms": float(np.median(times)), "p95_ms": float(np.percentile(times, 95)),
            "p99_ms": float(np.percentile(times, 99))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules-only", action="store_true")
    args = parser.parse_args()
    if args.rules_only:
        out = asyncio.run(through_proxy(proxy.Guard(None, on_failure="rules")))
        print(json.dumps(out, indent=2))
        return
    from .detector import Detector
    from .evaluate import MODEL_DIR

    guard = proxy.Guard(Detector.load(MODEL_DIR), proxy.RedisSessions(REDIS))
    guard.probability("select 1")
    out = asyncio.run(through_proxy(guard))
    frame = pd.read_csv(os.path.join("data", "dataset_seed0.csv"))
    sample = frame[frame.split == "test"]["query"].astype(str).sample(1000, random_state=0).tolist()
    out["hardware"] = {"gpu": torch.cuda.get_device_name() if torch.cuda.is_available() else None,
                       "cpu": platform.processor(), "torch_threads": torch.get_num_threads()}
    out["model_latency"] = {"cpu": latency(MODEL_DIR, "cpu", sample)}
    if torch.cuda.is_available():
        out["model_latency"]["gpu"] = latency(MODEL_DIR, "cuda", sample)
    with open(os.path.join("results", "e2e.json"), "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()

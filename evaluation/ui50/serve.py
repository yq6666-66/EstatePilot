"""Run an isolated, replay-only UI cohort against one built checkout."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess as sp
import sys
import time
import urllib.request
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[1]
roles = "ABCDE"


def run():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("output", type=Path, help="New directory for raw evidence")
    args.add_argument(
        "--source", type=Path, default=root, help="Tree with api and built web/dist"
    )
    args.add_argument("--port", type=int, default=18921)
    opt = args.parse_args()
    p, src = opt.output.resolve(), opt.source.resolve()
    index = (src / "web/dist/index.html").read_bytes()
    if not (src / "api/app/main.py").is_file():
        raise ValueError("Missing API source")
    p.mkdir(parents=True, exist_ok=False)
    manifest = {
        "firstPort": opt.port,
        "index": hashlib.sha256(index).hexdigest(),
        "runner": {
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(here.glob("*.cjs"))
        },
    }
    (p / "config.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    pwd = secrets.token_hex(24)

    def dk(*a):
        return sp.check_output(
            ["docker", *a], text=True, env={**os.environ, "POSTGRES_PASSWORD": pwd}
        ).strip()

    db = dk(
        "run",
        "--rm",
        "-d",
        "--pull=never",
        "-p",
        "127.0.0.1::5432",
        "-e",
        "POSTGRES_PASSWORD",
        "postgres:17-alpine",
    )
    procs = []
    clients = []
    try:
        port = dk("port", db, "5432/tcp").split(":")[-1]
        for _ in range(45):
            if not sp.call(
                [
                    "docker",
                    "exec",
                    db,
                    "pg_isready",
                    "-q",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "postgres",
                ]
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Postgres not ready")
        names = []
        for i, r in enumerate(roles):
            name = "ep_" + r.lower() + "_test"
            names.append(name)
            dk("exec", db, "createdb", "-U", "postgres", name)
            env = {
                **os.environ,
                "APP_ENV": "saas",
                "EP_INSTANCE": "test",
                "AI_MODE": "replay",
                "EP_PUBLIC": "0",
                "EP_PLATFORM_USERNAME": "operator",
                "EP_PLATFORM_PASSWORD": secrets.token_hex(24),
                "EP_MODEL_MASTER_KEY": secrets.token_hex(32),
                "EP_WEB_DIR": str(src / "web/dist"),
                "DATABASE_URL": f"postgresql+psycopg://postgres:{pwd}@127.0.0.1:{port}/{name}",
            }
            procs.append(
                sp.Popen(
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(opt.port + i),
                        "--no-access-log",
                    ],
                    env=env,
                    cwd=src / "api",
                )
            )
        for i, proc in enumerate(procs):
            url = f"http://127.0.0.1:{opt.port + i}"
            for _ in range(90):
                if proc.poll() is not None:
                    raise RuntimeError("test service stopped")
                try:
                    with urllib.request.urlopen(
                        url + "/api/v1/health", timeout=2
                    ) as res:
                        if res.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("Service startup timed out")
            with urllib.request.urlopen(url, timeout=3) as res:
                if res.read() != index:
                    raise RuntimeError("Unexpected web build")
        for role in roles:
            clients.append(
                sp.Popen(["node", str(here / "run.cjs"), role, "1", "10", str(p)])
            )
        results = [client.wait(timeout=600) for client in clients]
        counts = {}
        for role, name in zip(roles, names, strict=True):
            out = dk(
                "exec",
                db,
                "psql",
                "-U",
                "postgres",
                "-d",
                name,
                "-Atc",
                "SELECT count(*), count(DISTINCT id), (SELECT count(*) FROM public.ai_attempts) FROM public.ep_workspaces WHERE kind='trial'",
            )
            counts[role] = list(map(int, out.split("|")))
        (p / "audit.json").write_text(json.dumps(counts, indent=2), encoding="utf8")
        print(counts)
        if any(results) or any(row != [10, 10, 0] for row in counts.values()):
            raise SystemExit("Incomplete cohort or unexpected database counts")
    finally:
        for a in clients + procs:
            if a.poll() is None:
                a.terminate()
        for a in clients + procs:
            a.wait()
        dk("stop", db)


if __name__ == "__main__":
    run()

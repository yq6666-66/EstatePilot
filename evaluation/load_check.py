"""Bounded HTTP bursts against a newly created local PostgreSQL 17 test instance only."""

import asyncio
import json
import multiprocessing
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import httpx

API = Path(__file__).resolve().parents[1] / "api"
LOOPBACK = "127.0.0.1"
DB = "estatepilot_load_test"
LEVELS = (10, 50, 100)
ROUNDS = 3
ROUTES = ("/customers", "/customers/C-024", "/tasks")


@contextmanager
def database():
    # No remote daemon, registry pulls, shared volumes, ambient database URL or caller-supplied host.
    daemon = "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
    secret = secrets.token_hex(32)
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP") if k in os.environ}
    with tempfile.TemporaryDirectory() as config:

        def docker(*args, check=True):
            return subprocess.run(
                ["docker", "--config", config, "--host", daemon, *args],
                env={**env, "POSTGRES_PASSWORD": secret},
                check=check,
                capture_output=True,
                text=True,
                timeout=45,
            )

        cid = docker(
            "run",
            "--pull=never",
            "--rm",
            "-d",
            "--memory=384m",
            "-e",
            "POSTGRES_PASSWORD",
            "-e",
            f"POSTGRES_DB={DB}",
            "-p",
            f"{LOOPBACK}::5432",
            "postgres:17-alpine",
        ).stdout.strip()
        if not re.fullmatch("[a-f0-9]{64}", cid):
            raise RuntimeError("未取得新建容器的完整标识")
        try:
            mapping = docker("port", cid, "5432/tcp").stdout.strip()
            if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", mapping):
                raise RuntimeError("数据库未仅绑定回环地址")
            for _ in range(45):
                if (
                    docker(
                        "exec",
                        cid,
                        "pg_isready",
                        "-q",
                        "-h",
                        LOOPBACK,
                        "-U",
                        "postgres",
                        "-d",
                        DB,
                        check=False,
                    ).returncode
                    == 0
                ):
                    break
                time.sleep(1)
            else:
                raise RuntimeError("新建数据库未能就绪")
            version = docker(
                "exec", cid, "psql", "-U", "postgres", "-d", DB, "-XAtc", "SHOW server_version_num"
            ).stdout.strip()
            if not version.isdigit() or int(version) // 10000 != 17:
                raise RuntimeError("本检查仅使用 PostgreSQL 17")
            print(
                f"PostgreSQL {version}, Python {sys.version.split()[0]}, HTTPX {httpx.__version__}",
                flush=True,
            )
            yield f"postgresql+psycopg://postgres:{secret}@{mapping}/{DB}"
        finally:
            docker("stop", "--time", "5", cid)
            print("临时数据库容器已停止并自动移除", flush=True)


def thread_counts():
    counts = Counter()
    for frame in sys._current_frames().values():
        stack = set()
        while frame:
            stack.add((frame.f_globals.get("__name__"), frame.f_code.co_name))
            frame = frame.f_back
        if {
            ("app.db", "transaction"),
            ("sqlalchemy.pool.impl", "_do_get"),
            ("sqlalchemy.util.queue", "get"),
            ("threading", "wait"),
        } <= stack:
            counts["waiting_for_db_connection"] += 1
        elif ("anyio._backends._asyncio", "run") in stack and ("queue", "get") in stack:
            counts["idle_worker"] += 1
        elif ("app.db", "transaction") in stack:
            counts["other_transaction_work"] += 1
        else:
            counts["other"] += 1
    return counts


def database_counts(url):
    import psycopg

    # Keep the observer out of both the application connection pool and the result set.
    try:
        with psycopg.connect(url.replace("+psycopg", "", 1), autocommit=True, connect_timeout=2) as db:
            return dict(
                db.execute(
                    """SELECT state, count(*) FROM pg_stat_activity
                   WHERE datname = current_database() AND pid <> pg_backend_pid()
                     AND backend_type = 'client backend' GROUP BY state"""
                ).fetchall()
            )
    except psycopg.Error:
        return None


async def diagnose(app, url, marker):
    from anyio.to_thread import current_default_thread_limiter

    stats = current_default_thread_limiter().statistics()
    pool = app.state.engine.pool
    result = {
        "pending": marker,
        "threads": thread_counts(),
        "tokens_used": stats.borrowed_tokens,
        "tokens_total": stats.total_tokens,
        "queued": stats.tasks_waiting,
        "checked_out": pool.checkedout(),
        "pool_size": pool.size(),
        "overflow": pool.overflow(),
        "pg_states": await asyncio.to_thread(database_counts, url),
    }
    print(json.dumps(result), flush=True)


def serve(listener, url, instance, stop, probe):
    # Only the spawned worker sees these overrides.
    for name in list(os.environ):
        if name.startswith(("EP_", "PG", "DATABASE_")):
            del os.environ[name]
    os.environ.update(APP_ENV="test", DATABASE_URL=url, EP_INSTANCE=instance)
    sys.path.insert(0, str(API))
    import uvicorn
    from app.main import app

    async def run():
        # Publish aggregate counts, not per-request access records or exception traces.
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="critical", proxy_headers=False)
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        while not stop.is_set() and not task.done():
            if probe.poll():
                await diagnose(app, url, probe.recv())
            await asyncio.sleep(0.1)
        server.should_exit = True
        await task

    asyncio.run(run())


def valid(path, data):
    if path == "/customers/C-024":
        return isinstance(data, dict) and data.get("id") == "C-024" and data.get("owner_id") == "zhou"
    expected = 6 if path == "/customers" else 5
    return (
        isinstance(data, list)
        and len(data) == expected
        and all(isinstance(row, dict) and row.get("owner_id") == "zhou" for row in data)
    )


async def fetch(client, path):
    start = time.perf_counter_ns()
    try:
        response = await asyncio.wait_for(client.get(path), timeout=15)
        elapsed = (time.perf_counter_ns() - start) / 1_000_000
        if response.status_code != 200:
            return None, f"HTTP {response.status_code}"
        if not valid(path, response.json()):
            return None, "响应校验失败"
        return elapsed, None
    except (httpx.HTTPError, TimeoutError, ValueError) as exc:
        return None, type(exc).__name__


async def measure(client, path, concurrency, probe):
    samples, errors = [], Counter()
    for number in range(1, ROUNDS + 1):
        tasks = [asyncio.create_task(fetch(client, path)) for _ in range(concurrency)]
        for delay, elapsed in ((3, 3), (5, 8)):
            _, pending = await asyncio.wait(tasks, timeout=delay)
            if not pending:
                break
            probe.send(
                {
                    "path": path,
                    "concurrency": concurrency,
                    "round": number,
                    "seconds": elapsed,
                    "count": len(pending),
                }
            )
        results = await asyncio.gather(*tasks)
        for elapsed, error in results:
            if error:
                errors[error] += 1
            else:
                samples.append(elapsed)
    samples.sort()
    n = len(samples)

    def percentile(p):
        return round(samples[(p * n - 1) // 100], 1) if n else None

    result = {
        "path": path,
        "concurrency": concurrency,
        "success": n,
        "errors": errors,
        "p50_ms": percentile(50),
        "p95_ms": percentile(95),
    }
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return errors.total()


async def check(port, instance, worker, probe):
    limits = httpx.Limits(max_connections=max(LEVELS), max_keepalive_connections=max(LEVELS))
    async with httpx.AsyncClient(
        base_url=f"http://{LOOPBACK}:{port}/api/v1",
        limits=limits,
        trust_env=False,
        timeout=12,
    ) as client:
        for _ in range(60):
            if not worker.is_alive():
                raise RuntimeError("临时 API 进程退出")
            try:
                health = (await client.get("/health", timeout=1)).raise_for_status().json()
                break
            except httpx.TransportError:
                await asyncio.sleep(0.25)
        else:
            raise RuntimeError("临时 API 未能就绪")
        if (health["instance"], health["env"], health["database"], health["listings"]) != (
            instance,
            "test",
            "postgresql",
            300,
        ):
            raise RuntimeError("临时副本身份或种子数据不匹配")
        (await client.post("/sessions", json={"user_id": "zhou"})).raise_for_status()
        for path in ROUTES:
            _, error = await fetch(client, path)
            if error:
                raise RuntimeError(f"预热失败 {path} {error}")
        failures = 0
        for level in LEVELS:
            for path in ROUTES:
                failures += await measure(client, path, level, probe)
        return failures


def main():
    ctx = multiprocessing.get_context("spawn")
    instance = "load-" + secrets.token_hex(8)
    with socket.socket() as listener, database() as url:
        listener.bind((LOOPBACK, 0))
        stop = ctx.Event()
        receive, send = ctx.Pipe(duplex=False)
        worker = ctx.Process(target=serve, args=(listener, url, instance, stop, receive))
        worker.start()
        try:
            return asyncio.run(check(listener.getsockname()[1], instance, worker, send))
        finally:
            stop.set()
            worker.join(10)
            if worker.is_alive():
                worker.terminate()
                worker.join()
            receive.close()
            send.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(1 if main() else 0)

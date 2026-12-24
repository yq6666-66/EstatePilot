"""仅在本机试点新建五个游客空间，分轮并发读取，保存无身份信息的记录。"""

import asyncio
import json
from collections import Counter
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter_ns

import httpx

BASE = "http://127.0.0.1:8090/api/v1/"
GUESTS, ROUNDS = 5, 20
ROUTES = ("customers", "customers/C-024", "tasks", "portal")
TASK_CUSTOMERS = {"C-011", "C-012", "C-017", "C-019", "C-022"}


def identity(data):
    fields = (data["active"], data["principal"], data["context"])
    (space,) = data["spaces"]
    if not (
        data["guest"] is True
        and data["platform"] is False
        and all(isinstance(value, str) and value for value in fields)
        and space["id"] == data["active"]
        and space["kind"] == "trial"
        and space["admin"] is False
    ):
        raise ValueError("游客空间不符合预期")
    return fields


def valid(route, data, expected):
    if route == "portal":
        return identity(data) == expected
    if route == "customers/C-024":
        return (
            data["id"] == "C-024"
            and data["owner_id"] == "zhou"
            and data["version"] == 2
            and data["profile"]["target"] == 3000
        )
    if not isinstance(data, list) or not all(row["owner_id"] == "zhou" for row in data):
        return False
    if route == "customers":
        return len(data) == 6 and {row["id"] for row in data} == TASK_CUSTOMERS | {"C-024"}
    return len(data) == 5 and {row["customer_id"] for row in data} == TASK_CUSTOMERS


async def read(client, route, expected):
    start = perf_counter_ns()
    try:
        async with asyncio.timeout(15):
            response = await client.get(route)
        elapsed = round((perf_counter_ns() - start) / 1e6, 2)
        if response.status_code != 200:
            return f"HTTP {response.status_code}"
        if valid(route, response.json(), expected):
            return elapsed
    except (httpx.HTTPError, TimeoutError) as exc:
        return type(exc).__name__
    except (ValueError, TypeError, KeyError):
        pass
    return "响应校验失败"


def summary(values):
    samples = sorted(value for value in values if isinstance(value, float))
    n = len(samples)
    return {
        "requests": len(values),
        "success": n,
        "success_pct": round(100 * n / len(values), 2),
        "errors": Counter(value for value in values if isinstance(value, str)),
        "p50_ms": samples[(50 * n - 1) // 100] if n else None,
        "p95_ms": samples[(95 * n - 1) // 100] if n else None,
    }


async def main():
    guests = []
    async with AsyncExitStack() as stack:
        for _ in range(GUESTS):
            client = await stack.enter_async_context(
                httpx.AsyncClient(base_url=BASE, trust_env=False, follow_redirects=False, timeout=15)
            )
            response = await client.post("portal/guest", json={})
            if response.status_code != 200 or response.json().get("ok") is not True:
                raise SystemExit(f"游客创建未通过，HTTP {response.status_code}，停止且不重试")
            expected = identity((await client.get("portal")).raise_for_status().json())
            if any(set(old) & set(expected) for _, old in guests):
                raise SystemExit("游客空间、身份或上下文重复，停止")
            client.headers["X-EP-Context"] = expected[2]
            guests.append((client, expected))

        started = datetime.now(UTC)
        rows = []
        for i in range(ROUNDS):
            route = ROUTES[i % len(ROUTES)]
            values = await asyncio.gather(*(read(client, route, expected) for client, expected in guests))
            rows.append({"route": route, "samples_ms_or_error": values})

    def totals(path=None):
        return summary(
            [v for row in rows if path in (None, row["route"]) for v in row["samples_ms_or_error"]]
        )

    result = {
        "start_utc": started.isoformat(),
        "distinct_guest_spaces": len(guests),
        "rounds": ROUNDS,
        "overall": totals(),
        "routes": {route: totals(route) for route in ROUTES},
        "samples": rows,
    }
    path = Path(__file__).with_name(started.strftime("guest-reads-%Y%m%dT%H%M%SZ.json"))
    with path.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(path.name, result["overall"])
    return int(bool(result["overall"]["errors"]))


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"初始化失败，{type(exc).__name__}，停止且不重试") from None

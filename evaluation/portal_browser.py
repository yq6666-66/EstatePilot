"""Run the enterprise browser journey against the temporary local PostgreSQL in test.ps1."""

import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]


def main():
    url = os.environ["EP_TEST_PORTAL_URL"]
    target = make_url(url)
    if target.host != "127.0.0.1" or target.database != "ep_portal_test" or target.query:
        raise RuntimeError("仅使用 test.ps1 分配的本机企业浏览器测试库")
    os.environ.update(
        APP_ENV="saas",
        EP_INSTANCE="test",
        AI_MODE="replay",
        EP_PUBLIC="0",
        EP_PLATFORM_USERNAME="operator",
        EP_PLATFORM_PASSWORD=secrets.token_hex(24),
        EP_MODEL_MASTER_KEY=secrets.token_hex(32),
        EP_TRIAL_LIMIT="1" if os.getenv("EP_PORTAL_FULL") == "1" else "6",
        EP_WEB_DIR=str(ROOT / "web" / "dist"),
        DATABASE_URL=url,
    )
    sys.path.insert(0, str(ROOT / "api"))
    from app.ai import compatible
    from app.ai.center_ledger import Reply

    # No probe can leave this throwaway application. The production Docker
    # context excludes evaluation/ and never installs this fixture.
    def local_probe(base_url, key, spec):
        assert base_url == "https://gateway.invalid/v1" and key.isalnum()
        assert spec.task == "probe" and spec.model == "demo/qa:chat"
        return lambda: Reply("OK", 18, 1)

    compatible.prepare = local_probe
    config = uvicorn.Config("app.main:app", log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 45
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("企业浏览器测试服务未就绪")
                time.sleep(0.1)
            env = os.environ.copy()
            env.pop("EP_MODEL_MASTER_KEY", None)
            env["EP_BROWSER_MODEL_FIXTURE"] = "1"
            env["EP_PORTAL_URL"] = f"http://127.0.0.1:{sock.getsockname()[1]}"
            subprocess.run(["node", "web/scripts/portal-check.mjs"], check=True, env=env, cwd=ROOT, timeout=240)
        finally:
            server.should_exit = True
            worker.join(15)


if __name__ == "__main__":
    main()

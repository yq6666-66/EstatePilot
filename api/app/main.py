"""Run locally with uv run uvicorn app.main:app from api/."""

import asyncio
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError

from app import actions, core, portal, readmodels, sharing
from app.ai import center
from app.common import uid
from app.db import PG_REQUEST_LIMIT, create_db_engine, initialize, settings


async def admit(request, call_next):
    """Queue before entering the synchronous DB dependencies, never inside a worker thread."""
    gate = getattr(request.app.state, "db_slots", None)
    if gate is None or not request.url.path.startswith("/api/"):
        return await call_next(request)
    try:
        async with asyncio.timeout(8):
            await gate.acquire()
    except TimeoutError:
        message = "服务繁忙，请稍后重试。本次请求尚未执行。"
        return JSONResponse(
            {"detail": message, "message": message, "trace_id": request.state.trace_id},
            status_code=503,
            headers={"Retry-After": "2"},
        )
    try:
        # Function-scoped dependencies commit or roll back before the response starts.
        return await call_next(request)
    finally:
        gate.release()


def create_app():
    async def reclaim(engine):
        from sqlalchemy.orm import Session

        def sweep():
            with Session(engine) as db, db.begin():
                portal.cleanup(db)

        while True:
            with suppress(OperationalError):
                await asyncio.to_thread(sweep)
            await asyncio.sleep(900)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg = settings()
        engine = create_db_engine(cfg)
        app.state.engine = engine
        app.state.config = cfg
        app.state.db_slots = (
            asyncio.BoundedSemaphore(PG_REQUEST_LIMIT) if engine.dialect.name == "postgresql" else None
        )
        try:
            initialize(engine, cfg)
            job = asyncio.create_task(reclaim(engine)) if cfg.env == "saas" else None
            try:
                yield
            finally:
                if job:
                    job.cancel()
                    with suppress(asyncio.CancelledError):
                        await job
        finally:
            engine.dispose()

    app = FastAPI(
        title="EstatePilot · 房产经纪业务助手",
        version="0.5.0",
        lifespan=lifespan,
        docs_url=None if os.getenv("EP_PUBLIC") == "1" else "/docs",
        redoc_url=None,
        openapi_url=None if os.getenv("EP_PUBLIC") == "1" else "/openapi.json",
    )

    @app.middleware("http")
    async def trace(request: Request, call_next):
        request.state.trace_id = uid("trace")
        if request.app.state.config.env == "saas":
            path = request.scope["path"].rstrip("/")
            if path == "/api/v1/health":
                from sqlalchemy import text

                def ping():
                    with request.app.state.engine.connect() as c:
                        c.execute(text("SELECT 1 FROM public.ep_workspaces LIMIT 1"))

                try:
                    await asyncio.to_thread(ping)
                except OperationalError:
                    return error(request, 503, "数据库暂时不可用")
                return JSONResponse({"status": "ok", "env": "saas"})
            if path == "/api/v1/sessions" or path == "/api/v1/session" and request.method == "DELETE":
                return error(request, 403, "请从企业登录入口访问")
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                origin = request.headers.get("origin")
                if origin and origin not in {
                    "https://" + request.headers["host"],
                    "http://" + request.headers["host"],
                }:
                    return error(request, 403, "请在本站提交")
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return error(request, 403, "请从工作台提交")
        response = await admit(request, call_next)
        response.headers["X-Trace-Id"] = request.state.trace_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def error(request, status, msg):
        return JSONResponse(
            {"detail": msg, "message": msg, "trace_id": request.state.trace_id}, status_code=status
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return error(request, 422, "请检查必填字段、格式和数据范围")

    @app.exception_handler(HTTPException)
    async def rejected(request, exc):
        return error(request, exc.status_code, exc.detail)

    @app.exception_handler(ValueError)
    async def malformed(request, exc):
        return error(request, 422, str(exc))

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return error(request, 409, "写入冲突，请查询原回执并核对最新状态")

    @app.exception_handler(OperationalError)
    async def unknown(request, exc):
        return error(request, 503, "数据库暂时不可用，请查询原操作回执")

    for module in (core, actions, readmodels, portal, sharing, center):
        app.include_router(module.router, prefix="/api/v1")
    if os.getenv("EP_WEB_DIR"):
        import mimetypes

        from fastapi.staticfiles import StaticFiles

        # Windows file associations can map .js to text/plain. ES modules need a JS MIME type.
        mimetypes.add_type("text/javascript", ".js")
        app.mount("/", StaticFiles(directory=os.environ["EP_WEB_DIR"], html=True), name="web")
    return app


app = create_app()

"""Environment isolation, startup migration and single-store transaction boundaries."""

import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi import Request
from sqlalchemy import Connection, Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
PG_POOL_SIZE = 5
PG_OVERFLOW = 10
# Headroom for the cleanup worker, authentication counters and readiness checks.
PG_REQUEST_LIMIT = PG_POOL_SIZE + PG_OVERFLOW - 3


@dataclass(frozen=True)
class Settings:
    env: str
    url: str


def settings() -> Settings:
    env = os.environ.get("APP_ENV", "demo")
    if env not in {"development", "demo", "test", "evaluation", "saas"}:
        raise ValueError("APP_ENV 无效")
    url = os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT.as_posix()}/.data/{env}.db"
    if url.startswith(("postgresql://", "postgres://")):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    if env == "saas" and make_url(url).get_backend_name() != "postgresql":
        raise ValueError("企业环境需要独立 PostgreSQL DATABASE_URL")
    if make_url(url).get_backend_name() not in {"sqlite", "postgresql"}:
        raise ValueError("仅支持 PostgreSQL 或本机 SQLite 演示")
    return Settings(env, url)


def create_db_engine(cfg: Settings) -> Engine:
    if make_url(cfg.url).get_backend_name() == "sqlite":
        file = make_url(cfg.url).database
        if not file or file == ":memory:":
            raise ValueError("SQLite 使用独立文件保存演示或测试数据")
        Path(file).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(cfg.url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(engine, "connect")
        def configure(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        return engine
    return create_engine(
        cfg.url,
        pool_pre_ping=True,
        pool_size=PG_POOL_SIZE,
        max_overflow=PG_OVERFLOW,
        connect_args={"connect_timeout": 8},
    )


def guard_database(conn: Connection, cfg: Settings) -> None:
    if conn.dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(28052401)"))
    else:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    tables = set(inspect(conn).get_table_names())
    if not tables:
        return
    if "environment" not in tables or "alembic_version" not in tables:
        raise RuntimeError("拒绝初始化已有未标记数据的数据库")
    mark = conn.execute(text("SELECT name FROM environment WHERE id=1")).scalar_one_or_none()
    if mark != cfg.env:
        raise RuntimeError("数据库环境标记不匹配，禁止迁移或初始化")


def initialize(engine: Engine, cfg: Settings):
    if cfg.env == "saas":
        from app.saas import registry_init

        return registry_init(engine)
    from app.models import Environment
    from app.seed import seed

    with engine.begin() as conn:
        guard_database(conn, cfg)
        ac = Config(str(ROOT / "alembic.ini"))
        ac.attributes["connection"] = conn
        ac.attributes["env"] = cfg.env
        command.upgrade(ac, "head")
        with Session(conn) as session:
            mark = session.get(Environment, 1)
            if mark is None or mark.name != cfg.env:
                raise RuntimeError("数据库环境标记不匹配")
            if cfg.env in {"demo", "development", "test"}:
                seed(session)
            session.commit()


def transaction(request: Request) -> Iterator[Session]:
    """A request sees the latest tenant state; a short write transaction serializes its checks."""
    engine = request.app.state.engine
    if request.app.state.config.env == "saas":
        from app.saas import connection

        yield from connection(request, "business")
        return
    with Session(engine, expire_on_commit=False) as session:
        read_only = request.method in {"GET", "HEAD", "OPTIONS"} or request.url.path.endswith("/suggestions")
        if read_only:
            if engine.dialect.name == "sqlite":
                session.connection().exec_driver_sql("BEGIN")
            else:
                session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        else:
            if engine.dialect.name == "sqlite":
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            else:
                session.execute(text("SELECT id FROM environment WHERE id=1 FOR UPDATE"))
        session.info["cfg"] = request.app.state.config
        session.info["trace_id"] = request.state.trace_id
        yield session
        session.commit()

"""Stable synthetic records. Reopening a database never resets business changes."""

from sqlalchemy import select

from app.ai import analyze, examples
from app.common import capture, parse
from app.domain import listings, validate_profile
from app.models import Account, Customer, Listing, Task


def seed(db):
    for key, name, role in [
        ("zhou", "周宁", "agent"),
        ("xu", "许然", "agent"),
        ("manager", "沈知远", "manager"),
        ("evaluator", "评估员", "evaluator"),
    ]:
        if not db.get(Account, key):
            db.add(Account(id=key, name=name, role=role))
    existing = set(db.scalars(select(Listing.id)))
    db.add_all(Listing(id=home["id"], data=home) for home in listings() if home["id"] not in existing)
    db.flush()
    first = next(e["text"] for e in examples() if e["id"] == "first")
    for key, name, owner, day, stage, profile, note, task, due in [
        ("C-024", "林女士", "zhou", 23, "需求确认中", None, first, None, None),
        (
            "C-019",
            "陈先生",
            "zhou",
            21,
            "持续跟进",
            {"target": 3500, "rooms": 2, "metro": True},
            "想在北岸区看看两居，离地铁近一些。",
            "跟进两居备选房源",
            "24T17:00",
        ),
        (
            "C-022",
            "苏女士",
            "zhou",
            22,
            "房源匹配中",
            {"target": 2400, "rooms": 1, "area": "东林区"},
            "想在东林区租一居，预算两千四。",
            "确认入住日期",
            "25T14:30",
        ),
        (
            "C-012",
            "吴女士",
            "zhou",
            19,
            "需求确认中",
            {"target": 3500, "rooms": 2, "area": "云港区"},
            "在云港区找两居，入住时间还要和室友商量。",
            "确认入住日期",
            "25T09:00",
        ),
        (
            "C-017",
            "方先生",
            "zhou",
            20,
            "房源匹配中",
            {"target": 4100, "rooms": 2, "cat": True},
            "两居室，猫一定跟我住。",
            "联系房东核实宠物政策",
            "25T10:30",
        ),
        (
            "C-011",
            "陶女士",
            "zhou",
            18,
            "持续跟进",
            {"target": 4300, "rooms": 3, "metro": True},
            "优先考虑离地铁近一些的三居室。",
            "准备带看资料",
            "25T11:00",
        ),
        (
            "C-020",
            "梁先生",
            "xu",
            21,
            "需求确认中",
            {"target": 4300, "rooms": 3},
            "找个三居室，预算四千三左右。",
            "确认房东是否接受宠物",
            "24T18:00",
        ),
        (
            "C-023",
            "杨女士",
            "xu",
            23,
            "持续跟进",
            {"target": 2800, "rooms": 1},
            "一居室，两千八左右。",
            "核实物业费",
            "25T12:00",
        ),
    ]:
        if db.get(Customer, key):
            continue
        t = parse(f"2026-12-{day}T09:10:00+08:00")
        c = Customer(
            id=key,
            name=name,
            owner_id=owner,
            created_at=t,
            stage=stage,
            version=2 if profile is None else 1,
            profile=analyze(first, {}, "replay")["profile"] if profile is None else validate_profile(profile),
        )
        db.add(c)
        db.flush()
        snap = {"profile": c.profile, "stage": stage, "owner_id": owner, "version": c.version}
        if task:
            row = Task(
                id="T-" + key[2:],
                customer_id=c.id,
                owner_id=owner,
                due_at=parse("2026-12-" + due + ":00+08:00"),
                title=task,
            )
            db.add(row)
            db.flush()
            snap["task"] = {
                "id": row.id,
                "due_at": row.due_at.isoformat(),
                "status": row.status,
                "owner_id": owner,
            }
        capture(db, c, owner, "seed", note, snap, at=t)

"""Validate the same intent at preview and commit inside one tenant transaction."""

import re

from sqlalchemy import or_, select

from app import sharing
from app.common import (
    LOCAL,
    capture,
    check_scope,
    clock,
    customer,
    iso,
    listing,
    parse,
    require,
    uid,
    utc,
)
from app.core import check_notes, draft_for, eligible, match_ready, read_list
from app.models import (
    Account,
    Appointment,
    Customer,
    Handoff,
    Message,
    Operation,
    Source,
    Task,
    Visit,
    VisitDraft,
)
from app.readmodels import encode, outstanding, snapshot

DECISIONS = {"handoff.withdraw", "handoff.return", "handoff.accept"}

# A saved contact note can address several independent field groups. Only close
# those whose values were actually changed. Explicit unchanged decisions are separate.
GROUP_FIELDS = {
    "budget": {"target", "max_rent"},
    "rooms": {"rooms", "rooms_required"},
    "cat": {"cat", "cat_count"},
    "commute": {"commute", "transport"},
    "destination": {"destination"},
    "exception": {"exception"},
}


def still_pending(source, changed):
    return [
        group
        for group in source.pending
        if not (changed if group == "all" else changed.intersection(GROUP_FIELDS.get(group, ())))
    ]


def target(db, user, action, cid, p, version, op=None):
    if action in DECISIONS:
        h = db.get(Handoff, p["handoff_id"])
        check_scope(h and (h.from_id if action == "handoff.withdraw" else h.to_id) == user.id)
        check_scope(not cid or cid == h.customer_id)
        c = db.get(Customer, h.customer_id)
        check_scope(c)
        require(h.status == "pending" and h.from_id == c.owner_id, "交接已失效或已处理，请刷新列表", 409)
        if action != "handoff.withdraw":
            check_scope(sharing.eligible_agent(db, c.store, user))
        return c
    if action == "profile.save" and not cid:
        return None
    require(version is not None, "请核对当前客户版本")
    if db.info.get("tenant"):
        c = db.get(Customer, cid) if cid else None
        if c and c.owner_id != user.id:
            sharing.delegated(db, c, user, action, op)
            # A delegated profile edit must not silently act on the owner's
            # private drafts or unread source notes.
            if action == "profile.save":
                check_scope(not p["draft_id"] and not p["source_ids"])
            require(c.version == version, "客户档案已更新，请刷新后重新核对", 409)
            return c
    return customer(db, user, cid, version)


def lookup(db, model, c, rid):
    obj = db.get(model, rid)
    check_scope(obj and obj.customer_id == c.id)
    return obj


def free_slot(db, c, owner, lid, start, end, skip=None):
    conflict = db.scalar(
        select(Appointment.id).where(
            Appointment.id != skip,
            Appointment.status == "scheduled",
            Appointment.start_at < end,
            Appointment.end_at > start,
            or_(
                Appointment.owner_id == owner, Appointment.customer_id == c.id, Appointment.listing_id == lid
            ),
        )
    )
    require(not conflict, "经纪人、房源或客户的预约时段冲突，请重新选时", 409)


def time_label(t):
    return utc(t).astimezone(LOCAL).strftime("%m月%d日 %H:%M")


def appointment_details(db, c, action, p):
    apt = None
    if action != "appointment.create":
        apt = lookup(db, Appointment, c, p["appointment_id"])
        require(apt.status == "scheduled" and utc(apt.start_at) > clock(db), "预约已取消或已开始", 409)
        if action == "appointment.cancel":
            return (
                apt,
                None,
                f"取消 {listing(db, apt.listing_id).data['name']} {time_label(apt.start_at)} 的预约",
            )
    lid = apt.listing_id if apt else p["listing_id"]
    home = eligible(db, c, lid)
    start, end = parse(p["start_at"]), parse(p["end_at"])
    require(
        clock(db) < start < end and not (start.second or start.microsecond),
        "请核对未来预约起止时间，开始时刻需精确到分钟",
    )
    text = p["agreement"].replace("：", ":")
    local = start.astimezone(LOCAL)
    stamp = local.strftime("%H:%M")
    marker = home["name"] if home["name"] in text else lid
    phrases = re.split(r"[,，、。;；\n]", text)
    stamps = re.findall(r"(?<!\d)\d{1,2}:\d\d(?!\d)", text)

    def correct(part):
        return marker in part and any(
            t.zfill(5) == stamp for t in re.findall(r"(?<!\d)\d{1,2}:\d\d(?!\d)", part)
        )

    require(
        (any(correct(part) for part in phrases) or len(stamps) == 1 and correct(text))
        and not re.search(
            r"待定|可能|再定|不确定|未定|再说|再确认|未确认|待确认|不能|不去|还没|不看|不同意|取消|不方便|暂未|尚未|没有确认|没确定|没答复|未同意|拒绝|放弃|不约|[?？]",
            text,
        ),
        f"请填入客户已明确同意{home['name']}和开始时间 {stamp} 的依据",
    )
    # Only a labelled reply timestamp can be metadata. The quoted appointment
    # still needs its own day, and every date in the reply must match.
    reply = re.match(
        r"^\s*(?:模拟)?客户(?:于)?\s*(?:(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]\s*)?"
        r"(?:星期|周)[一二三四五六日天]\s*回复\s*:\s*",
        text,
    )
    body = text[reply.end() :] if reply else text
    days = re.findall(r"(?:星期|周)([一二三四五六日天])", body)
    dates = re.findall(r"(?<![\d:])(?:(\d{4})[-/年])?(\d{1,2})[月/\-](\d{1,2})(?![\d:])(?:日|号)?", body)
    require(
        (not reply or bool(days or dates))
        and all(day.replace("天", "日") == "一二三四五六日"[local.weekday()] for day in days)
        and all(
            (int(y or local.year), int(m), int(d)) == (local.year, local.month, local.day)
            for y, m, d in dates
        ),
        "客户确认的日期与预约日期不符",
    )
    free_slot(db, c, c.owner_id, lid, start, end, apt.id if apt else None)
    return (
        apt,
        {"start_at": start, "end_at": end, "agreement": text, "listing_id": lid},
        f"{'改期' if apt else '预约'} {home['name']} {time_label(start)} 至 {time_label(end)}",
    )


def validate(db, user, c, action, p):
    if action == "profile.save":
        if p["draft_id"]:
            d = draft_for(db, user, p["draft_id"])
            require(d.revision == p.get("draft_revision"), "草稿已变化，请从工作台重新打开并核对", 409)
            require(
                d.status == "open"
                and d.customer_id == (c.id if c else None)
                and d.version == (c.version if c else 0),
                "档案、客户或草稿已变化，请重新核对",
                409,
            )
            require(d.source.strip() == p["text"].strip(), "原话有变更，请重新生成草稿", 409)
        for sid in p["source_ids"]:
            check_scope(c)
            src = lookup(db, Source, c, sid)
            require(src.pending and src.text in p["text"], "本次原话与待核实来源不符，请重新核对", 409)
        return ("更新" if c else "新建") + p["name"] + "的客户档案，不创建提醒、预约或消息"
    if action == "stage.set":
        return f"客户阶段从{c.stage}改为{p['stage']}，原因是{p['reason']}"
    if action == "source.register":
        require(parse(p["occurred_at"]) <= clock(db), "回复时间不能在未来")
        return "登记客户新回复，原交接和受影响依据将失效"
    if action == "source.review":
        src = lookup(db, Source, c, p["source_id"])
        require(set(p["paths"]) <= set(src.pending), "复核范围已改变", 409)
        return "保留待问项" if p["decision"] == "pending" else "核实本次回复不改变指定条件"
    if action.startswith("task."):
        if action != "task.create":
            task = lookup(db, Task, c, p["task_id"])
            require(task.status == "pending", "任务已完成或取消", 409)
            if action in {"task.complete", "task.cancel"}:
                return ("完成" if action == "task.complete" else "取消") + f"提醒「{task.title}」"
        due = parse(p["due_at"])
        require(due > clock(db), "提醒时间须晚于当前门店时间")
        for key in ("requested_by_at", "promised_by_at"):
            if p[key]:
                parse(p[key])
        return f"{time_label(due)} 提醒{user.name}「{p['title']}」"
    if action == "communication.create":
        return "仅登记已发生的沟通，不发送消息"
    if action == "message.send":
        match_ready(db, c)
        if p["listing_ids"]:
            selected = read_list(c.id, db, user)["listing_ids"]
            require(set(p["listing_ids"]) <= set(selected), "推荐清单已变化，请重新核实", 409)
            for lid in p["listing_ids"]:
                eligible(db, c, lid)
        recipient = c.name if c.owner_id == user.id else f"共享客户 · {c.id[-4:]}"
        return f"写入{recipient}的模拟发件箱，不会联系真实客户"
    if action.startswith("appointment."):
        return appointment_details(db, c, action, p)[2]
    if action == "visit.create":
        check_notes(db, c.id, user.id, p.get("draft_revision", 0))
        require(parse(p["visited_at"]) <= clock(db), "带看时间晚于门店时钟，请先核对实际带看时刻")
        ids = [i["listing_id"] for i in p["items"]]
        require(len(ids) == len(set(ids)), "同一场次请按房源合并反馈")
        names = "、".join(listing(db, i).data["name"] for i in ids)
        return f"保存一场带看记录，逐套登记{names}的反馈"
    if action == "handoff.create":
        match_ready(db, c)
        other = db.get(Account, p["to_id"])
        check_scope(sharing.eligible_agent(db, c.store, other) and other.id != user.id)
        require(
            not db.scalar(select(Handoff.id).where(Handoff.customer_id == c.id, Handoff.status == "pending")),
            "已有待接收交接，请先撤回或等待接手",
            409,
        )
        return f"向{other.name}发起交接，接收前仍由{user.name}负责"
    if action in DECISIONS:
        h = db.get(Handoff, p["handoff_id"])
        if action == "handoff.withdraw":
            return "撤回本次交接，责任保持不变"
        if action == "handoff.return":
            require(p["reason"], "请填写退回理由")
            return "退回本次交接，原负责人继续处理"
        require(
            h.snapshot_version == c.business_version and h.snapshot == snapshot(db, c),
            "交接快照已过期，请重新发起",
            409,
        )
        for apt in outstanding(db, c)[1]:
            free_slot(db, c, user.id, apt.listing_id, utc(apt.start_at), utc(apt.end_at), apt.id)
        return "接收客户、全部未完成任务与未来预约"
    raise ValueError("无效操作")


def apply(db, user, c, op):
    action, p = op.action, op.payload
    summary = op.summary
    t = clock(db)
    data = {}
    result = {}
    kind = action
    if action == "profile.save":
        previous = c.profile if c else {}
        if not c:
            kind = "profile.new"
            c = Customer(
                id=uid("C"),
                name=p["name"],
                version=1,
                owner_id=user.id,
                store=user.store,
                created_at=t,
                profile=p["profile"],
                stage="需求确认中",
            )
            db.add(c)
            db.flush()
            op.customer_id = c.id
        else:
            c.version += 1
            c.name = p["name"]
            c.profile = p["profile"]
        if p["draft_id"]:
            draft = draft_for(db, user, p["draft_id"])
            draft.status = "saved"
            draft.customer_id = c.id
            data["edited_paths"] = [
                key for key, v in c.profile.items() if draft.initial["profile"].get(key) != v
            ]
            if draft.mode == "live":
                from app.readmodels import review_fields

                data["live_fields"] = review_fields(draft.initial, draft.source, previous, c.profile)
        changed = {key for key, value in c.profile.items() if previous.get(key) != value}
        data.update(changed_paths=sorted(changed), source_ids=p["source_ids"])
        for sid in p["source_ids"]:
            src = db.get(Source, sid)
            src.pending = still_pending(src, changed)
        data["profile"] = c.profile
        summary = f"档案 v{c.version} · " + (p["text"] or "手工更新客户需求")
        result.update(version=c.version, customer_id=c.id)
    elif action == "stage.set":
        c.stage = p["stage"]
        result["stage"] = c.stage
    elif action == "source.register":
        src = Source(
            id=uid("SRC"),
            customer_id=c.id,
            text=p["text"],
            pending=p["affected_paths"],
            occurred_at=parse(p["occurred_at"]),
        )
        db.add(src)
        result["source_id"] = src.id
        summary = p["text"]
    elif action == "source.review":
        src = db.get(Source, p["source_id"])
        if p["decision"] == "unchanged":
            src.pending = [k for k in src.pending if k not in p["paths"]]
        result["pending"] = src.pending
        summary += " · " + p["reason"]
    elif action.startswith("task."):
        if action == "task.create":
            task = Task(id=uid("T"), owner_id=user.id, customer_id=c.id)
            db.add(task)
        else:
            task = db.get(Task, p["task_id"])
            task.revision += 1
        if action in {"task.create", "task.update"}:
            task.title = p["title"]
            task.due_at = parse(p["due_at"])
            task.requested_by_at = parse(p["requested_by_at"]) if p["requested_by_at"] else None
            task.promised_by_at = parse(p["promised_by_at"]) if p["promised_by_at"] else None
        else:
            task.status = "completed" if action == "task.complete" else "cancelled"
        db.flush()
        data["task"] = encode(db, task)
        result.update(task_id=task.id, status=task.status, version=task.revision)
    elif action == "message.send":
        m = Message(
            id=uid("MSG"), customer_id=c.id, owner_id=user.id, sent_at=t, text=p["text"], action_id=op.id
        )
        db.add(m)
        result.update(message_id=m.id, simulated=True)
        summary = "模拟发件 · " + m.text
    elif action == "communication.create":
        summary = "已登记沟通 · " + p["text"]
    elif action.startswith("appointment."):
        apt, fields, _ = appointment_details(db, c, action, p)
        if apt is None:
            # The actor may hold temporary scheduling permission; the owner keeps responsibility.
            apt = Appointment(id=uid("APT"), owner_id=c.owner_id, customer_id=c.id, action_id=op.id, **fields)
            db.add(apt)
        else:
            apt.revision += 1
            if fields:
                for k, v in fields.items():
                    setattr(apt, k, v)
            else:
                apt.status = "cancelled"
        db.flush()
        data["appointment"] = encode(db, apt)
        result.update(appointment_id=apt.id, version=apt.revision, simulated=True)
    elif action == "visit.create":
        notes = check_notes(db, c.id, user.id, p.get("draft_revision", 0))
        if notes:
            notes.content = {}
        items = [
            dict(**item, listing_name=listing(db, item["listing_id"]).data["name"]) for item in p["items"]
        ]
        visit = Visit(
            id=uid("V"), owner_id=user.id, customer_id=c.id, items=items, visited_at=parse(p["visited_at"])
        )
        db.add(visit)
        data.update(visit_id=visit.id, visited_at=iso(visit.visited_at))
        result.update(visit_id=visit.id)
    elif action == "handoff.create":
        h = Handoff(
            id=uid("H"),
            customer_id=c.id,
            from_id=user.id,
            to_id=p["to_id"],
            summary=p["summary"],
            snapshot=snapshot(db, c),
            snapshot_version=c.business_version,
            created_at=t,
            status="pending",
        )
        db.add(h)
        sharing.close_requests(db, c.id)
        result["handoff_id"] = h.id
    elif action in DECISIONS:
        h = db.get(Handoff, p["handoff_id"])
        h.status = {
            "handoff.accept": "accepted",
            "handoff.return": "returned",
            "handoff.withdraw": "withdrawn",
        }[action]
        h.reason = p["reason"]
        if action == "handoff.accept":
            data["transferred_tasks"] = transfer(db, c, user)
        result.update(handoff_id=h.id, status=h.status)
    if action not in {"handoff.create", "handoff.return", "handoff.withdraw"}:
        if kind != "profile.new":
            c.business_version += 1
        for old in db.scalars(
            select(Handoff).where(Handoff.customer_id == c.id, Handoff.status == "pending")
        ):
            old.status = "expired"
        for stale in db.scalars(
            select(Operation).where(
                Operation.customer_id == c.id, Operation.state == "prepared", Operation.id != op.id
            )
        ):
            stale.state = "not_applied"
    data.update(stage=c.stage, owner_id=c.owner_id, version=c.version, business_version=c.business_version)
    capture(db, c, user.id, kind, summary, data, op.id)
    return result


def transfer(db, c, successor):
    notes = db.get(VisitDraft, (c.id, c.owner_id))
    if notes:
        notes.content = {}
    c.owner_id = successor.id
    c.store = successor.store
    tasks, appts = outstanding(db, c)
    for obj in tasks + appts:
        obj.owner_id = successor.id
        obj.revision += 1
    sharing.retire_access(db, c.id)
    return [encode(db, t) for t in tasks]


def reassign_inactive(db, old, successor):
    """Atomic administrative succession, separate from ordinary accepted handoffs."""
    customers = list(db.scalars(select(Customer).where(Customer.owner_id == old.id)))
    if customers:
        require(
            successor
            and successor.id != old.id
            and successor.role == "agent"
            and successor.store == old.store,
            "请指定本店仍在岗的经纪人接管该成员的客户及未结业务",
            409,
        )
        if "active_ids" in db.info:
            check_scope(successor.id in db.info["active_ids"])
    sharing.disable_access(db, old.id)
    for h in db.scalars(
        select(Handoff).where(
            Handoff.status == "pending", or_(Handoff.to_id == old.id, Handoff.from_id == old.id)
        )
    ):
        h.status = "expired"
    stale = or_(Operation.user_id == old.id, Operation.customer_id.in_([c.id for c in customers]))
    for op in db.scalars(select(Operation).where(Operation.state == "prepared", stale)):
        op.state = "not_applied"
    for c in customers:
        for apt in outstanding(db, c)[1]:
            free_slot(db, c, successor.id, apt.listing_id, utc(apt.start_at), utc(apt.end_at), apt.id)
        tasks = transfer(db, c, successor)
        c.business_version += 1
        data = {
            "owner_id": c.owner_id,
            "stage": c.stage,
            "transferred_tasks": tasks,
            "business_version": c.business_version,
            "previous_owner_id": old.id,
        }
        capture(db, c, successor.id, "member.transfer", "成员停用，管理员指定在岗经纪人接管", data)
        sharing.log(db, "成员停用后接管", f"{old.id} / {c.id} / {successor.id}")
    return len(customers)

"""Five bounded work plans. All outputs are drafts; this module has no DB access."""

import re
from dataclasses import dataclass
from functools import cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from .privacy import guard_text
from .replay import replay
from .tools import ReadTools, Snapshot

WORKFLOW_VERSION = "drafts-1"


@dataclass
class _Request:
    kind: str
    text: str
    mode: str
    tools: ReadTools


class _State(TypedDict, total=False):
    facts: dict
    result: dict


def _read(_: _State, runtime: Runtime[_Request]) -> dict:
    request = runtime.context
    guard_text(request.text)
    tools = request.tools
    facts = {name: tools.call(name) for name in tools.allowed if name != "get_commute_time"}
    if request.kind == "advisor":
        facts["routes"] = [
            tools.call("get_commute_time", {"ref": row["ref"]}) for row in facts["calculate_match_score"][:3]
        ]
    return {"facts": facts}


def _split_visits(text: str, tools: ReadTools) -> dict:
    # A and B belong to the fixed synthetic tour only. Never infer which home
    # an unqualified "第一套" refers to, or pick among duplicate community names.
    aliases: dict[str, set[str]] = {}
    communities = set()
    for ref, home in tools.aliases.items():
        communities.add(home["name"])
        for key in (home["name"], home["id"]):
            aliases.setdefault(key, set()).add(ref)
        if home["id"] in ("A-032", "B-107", "C-156", "D-084"):
            aliases.setdefault(home["id"][0], set()).add(ref)
    found: dict[str, list[str]] = {}
    questions = []
    current = None
    for segment in re.split(r"[，,。；;！!？?\n]+", text):
        clause = segment.strip()
        if not clause:
            continue
        keys = [
            key
            for key in aliases
            if clause.startswith(key) and not (len(key) == 1 and re.match(r"^[A-Z][-A-Za-z0-9]", clause))
        ]
        if keys:
            key = max(keys, key=len)
            if len(aliases[key]) != 1:
                current = None
            else:
                current = next(iter(aliases[key]))
                clause = re.sub(r"^(套房|套)?[ ：:]*", "", clause[len(key) :]).strip()
                if not clause:
                    continue
        elif re.match(r"^(?:另|那|这|第[一二三四五六七八九0-9]|[A-Z]|两套|都|以后|所有)", clause):
            current = None
        if re.search(
            r"[A-Z]-\d{3}|(?<![A-Za-z])[A-D](?![A-Za-z])|另[一二]套|其他房源|所有房源", clause
        ) or any(name in clause for name in communities):
            current = None
        if not current:
            questions.append("这条意见对应哪一套房？请在前面标明房源编号。")
            continue
        found.setdefault(current, []).append(clause)
    items = [
        {"listing_id": tools.aliases[ref]["id"], "feedback": "，".join(parts)} for ref, parts in found.items()
    ]
    if not items:
        questions.append("请按房源分别补充带看反馈。")
    summary = "。".join(f"{i['listing_id']} {i['feedback']}" for i in items)
    return {"items": items, "suggestion": summary, "questions": list(dict.fromkeys(questions))[:2]}


def _describe(profile: dict) -> str:
    lines = []
    if rooms := profile["rooms"]:
        lines.append(f"{'只看' if profile['rooms_required'] else '意向'}{rooms}居")
    if profile["cat"]:
        lines.append("须允许携猫入住")
    elif profile["cat"] is None and profile["cat_count"]:
        lines.append("猫是否随住待问")
    if target := profile["target"]:
        lines.append(f"目标月租 {target} 元")
    if limit := profile["max_rent"]:
        lines.append(f"通常上限 {limit} 元")
    if exc := profile["exception"]:
        lines.append(f"步行至{exc['destination']} ≤{exc['minutes']} 分钟时上限 {exc['max_rent']} 元")
    if profile["area"]:
        lines.append(f"偏好{profile['area']}")
    if profile["metro"]:
        lines.append("偏好近地铁")
    if profile["move_in"]:
        lines.append("入住意向为" + profile["move_in"])
    if profile["destination"]:
        lines.append("通勤目的地为" + profile["destination"])
    if profile["commute"]:
        lines.append(f"希望{profile['transport']}通勤不超过 {profile['commute']} 分钟")
    return "，".join(lines) or "需求尚待补充"


def _pending(facts: dict) -> str:
    tasks = []
    for t in facts["get_pending_tasks"][:3]:
        details = [str(t.get("title", "待办"))]
        for field, label in (
            ("due_at", "内部期限"),
            ("requested_by_at", "客户期望"),
            ("promised_by_at", "已承诺"),
        ):
            if t.get(field):
                details.append(f"{label} {str(t[field]).replace('T', ' ')[:16]}")
        tasks.append("，".join(details))
    if len(facts["get_pending_tasks"]) > 3:
        tasks.append("其余待办请核实交接清单")
    return "。".join(tasks)


def _follow_up(facts: dict) -> str:
    history = [row.get("text") or "" for row in facts["get_customer_history"]]
    recent = next((t for t in reversed(history) if re.search(r"看房|周末|周六|周日|取消", t)), "")
    pending = _pending(facts)
    if "押金" in pending:
        return "您好，我想再核实一下押金。您还需要了解付款周期和退还条件吗？"
    if facts["check_schedule"]:
        return "您好，想和您核对一下之前的看房安排，时间是否仍然合适？"
    if "周五" in recent and "周末" in recent and not re.search(r"不去|不看|取消", recent):
        return "您好，之前您提到周五再确定周末的安排。现在方便确认吗？有意向的房源和时段可以告诉我。"
    if "入住" in pending:
        return "您好，想跟您确认一下计划入住的日期。最早和最晚什么时候搬家合适？"
    if "宠物" in pending:
        return "您好，方便确认一下是否带宠物入住，以及宠物的种类和数量吗？我会据此向房东核实。"
    return "您好，上次沟通后，您的预算、通勤或者入住时间有变化吗？"


def _compose(state: _State, runtime: Runtime[_Request]) -> dict:
    ctx, facts = runtime.context, state["facts"]
    profile = facts.get("get_customer_profile", {})
    tools = ctx.tools
    result = {"questions": [], "mode": "manual"}
    if ctx.kind == "requirements":
        if ctx.mode == "manual":
            result.update(profile=profile, evidence={})
        elif ctx.mode == "replay":
            result.update(replay(ctx.text, profile))
        else:
            raise ValueError("当前模式未获准调用外部模型，请使用手工或样例回放。")
    elif ctx.kind == "viewing":
        result.update(_split_visits(ctx.text, tools))
    elif ctx.kind == "advisor":
        candidates = facts["calculate_match_score"]
        fits = [item for item in candidates if item["group"] == "fit"]
        notes = []
        for item in fits[:2]:
            home = tools.aliases[item["ref"]]
            notes.append(f"{home['name']}月租 {home['rent']} 元，" + "，".join(item["reasons"][:2]))
        if not notes:
            notes.append("暂无可直接推荐的房源，建议核对现有条件和缺少的资料")
        unknown = next((item for item in candidates if item["group"] == "verify"), None)
        if unknown:
            name = tools.aliases[unknown["ref"]]["name"]
            result["questions"] = [f"请先核实{name}。{unknown['reasons'][0]}。"]
        result["suggestion"] = "。".join(notes) + "。"
    elif ctx.kind == "follow_up":
        result["suggestion"] = _follow_up(facts)
    else:
        lines = [_describe(profile)]
        if profile["viewing"] and not facts["check_schedule"]:
            lines.append("看房意向为" + profile["viewing"])
        for item in reversed(facts["get_customer_history"]):
            if item.get("kind") in {"communication.create", "source.register"}:
                note = item["text"].removeprefix("已登记沟通 · ")
                lines.append(f"最近沟通为「{note}」" if len(note) <= 120 else "最近沟通较长，请核实原记录")
                break
        for visit in facts["get_viewing_history"][:3]:
            home = tools.aliases.get(visit["ref"])
            if home:
                feedback = visit["feedback"]
                lines.append(
                    f"{home['name']}反馈为{feedback}"
                    if len(feedback) <= 90
                    else f"{home['name']}请核实完整带看记录"
                )
        if tasks := _pending(facts):
            lines.append("待办包括" + tasks)
        else:
            result["questions"].append("还有哪些未登记的待办或回复期限？")
        if slots := facts["check_schedule"]:
            lines.append(f"另有 {slots} 笔待接手的预约，请核对日程")
        summary = "。".join(lines) + "。"
        if len(summary) > 1800:
            summary = "。".join([lines[0], "详细资料较多，请逐项核对沟通记录、带看反馈、预约及待办清单。"])
        result["suggestion"] = summary
    return {"result": result}


def _check(state: _State, runtime: Runtime[_Request]) -> dict:
    result = state["result"]
    guard_text(str(result))
    if any(quote not in runtime.context.text for quote in result.get("evidence", {}).values()):
        raise ValueError("缺少可复核的原文依据，请改用手工。")
    return {
        "result": {
            **result,
            "workflow_version": WORKFLOW_VERSION,
            "tools": list(runtime.context.tools.trace),
        }
    }


@cache
def _graph():
    graph = StateGraph(_State, context_schema=_Request)
    graph.add_node("read", _read)
    graph.add_node("compose", _compose)
    graph.add_node("check", _check)
    graph.add_edge(START, "read")
    graph.add_edge("read", "compose")
    graph.add_edge("compose", "check")
    graph.add_edge("check", END)
    return graph.compile()


def suggest(
    kind: str,
    profile: dict,
    *,
    text="",
    homes=(),
    history=(),
    tasks=(),
    visits=(),
    schedule=(),
    mode="manual",
) -> dict:
    """Build one reviewable suggestion. The API must supply only scoped records."""
    snapshot = Snapshot(profile, homes, history, visits, tasks, schedule)
    request = _Request(kind, text, mode, ReadTools(kind, snapshot))
    with tracing_context(enabled=False):
        return _graph().invoke({"facts": {}}, context=request)["result"]

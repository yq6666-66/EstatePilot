"""Read-only capabilities scoped to a single, server-authorized customer snapshot."""

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from app.domain import match, validate_profile
from app.domain.inventory import route

from .privacy import guard_text

TOOLS = {
    "requirements": ("get_customer_profile", "get_customer_history"),
    "advisor": ("get_customer_profile", "search_properties", "calculate_match_score", "get_commute_time"),
    "viewing": ("get_viewing_history", "get_customer_profile"),
    "follow_up": ("get_customer_history", "get_pending_tasks", "check_schedule"),
    "handover": (
        "get_customer_profile",
        "get_customer_history",
        "get_pending_tasks",
        "get_viewing_history",
        "check_schedule",
    ),
}


def _pick(row: dict, *allowed: str) -> dict:
    return {key: row[key] for key in allowed if key in row}


@dataclass(frozen=True)
class Snapshot:
    """Built by API code after permission checks, never deserialized from tool args."""

    profile: dict
    homes: Sequence[dict] = ()
    history: Sequence[dict] = ()
    visits: Sequence[dict] = ()
    tasks: Sequence[dict] = ()
    schedule: Sequence[dict] = ()


class ReadTools:
    def __init__(self, workflow: str, data: Snapshot):
        if workflow not in TOOLS:
            raise ValueError("不支持的草稿类型。")
        self.allowed = TOOLS[workflow]
        self.data = data
        self.trace: list[str] = []
        self.aliases = {f"L{i}": h for i, h in enumerate(data.homes, start=1)}
        self.refs = {home["id"]: key for key, home in self.aliases.items()}

    def call(self, name: str, arguments: dict | None = None) -> Any:
        if name not in self.allowed or len(self.trace) >= 12:
            raise ValueError("当前任务无权使用该工具，或调用次数已达限制。")
        if arguments is None:
            arguments = {}
        expected = {"ref"} if name == "get_commute_time" else set()
        if not isinstance(arguments, dict) or set(arguments) != expected:
            raise ValueError("请仅传本次任务已授权的参数。")
        if expected and (not isinstance(arguments["ref"], str) or arguments["ref"] not in self.aliases):
            raise ValueError("没有这套房源的查询权限。")
        self.trace.append(name)
        result = self._lookup(name, arguments)
        guard_text(str(result))
        return deepcopy(result)

    def _lookup(self, name: str, arguments: dict) -> Any:
        data = self.data
        if name == "get_customer_profile":
            return validate_profile(data.profile)
        if name == "get_customer_history":
            useful = {"seed", "profile.new", "profile.save", "source.register", "communication.create"}
            return [_pick(h, "text", "at", "kind") for h in data.history if h.get("kind", "seed") in useful][
                -5:
            ]
        if name == "get_pending_tasks":
            return [
                _pick(t, "title", "due_at", "promised_by_at", "requested_by_at")
                for t in data.tasks
                if t.get("status", "pending") == "pending"
            ][:20]
        if name == "get_viewing_history":
            return [
                {"ref": self.refs.get(record.get("listing_id")), "feedback": record.get("feedback", "")}
                for visit in data.visits[:5]
                for record in visit.get("items", [visit])
            ][:20]
        if name == "check_schedule":
            return sum(slot.get("status", "scheduled") == "scheduled" for slot in data.schedule)
        if name == "search_properties":
            return [
                {"ref": ref, **_pick(home, "rent", "size", "rooms", "cat", "area", "metro_m")}
                for ref, home in self.aliases.items()
                if home["available"]
            ][:20]
        if name == "get_commute_time":
            home = self.aliases[arguments["ref"]]
            profile = validate_profile(data.profile)
            office = (profile["exception"] or {}).get("destination", profile["destination"])
            valid_route = not profile["destination"] or profile["destination"] == office
            return {
                "ref": arguments["ref"],
                "commute": route(home, profile["destination"], profile["transport"]),
                "walk": route(home, office, "步行") if valid_route else None,
            }
        if name == "calculate_match_score":
            return [
                {"ref": self.refs[item["id"]], **_pick(item, "score", "score_parts", "group", "reasons")}
                for item in match(data.profile, list(data.homes))
                if item["available"]
            ][:20]
        raise ValueError("未识别的工具。")

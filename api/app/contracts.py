"""One preview contains one typed action. A confirmation cannot change its payload."""

from functools import reduce
from operator import or_
from typing import Annotated, Literal

from pydantic import Field, create_model

from app.core import Input
from app.domain import Profile

Text = Annotated[str, Field(min_length=1, max_length=2000)]
Ident = Annotated[str, Field(min_length=1, max_length=96)]


class PreviewTarget(Input):
    customer_id: Ident | None = None
    version: int | None = None


class Confirm(Input):
    confirmation_token: Ident


class Save(Input):
    name: Annotated[str, Field(min_length=1, max_length=40)]
    profile: Profile
    text: str = Field(default="", max_length=5000)
    draft_id: Ident | None = None
    draft_revision: int | None = Field(default=None, ge=1)
    source_ids: list[Ident] = Field(default_factory=list, max_length=50)


class Stage(Input):
    stage: Literal[
        "新客户", "需求确认中", "房源匹配中", "预约带看", "已带看", "持续跟进", "成交", "暂缓", "流失"
    ]
    reason: Text


class Register(Input):
    text: Text
    occurred_at: str
    affected_paths: list[
        Literal["budget", "commute", "exception", "destination", "cat", "rooms", "deadline", "all"]
    ] = Field(min_length=1)


class Review(Input):
    source_id: Ident
    reason: Text
    decision: Literal["unchanged", "pending"]
    paths: list[str] = Field(min_length=1)


class CreateTask(Input):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    due_at: str
    requested_by_at: str | None = None
    promised_by_at: str | None = None


class ExistingTask(Input):
    task_id: Ident


class UpdateTask(CreateTask, ExistingTask):
    pass


class Communicate(Input):
    text: Text


class Send(Communicate):
    listing_ids: list[Ident] = Field(default_factory=list, max_length=20)


class Slot(Input):
    start_at: str
    end_at: str
    agreement: Text


class Book(Slot):
    listing_id: Ident


class Cancel(Input):
    appointment_id: Ident


class Reschedule(Slot, Cancel):
    pass


class Feedback(Input):
    listing_id: Ident
    feedback: Text


class Visit(Input):
    visited_at: str
    items: list[Feedback] = Field(min_length=1, max_length=20)
    draft_revision: int = Field(default=0, ge=0)


class Offer(Input):
    to_id: Ident
    summary: Text


class Decision(Input):
    handoff_id: Ident
    reason: str = Field(default="", max_length=500)


class Suggestion(Input):
    customer_id: Ident
    text: str = Field(default="", max_length=3000)
    kind: Literal["viewing", "advisor", "handover", "follow_up"]


ACTIONS = {
    "profile.save": Save,
    "stage.set": Stage,
    "source.register": Register,
    "source.review": Review,
    "task.create": CreateTask,
    "task.update": UpdateTask,
    "task.complete": ExistingTask,
    "task.cancel": ExistingTask,
    "message.send": Send,
    "communication.create": Communicate,
    "appointment.create": Book,
    "appointment.reschedule": Reschedule,
    "appointment.cancel": Cancel,
    "visit.create": Visit,
    "handoff.create": Offer,
    "handoff.accept": Decision,
    "handoff.withdraw": Decision,
    "handoff.return": Decision,
}


# Derive the discriminator in OpenAPI and the runtime validator from the same registry.
def variant(action, model):
    return create_model(
        "Preview" + action.title().replace(".", ""),
        __base__=PreviewTarget,
        action=(Literal[action], ...),
        payload=(model, ...),
    )


Preview = Annotated[
    reduce(or_, (variant(name, model) for name, model in ACTIONS.items())),
    Field(discriminator="action"),
]

"""Store-scoped demo records. Keep operator decisions and receipts in the same commit."""

from datetime import datetime
from typing import ClassVar

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict] = {datetime: DateTime(timezone=True), dict: JSON, list: JSON}


class Environment(Base):
    __tablename__ = "environment"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    clock: Mapped[datetime]


class Keyed:
    id: Mapped[str] = mapped_column(String(96), primary_key=True)


class Account(Keyed, Base):
    __tablename__ = "accounts"
    name: Mapped[str]
    role: Mapped[str]
    store: Mapped[str] = mapped_column(default="store01")


class Login(Keyed, Base):
    __tablename__ = "logins"
    user_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    expires_at: Mapped[datetime]
    mode: Mapped[str]


class Customer(Keyed, Base):
    __tablename__ = "customers"
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str]
    stage: Mapped[str]
    profile: Mapped[dict]
    version: Mapped[int]
    business_version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime]
    store: Mapped[str] = mapped_column(default="store01")


class Listing(Keyed, Base):
    __tablename__ = "listings"
    data: Mapped[dict]
    store: Mapped[str] = mapped_column(default="store01")


class Subject(Keyed):
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)


class Task(Subject, Base):
    __tablename__ = "tasks"
    title: Mapped[str]
    due_at: Mapped[datetime]
    requested_by_at: Mapped[datetime | None]
    promised_by_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(default="pending")
    revision: Mapped[int] = mapped_column(default=1)


class Appointment(Subject, Base):
    __tablename__ = "appointments"
    listing_id: Mapped[str] = mapped_column(ForeignKey("listings.id"))
    start_at: Mapped[datetime]
    end_at: Mapped[datetime]
    agreement: Mapped[str]
    action_id: Mapped[str] = mapped_column(ForeignKey("operations.id"), unique=True)
    status: Mapped[str] = mapped_column(default="scheduled")
    revision: Mapped[int] = mapped_column(default=1)
    __table_args__ = (CheckConstraint("end_at > start_at", name="valid_slot"),)


class Message(Subject, Base):
    __tablename__ = "outbox"
    text: Mapped[str]
    sent_at: Mapped[datetime]
    action_id: Mapped[str] = mapped_column(ForeignKey("operations.id"), unique=True)


class Visit(Subject, Base):
    __tablename__ = "visits"
    items: Mapped[list]
    visited_at: Mapped[datetime]


class Handoff(Keyed, Base):
    __tablename__ = "handoffs"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    from_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    to_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    summary: Mapped[str]
    reason: Mapped[str] = mapped_column(default="")
    snapshot: Mapped[dict]
    snapshot_version: Mapped[int]
    status: Mapped[str] = mapped_column(default="pending")
    created_at: Mapped[datetime]
    __table_args__ = (
        Index(
            "one_pending",
            "customer_id",
            unique=True,
            postgresql_where=text("status='pending'"),
            sqlite_where=text("status='pending'"),
        ),
        CheckConstraint("from_id <> to_id", name="no_self_transfer"),
    )


class MatchResult(Subject, Base):
    __tablename__ = "matches"
    versions: Mapped[dict]
    items: Mapped[list]
    trial: Mapped[bool]
    shown: Mapped[list] = mapped_column(default=list)


class Recommendation(Base):
    __tablename__ = "recommendations"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"))
    listing_ids: Mapped[list]
    version: Mapped[int] = mapped_column(default=1)


class Draft(Keyed, Base):
    __tablename__ = "drafts"
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    mode: Mapped[str]
    version: Mapped[int]
    revision: Mapped[int] = mapped_column(default=1)
    source: Mapped[str]
    initial: Mapped[dict]
    current: Mapped[dict]
    status: Mapped[str] = mapped_column(default="open")
    duration_ms: Mapped[int]
    created_at: Mapped[datetime]


class PreviousDraft(Base):
    __tablename__ = "draft_revisions"
    draft_id: Mapped[str] = mapped_column(ForeignKey("drafts.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    snapshot: Mapped[dict]


class VisitDraft(Base):
    __tablename__ = "visit_drafts"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    revision: Mapped[int]
    content: Mapped[dict]


class Source(Keyed, Base):
    __tablename__ = "sources"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    text: Mapped[str]
    pending: Mapped[list]
    occurred_at: Mapped[datetime]


class Operation(Keyed, Base):
    __tablename__ = "operations"
    user_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    session_id: Mapped[str]
    customer_id: Mapped[str | None] = mapped_column(ForeignKey("customers.id"))
    business_version: Mapped[int]
    profile_version: Mapped[int]
    action: Mapped[str]
    payload: Mapped[dict]
    summary: Mapped[str]
    draft_id: Mapped[str | None] = mapped_column(ForeignKey("drafts.id"))
    draft_revision: Mapped[int | None]
    expires_at: Mapped[datetime]
    real_expires_at: Mapped[datetime]
    state: Mapped[str] = mapped_column(default="prepared")
    result: Mapped[dict | None]
    committed_at: Mapped[datetime | None]
    trace_id: Mapped[str]
    __table_args__ = (
        Index(
            "active_draft_revision",
            "draft_id",
            "draft_revision",
            unique=True,
            postgresql_where=text("state <> 'not_applied'"),
            sqlite_where=text("state <> 'not_applied'"),
        ),
    )


class RequestKey(Base):
    __tablename__ = "request_keys"
    user_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    purpose: Mapped[str] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str]
    record_id: Mapped[str]


class Event(Keyed, Base):
    __tablename__ = "events"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    kind: Mapped[str]
    at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    action_id: Mapped[str | None] = mapped_column(ForeignKey("operations.id"), unique=True)
    label: Mapped[str]
    snapshot: Mapped[dict]
    __table_args__ = (UniqueConstraint("customer_id", "id"),)

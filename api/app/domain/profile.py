"""Validated, transport-neutral fields shared by drafts and the matching engine."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Rent = Annotated[int, Field(ge=1, le=1_000_000)]
Minutes = Annotated[int, Field(ge=1, le=1440)]
ShortText = Annotated[str, Field(max_length=120)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class BudgetException(_Record):
    destination: Annotated[str, Field(min_length=1, max_length=120)]
    transport: Literal["步行"]
    minutes: Minutes
    max_rent: Rent


class Profile(_Record):
    target: Rent | None = None
    max_rent: Rent | None = None
    rooms: Annotated[int, Field(ge=1, le=20)] | None = None
    rooms_required: bool = False
    cat: bool | None = None
    cat_count: Annotated[int, Field(ge=0, le=99)] | None = None
    metro: bool = False
    commute: Minutes | None = None
    destination: ShortText = ""
    transport: ShortText = ""
    exception: BudgetException | None = None
    area: ShortText = ""
    move_in: ShortText = ""
    viewing: ShortText = ""

    @model_validator(mode="after")
    def check_dependencies(self) -> Self:
        if self.rooms_required and self.rooms is None:
            raise ValueError("请选择必须满足的户型。")
        if self.cat is True and self.cat_count == 0:
            raise ValueError("携猫入住与猫的数量矛盾，请重新核对。")
        if self.exception is not None:
            if self.max_rent is None:
                raise ValueError("预算例外须与通常上限一同确认。")
            if self.exception.max_rent <= self.max_rent:
                raise ValueError("例外上限应高于通常上限，请调整或移除预算例外。")
        return self


def validate_profile(profile: dict) -> dict:
    """Raise a redacted domain error rather than logging untrusted field values."""
    try:
        return Profile.model_validate(profile).model_dump()
    except ValidationError as exc:
        error = exc.errors(include_input=False, include_url=False)[0]
        if error["type"] == "value_error" and not error["loc"]:
            raise ValueError(str(error["ctx"]["error"])) from None
        if "exception" in error["loc"]:
            raise ValueError("请完整填写预算例外的目的地、步行时长和月租上限。") from None
        raise ValueError("档案字段无效，请核对金额、户型、分钟数和字段类型。") from None

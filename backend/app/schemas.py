"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 赤潮上报「上报赤潮」时随动作提交的共超标证据回执编号。
    evidence_receipt_no: str | None = None
    # 规则更正时提交的新界线（mg/L）与说明。
    nitrate_limit_mg_l: float | None = None
    phosphate_limit_mg_l: float | None = None
    effective_date: str | None = None

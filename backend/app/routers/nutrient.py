"""营养盐双营养盐判定专用接口：证据回执查询与规则更正。

通用资源路由只负责模块 CRUD 与动作；证据是否被领用、实际采用哪一版规则
属于营养盐领域的专门读模型，单独在此暴露，路由层不做业务判断。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.schemas import ActionResult
from app.services import service_for
from app.services.nutrient_monitor import NutrientMonitorService

router = APIRouter(prefix="/api/nutrient", tags=["营养盐判定"])


class RuleCorrectionPayload(BaseModel):
    nitrate_limit_mg_l: float
    phosphate_limit_mg_l: float
    note: str = "规则更正"
    effective_date: str | None = None


def nutrient_service() -> NutrientMonitorService:
    service = service_for("nutrient_monitor")
    assert isinstance(service, NutrientMonitorService)
    return service


@router.get("/rules")
def list_rules() -> dict[str, Any]:
    service = nutrient_service()
    rules = service.list_rules()
    return {"items": rules, "current_version": service.current_rule_version(), "total": len(rules)}


@router.post("/rules/corrections", response_model=ActionResult)
def correct_rule(payload: RuleCorrectionPayload) -> ActionResult:
    service = nutrient_service()
    record = service.correct_rule(
        nitrate_limit_mg_l=payload.nitrate_limit_mg_l,
        phosphate_limit_mg_l=payload.phosphate_limit_mg_l,
        note=payload.note,
        effective_date=payload.effective_date,
    )
    return ActionResult(
        ok=True,
        message=(
            f"规则已更正并追加新版本 {record['rule_version']}："
            f"硝酸盐界线 {record['nitrate_limit_mg_l']} mg/L、"
            f"磷酸盐界线 {record['phosphate_limit_mg_l']} mg/L"
        ),
        entry=record,
    )


@router.get("/evidences")
def list_evidences(
    status: str | None = Query(default=None),
    sample_id: int | None = Query(default=None),
) -> dict[str, Any]:
    service = nutrient_service()
    items = service.list_evidences(status=status)
    if sample_id is not None:
        items = [row for row in items if row.get("sample_id") == sample_id]
    return {"items": items, "total": len(items)}


@router.get("/evidences/{receipt_no}")
def get_evidence(receipt_no: str) -> dict[str, Any]:
    service = nutrient_service()
    evidence = service.get_evidence(receipt_no)
    if evidence is None:
        raise HTTPException(status_code=404, detail=f"共超标证据 {receipt_no} 不存在")
    return evidence

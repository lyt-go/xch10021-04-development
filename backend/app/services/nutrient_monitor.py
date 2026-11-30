"""营养盐监测领域服务。

在通用状态流转之外承担双营养盐共超标判定：
- 硝酸盐与磷酸盐必须在同一个样品、同一采样深度同时严格超过规则界线；
- 浓度先换算到规则计量单位 mg/L 再比较，缺测和正好等于界线都不算超标；
- 判定结果以「共超标证据（回执）」落库，证据快照当时实际采用的规则版本与界线，
  供赤潮上报领用并在规则更正后仍可追溯。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.nutrient_rules import (
    DEFAULT_UNIT,
    get_rule,
    normalize_unit,
    to_mg_per_l,
)
from app.store import store

RULE_MODULE = "nutrient_rules"
EVIDENCE_MODULE = "nutrient_evidences"

NITRATE_FIELD = "硝酸盐浓度"
PHOSPHATE_FIELD = "磷酸盐浓度"
NITRATE_UNIT_FIELD = "硝酸盐单位"
PHOSPHATE_UNIT_FIELD = "磷酸盐单位"
DEPTH_FIELD = "采样深度"
STATION_FIELD = "监测站点"

EVIDENCE_RECEIPT_PREFIX = "NE"
EVIDENCE_STATUS_OPEN = "可领用"
EVIDENCE_STATUS_USED = "已领用"


def _extract_unit(text: Any) -> str:
    """从形如 "0.09 mg/L" 的录入文本中拆出单位部分；纯数值返回规则默认单位。"""
    if text is None:
        return DEFAULT_UNIT
    parts = str(text).strip().split()
    if len(parts) >= 2:
        return normalize_unit(" ".join(parts[1:]))
    return DEFAULT_UNIT


def parse_concentration(raw: Any, unit_field: Any = None) -> tuple[float | None, str]:
    """解析录入浓度并换算为 mg/L，返回 (换算值, 实际采用单位)。"""
    unit = normalize_unit(unit_field) if unit_field not in (None, "") else _extract_unit(raw)
    numeric_part = str(raw or "").strip().split()[0] if str(raw or "").strip() else raw
    return to_mg_per_l(numeric_part, unit), unit


def evaluate_sample(
    sample: dict[str, Any],
    rule_version: str | None = None,
    rule_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按规则评估单个样品，返回逐项判定明细。

    优先使用传入的规则记录（来自仓库，含规则更正追加的新版本）；
    未传记录时才按版本号回退到内置规则目录。

    关键约束：两条营养盐必须来自同一条样品记录（同一个 id、同一采样深度），
    本函数只评估传入的这一个样品，绝不跨样品拼接单超结果。
    """
    if rule_record is not None:
        limit_no3 = float(rule_record["nitrate_limit_mg_l"])
        limit_po4 = float(rule_record["phosphate_limit_mg_l"])
        version = str(rule_record["rule_version"])
    else:
        rule = get_rule(rule_version)
        if rule is None:
            raise ValueError(f"营养盐判定规则版本不存在：{rule_version}")
        limit_no3 = rule.nitrate_limit_mg_l
        limit_po4 = rule.phosphate_limit_mg_l
        version = rule.version

    nitrate_value, nitrate_unit = parse_concentration(
        sample.get(NITRATE_FIELD), sample.get(NITRATE_UNIT_FIELD)
    )
    phosphate_value, phosphate_unit = parse_concentration(
        sample.get(PHOSPHATE_FIELD), sample.get(PHOSPHATE_UNIT_FIELD)
    )

    nitrate_missing = nitrate_value is None
    phosphate_missing = phosphate_value is None
    # 严格大于：正好等于界线不构成超标。
    nitrate_exceed = (
        not nitrate_missing and nitrate_value > limit_no3
    )
    phosphate_exceed = (
        not phosphate_missing and phosphate_value > limit_po4
    )
    co_exceed = nitrate_exceed and phosphate_exceed

    return {
        "sample_id": sample.get("id"),
        "station": sample.get(STATION_FIELD),
        "depth": sample.get(DEPTH_FIELD),
        "rule_version": version,
        "nitrate": {
            "raw": sample.get(NITRATE_FIELD),
            "unit": nitrate_unit,
            "mg_l": nitrate_value,
            "limit_mg_l": limit_no3,
            "missing": nitrate_missing,
            "exceed": nitrate_exceed,
        },
        "phosphate": {
            "raw": sample.get(PHOSPHATE_FIELD),
            "unit": phosphate_unit,
            "mg_l": phosphate_value,
            "limit_mg_l": limit_po4,
            "missing": phosphate_missing,
            "exceed": phosphate_exceed,
        },
        "co_exceed": co_exceed,
    }


class NutrientMonitorService(BaseModuleService):
    MODULE = "nutrient_monitor"
    ENTITY = "营养盐数据"
    OPERATION_TERM = "采集水样"
    ACTION_HOLD = None
    LIST_FIELDS = ["监测站点", "硝酸盐浓度", "磷酸盐浓度", "硅酸盐浓度", "氨氮浓度", "采样深度", "监测时间", "备注说明"]
    # 营养盐允许缺测（例如未测磷酸盐样品）；缺测由共超标判定按不超标处理，
    # 不能在登记环节直接拒绝，否则无法验证“缺测不得报超标”。
    REQUIRED_FIELDS = ["监测站点"]
    STATUS_ORDER = ["待采集", "已采集", "已分析", "超标预警"]
    ACTION_RULES = {"采集水样": "已采集", "提交数据": "已分析", "标记预警": "超标预警"}
    NEGATIVE_ACTIONS = []

    # 海域与单位不进通用列表字段，但登记时允许随样品保存，供海域校验与单位换算使用。
    EXTRA_CREATE_FIELDS = ["所属海域", NITRATE_UNIT_FIELD, PHOSPHATE_UNIT_FIELD]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is not None:
            for field in self.EXTRA_CREATE_FIELDS:
                if values.get(field) not in (None, ""):
                    entry[field] = values.get(field)
        return entry, missing

    # ---- 规则版本 -------------------------------------------------
    def list_rules(self) -> list[dict[str, Any]]:
        return list(store.rows(RULE_MODULE))

    def current_rule_version(self) -> str | None:
        rules = store.rows(RULE_MODULE)
        return str(rules[-1]["rule_version"]) if rules else None

    def correct_rule(
        self,
        *,
        nitrate_limit_mg_l: float,
        phosphate_limit_mg_l: float,
        note: str,
        effective_date: str | None = None,
    ) -> dict[str, Any]:
        """规则更正：界线调整以新版本追加，历史版本保持不可变。"""
        with store.edit(RULE_MODULE) as rules:
            last_version = str(rules[-1]["rule_version"]) if rules else "NUTRIENT-RULE-V0"
            serial = int(last_version.rsplit("V", 1)[1]) + 1
            version = f"NUTRIENT-RULE-V{serial}"
            record = {
                "id": max((int(row.get("id", 0)) for row in rules), default=0) + 1,
                "rule_version": version,
                "effective_date": effective_date or date.today().isoformat(),
                "nitrate_limit_mg_l": float(nitrate_limit_mg_l),
                "phosphate_limit_mg_l": float(phosphate_limit_mg_l),
                "unit": "mg/L",
                "note": note,
            }
            rules.append(record)
            return dict(record)

    # ---- 共超标证据 -----------------------------------------------
    def list_evidences(self, *, status: str | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(EVIDENCE_MODULE))
        if status:
            rows = [row for row in rows if row.get("status") == status]
        return rows

    def get_evidence(self, receipt_no: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(EVIDENCE_MODULE) if row.get("receipt_no") == receipt_no),
            None,
        )

    def _build_evidence(
        self, sample: dict[str, Any], detail: dict[str, Any], rule_record: dict[str, Any]
    ) -> dict[str, Any]:
        evidences = store.rows(EVIDENCE_MODULE)
        receipt_no = (
            f"{EVIDENCE_RECEIPT_PREFIX}-"
            f"{max((int(row.get('id', 0)) for row in evidences), default=0) + 1:04d}"
        )
        return {
            "id": max((int(row.get('id', 0)) for row in evidences), default=0) + 1,
            "receipt_no": receipt_no,
            "status": EVIDENCE_STATUS_OPEN,
            "module": "nutrient_monitor",
            "sample_id": sample["id"],
            "station": sample.get(STATION_FIELD),
            "sea_area": sample.get("所属海域"),
            "depth": sample.get(DEPTH_FIELD),
            "sampled_at": sample.get("监测时间"),
            "nitrate_mg_l": detail["nitrate"]["mg_l"],
            "nitrate_raw": detail["nitrate"]["raw"],
            "nitrate_unit": detail["nitrate"]["unit"],
            "phosphate_mg_l": detail["phosphate"]["mg_l"],
            "phosphate_raw": detail["phosphate"]["raw"],
            "phosphate_unit": detail["phosphate"]["unit"],
            # 规则快照：事后规则更正不会改写证据，凭此找回实际作出判断的界线。
            "rule_version": rule_record["rule_version"],
            "rule_effective_date": rule_record["effective_date"],
            "nitrate_limit_mg_l": rule_record["nitrate_limit_mg_l"],
            "phosphate_limit_mg_l": rule_record["phosphate_limit_mg_l"],
            "rule_unit": rule_record["unit"],
            "judgment": "双营养盐共超标",
            "created_at": date.today().isoformat(),
            "consumed_by_alert_id": None,
            "consumed_at": None,
        }

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action != "标记预警":
            return super().run_action(entry_id, action, context)
        # 共超标判定要同时落样品与证据，自行开启跨模块事务，避免与基类事务嵌套。
        return self._mark_warning(entry_id)

    def _mark_warning(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        sample = store.find(self.MODULE, entry_id)
        if sample is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        rule_version = self.current_rule_version()
        rule_record = next(
            (row for row in store.rows(RULE_MODULE) if row.get("rule_version") == rule_version),
            None,
        )
        if rule_record is None:
            return None, "当前没有生效的营养盐判定规则，无法开立证据"

        detail = evaluate_sample(sample, rule_record=rule_record)
        if not detail["co_exceed"]:
            reasons = self._failure_reasons(detail)
            return None, "未形成双营养盐共超标证据：" + "；".join(reasons)

        with store.edit_many(self.MODULE, EVIDENCE_MODULE) as snapshot:
            samples = snapshot[self.MODULE]
            locked_sample = next(row for row in samples if row["id"] == entry_id)
            evidences = snapshot[EVIDENCE_MODULE]
            existing = next(
                (
                    row
                    for row in evidences
                    if row.get("sample_id") == entry_id
                    and row.get("status") == EVIDENCE_STATUS_OPEN
                ),
                None,
            )
            if existing is None:
                evidence = self._build_evidence(locked_sample, detail, rule_record)
                evidences.append(evidence)
            else:
                evidence = existing
            locked_sample["status"] = "超标预警"
            locked_sample["pending"] = False
            locked_sample["abnormal"] = True
            locked_sample["evidence_receipt_no"] = evidence["receipt_no"]
            locked_sample["rule_version"] = evidence["rule_version"]
        return locked_sample, (
            f"{self.ENTITY}已标记预警，双营养盐共超标证据 {evidence['receipt_no']} 可被赤潮上报领用"
        )

    @staticmethod
    def _failure_reasons(detail: dict[str, Any]) -> list[str]:
        reasons: list[str] = []
        for label, item in (("硝酸盐", detail["nitrate"]), ("磷酸盐", detail["phosphate"])):
            if item["missing"]:
                reasons.append(f"{label}缺测")
            elif not item["exceed"]:
                reasons.append(
                    f"{label} {item['mg_l']} mg/L 未严格超过界线 {item['limit_mg_l']} mg/L"
                )
        return reasons

"""赤潮预警领域服务。

「上报赤潮」必须领用一份双营养盐共超标证据：
- 证据须处于可领用状态，并按证据快照里的规则界线复核当时的判定；
- 校验赤潮发生海域与证据样品所属海域一致；
- 上报成功后把样品与本案关联、证据置为已领用并回写本案编号；
- 上报失败不占用证据；同一案件重试按幂等处理，仍能核验实际采用的界线。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.services.nutrient_monitor import (
    EVIDENCE_MODULE,
    EVIDENCE_STATUS_OPEN,
    EVIDENCE_STATUS_USED,
    evaluate_sample,
)
from app.store import store

NUTRIENT_MODULE = "nutrient_monitor"
RULE_MODULE = "nutrient_rules"
SEA_AREA_FIELD = "发生海域"


class RedTideAlertService(BaseModuleService):
    MODULE = "red_tide_alert"
    ENTITY = "赤潮记录"
    OPERATION_TERM = "上报赤潮"
    ACTION_HOLD = None
    LIST_FIELDS = ["发生海域", "优势藻种", "藻密度", "影响面积", "持续天数", "记录人", "发现日期", "备注说明"]
    REQUIRED_FIELDS = ["发生海域", "优势藻种", "藻密度"]
    STATUS_ORDER = ["已发现", "已上报", "持续中", "已消散"]
    ACTION_RULES = {"上报赤潮": "已上报", "更新状态": "持续中", "确认消散": "已消散"}
    NEGATIVE_ACTIONS = []

    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action != "上报赤潮":
            return super().run_action(entry_id, action)
        with store.edit_many(self.MODULE, EVIDENCE_MODULE, NUTRIENT_MODULE, RULE_MODULE):
            return self._report_with_evidence(entry_id, context or {})

    def _report_with_evidence(
        self, entry_id: int, context: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        alert = store.find(self.MODULE, entry_id)
        if alert is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 重试幂等：本案已上报且已绑定证据时，直接回到回执，不重复领用。
        if alert.get("status") == "已上报" and alert.get("evidence_receipt_no"):
            evidence = self._find_evidence(alert["evidence_receipt_no"])
            if evidence is not None:
                return alert, self._repeat_message(alert, evidence)

        receipt_no = str(context.get("evidence_receipt_no") or "").strip()
        if not receipt_no:
            return None, "上报赤潮必须领用双营养盐共超标证据，请提供证据回执编号"

        evidence = self._find_evidence(receipt_no)
        if evidence is None:
            return None, f"共超标证据 {receipt_no} 不存在，无法领用"
        if evidence["status"] != EVIDENCE_STATUS_OPEN:
            holder = evidence.get("consumed_by_alert_id")
            return None, (
                f"共超标证据 {receipt_no} 已被赤潮记录 {holder} 领用，不能重复使用"
            )

        sample = store.find(NUTRIENT_MODULE, evidence["sample_id"])
        if sample is None:
            return None, f"证据 {receipt_no} 关联的营养盐样品已归档，无法核验"

        # 按证据快照的规则版本复核，确保重试时核验的仍是当时实际采用的界线。
        rule_record = next(
            (
                row
                for row in store.rows(RULE_MODULE)
                if row.get("rule_version") == evidence["rule_version"]
            ),
            None,
        )
        if rule_record is None:
            return None, f"证据采用的规则版本 {evidence['rule_version']} 已无法找回"
        detail = evaluate_sample(sample, rule_record=rule_record)
        if not detail["co_exceed"]:
            return None, (
                f"按证据规则 {rule_record['rule_version']} 复核未通过："
                f"硝酸盐界线 {rule_record['nitrate_limit_mg_l']} mg/L、"
                f"磷酸盐界线 {rule_record['phosphate_limit_mg_l']} mg/L，"
                "样品不构成双营养盐共超标"
            )

        alert_area = str(alert.get(SEA_AREA_FIELD) or "").strip()
        evidence_area = str(evidence.get("sea_area") or sample.get("所属海域") or "").strip()
        if not evidence_area:
            return None, f"证据 {receipt_no} 缺少样品所属海域，无法校验海域"
        if alert_area != evidence_area:
            return None, (
                f"海域校验不一致：本案发生海域「{alert_area}」"
                f"与证据样品所属海域「{evidence_area}」不符"
            )

        evidence["status"] = EVIDENCE_STATUS_USED
        evidence["consumed_by_alert_id"] = entry_id
        evidence["consumed_at"] = date.today().isoformat()

        alert["status"] = "已上报"
        alert["pending"] = False
        alert["abnormal"] = True
        alert["evidence_receipt_no"] = receipt_no
        alert["rule_version"] = rule_record["rule_version"]
        alert["nitrate_limit_mg_l"] = rule_record["nitrate_limit_mg_l"]
        alert["phosphate_limit_mg_l"] = rule_record["phosphate_limit_mg_l"]
        alert["sample_id"] = sample["id"]
        alert["sample_station"] = sample.get("监测站点")
        alert["sample_depth"] = sample.get("采样深度")

        sample["linked_alert_id"] = entry_id
        sample["evidence_receipt_no"] = receipt_no
        return alert, (
            f"{self.ENTITY}已上报，领用共超标证据 {receipt_no}，"
            f"关联样品 {sample['id']}，采用规则 {rule_record['rule_version']}"
        )

    @staticmethod
    def _find_evidence(receipt_no: str) -> dict[str, Any] | None:
        return next(
            (
                row
                for row in store.rows(EVIDENCE_MODULE)
                if row.get("receipt_no") == receipt_no
            ),
            None,
        )

    @staticmethod
    def _repeat_message(alert: dict[str, Any], evidence: dict[str, Any]) -> str:
        return (
            "赤潮记录已上报（重试幂等），"
            f"证据 {evidence['receipt_no']} 处于{evidence['status']}状态，"
            f"实际采用规则 {evidence['rule_version']}："
            f"硝酸盐界线 {evidence['nitrate_limit_mg_l']} mg/L、"
            f"磷酸盐界线 {evidence['phosphate_limit_mg_l']} mg/L"
        )

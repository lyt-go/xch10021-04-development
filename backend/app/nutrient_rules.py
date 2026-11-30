"""营养盐判定规则目录：规则版本不可变，界线更正以新版本追加。

历史版本必须原样保留——已经开立的证据要靠规则编号找回当时实际生效的界线，
不能被后续的规则更正覆盖。证据保存的是规则版本的快照，而非动态读取当前界线。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NutrientRuleVersion:
    """一版双营养盐判定规则；所有界线以 mg/L（以 N、P 计）为规则计量单位。"""

    version: str
    effective_date: str
    nitrate_limit_mg_l: float
    phosphate_limit_mg_l: float
    note: str

    def snapshot(self) -> dict[str, Any]:
        return {
            "rule_version": self.version,
            "effective_date": self.effective_date,
            "nitrate_limit_mg_l": self.nitrate_limit_mg_l,
            "phosphate_limit_mg_l": self.phosphate_limit_mg_l,
            "unit": "mg/L",
            "note": self.note,
        }


# 规则更正只追加新版本：V2 把磷酸盐界线从 0.08 调整到 0.10，V1 仍可被历史证据追溯。
RULE_CATALOG: tuple[NutrientRuleVersion, ...] = (
    NutrientRuleVersion(
        version="NUTRIENT-RULE-V1",
        effective_date="2026-01-01",
        nitrate_limit_mg_l=0.50,
        phosphate_limit_mg_l=0.08,
        note="初版双营养盐共超标判定界线",
    ),
    NutrientRuleVersion(
        version="NUTRIENT-RULE-V2",
        effective_date="2026-11-30",
        nitrate_limit_mg_l=0.50,
        phosphate_limit_mg_l=0.10,
        note="规则更正：磷酸盐界线由 0.08 mg/L 调整为 0.10 mg/L",
    ),
)

CURRENT_RULE_VERSION = RULE_CATALOG[-1].version

# 规则计量单位固定为 mg/L；录入值允许使用下列单位，比较前统一换算。
# 换算全部以质量浓度为基准：μg/L = mg/L × 1000；mg/m³ = mg/L × 1000。
UNIT_TO_MG_PER_L: dict[str, float] = {
    "mg/l": 1.0,
    "mg·l-1": 1.0,
    "mg l-1": 1.0,
    "mg/l（以n计）": 1.0,
    "mg/l（以p计）": 1.0,
    "μg/l": 0.001,
    "ug/l": 0.001,
    "μg·l-1": 0.001,
    "mg/m3": 0.001,
    "mg/m³": 0.001,
    "g/m3": 1.0,
    "g/m³": 1.0,
}

DEFAULT_UNIT = "mg/L"


def catalog_rows() -> list[dict[str, Any]]:
    return [
        {"id": index, **rule.snapshot()}
        for index, rule in enumerate(RULE_CATALOG, start=1)
    ]


def get_rule(version: str) -> NutrientRuleVersion | None:
    return next((rule for rule in RULE_CATALOG if rule.version == version), None)


def current_rule() -> NutrientRuleVersion:
    return RULE_CATALOG[-1]


def normalize_unit(unit: str | None) -> str:
    if unit is None or not str(unit).strip():
        return DEFAULT_UNIT
    return str(unit).strip()


def to_mg_per_l(value: Any, unit: str | None = None) -> float | None:
    """把录入浓度换算成规则计量单位 mg/L。

    缺测（None、空串、非数值、无法识别的单位）一律返回 None，
    由调用方按缺测处理，绝不参与超标比较。
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    factor = UNIT_TO_MG_PER_L.get(normalize_unit(unit).casefold())
    if factor is None:
        return None
    return number * factor

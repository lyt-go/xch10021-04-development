"""测试夹具：每个用例在独立 sqlite 文件上运行，并重置营养盐相关表。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest


class NutrientTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        os.environ["WORKBENCH_DB"] = os.path.join(cls._tmp.name, "workbench-test.sqlite3")
        # 必须在设置数据库路径后再导入，并清掉可能被其他用例缓存的库路径。
        from app import nutrient_rules
        from app.services.nutrient_monitor import (
            EVIDENCE_MODULE,
            NutrientMonitorService,
        )
        from app.services.red_tide_alert import RedTideAlertService
        from app.store import store

        store.reset_path()
        cls.store = store
        cls.nutrient_rules = nutrient_rules
        cls.EVIDENCE_MODULE = EVIDENCE_MODULE
        cls.nutrient_service = NutrientMonitorService()
        cls.alert_service = RedTideAlertService()

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()
        os.environ.pop("WORKBENCH_DB", None)

    def setUp(self) -> None:
        self.reset_module("nutrient_monitor")
        self.reset_module("red_tide_alert")
        self.reset_module(self.EVIDENCE_MODULE)
        self.reset_module("nutrient_rules", self.nutrient_rules.catalog_rows())

    def reset_module(self, module: str, rows: list[dict] | None = None) -> None:
        with self.store.edit(module) as records:
            records.clear()
            if rows:
                records.extend(json.loads(json.dumps(rows, ensure_ascii=False)))

    # ---- 造数辅助 -------------------------------------------------
    def update_entry(self, module: str, entry_id: int, changes: dict) -> dict:
        """通过仓库事务更新一条记录，确保跨连接读取到变更。"""
        with self.store.edit(module) as records:
            row = next(item for item in records if item["id"] == entry_id)
            row.update(changes)
            return dict(row)

    def create_sample(
        self,
        station: str,
        nitrate: str | float | None,
        phosphate: str | float | None,
        *,
        depth: str = "表层0.5m",
        sea_area: str = "东海长江口海域",
        nitrate_unit: str | None = None,
        phosphate_unit: str | None = None,
    ) -> dict:
        values = {
            "监测站点": station,
            "硝酸盐浓度": nitrate,
            "磷酸盐浓度": phosphate,
            "采样深度": depth,
            "监测时间": "2026-11-30",
            "所属海域": sea_area,
            "备注说明": "测试样品",
        }
        if nitrate_unit is not None:
            values["硝酸盐单位"] = nitrate_unit
        if phosphate_unit is not None:
            values["磷酸盐单位"] = phosphate_unit
        entry, missing = self.nutrient_service.create_entry(values)
        self.assertIsNotNone(entry, f"样品登记失败，缺字段：{missing}")
        return entry

    def analyze(self, sample_id: int) -> None:
        for action in ("采集水样", "提交数据"):
            entry, message = self.nutrient_service.run_action(sample_id, action)
            self.assertIsNotNone(entry, message)

    def create_alert(self, sea_area: str = "东海长江口海域") -> dict:
        entry, missing = self.alert_service.create_entry(
            {
                "发生海域": sea_area,
                "优势藻种": "中肋骨条藻",
                "藻密度": "1.2e6 cells/L",
                "发现日期": "2026-11-30",
                "备注说明": "测试赤潮",
            }
        )
        self.assertIsNotNone(entry, f"赤潮登记失败：{missing}")
        return entry

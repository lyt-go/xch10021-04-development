"""双营养盐共超标判定与赤潮上报领用的验收测试。

覆盖故事要求：
1. 单位换算后比较；缺测与正好等于界线均不报超标；
2. 硝酸盐单超、磷酸盐单超、双超、磷酸盐未测四类样品，仅双超能形成可领用证据；
3. 同一采样深度约束，禁止跨样品拼接共超标；
4. 规则更正（磷酸盐 0.08→0.10）后，0.09 的样品不再形成证据，历史证据仍可追溯旧界线；
5. 赤潮上报领用证据、关联样品并校验海域，失败不占用、重试幂等且复核实际界线。
"""
from __future__ import annotations

from tests.support import NutrientTestCase


class UnitConversionTests(NutrientTestCase):
    def test_microgram_per_litre_is_converted_before_comparison(self):
        from app.services.nutrient_monitor import parse_concentration
        from app.nutrient_rules import to_mg_per_l

        # 600 μg/L = 0.6 mg/L，超过硝酸盐界线 0.50 mg/L。
        value, unit = parse_concentration("600", "μg/L")
        self.assertAlmostEqual(value, 0.6)
        self.assertEqual(unit, "μg/L")
        self.assertAlmostEqual(to_mg_per_l("90", "μg/L"), 0.09)

    def test_embedded_unit_text_is_parsed(self):
        from app.services.nutrient_monitor import parse_concentration

        value, unit = parse_concentration("0.09 mg/L")
        self.assertAlmostEqual(value, 0.09)
        self.assertEqual(unit, "mg/L")

    def test_missing_and_unparseable_values_return_none(self):
        from app.nutrient_rules import to_mg_per_l

        self.assertIsNone(to_mg_per_l(None))
        self.assertIsNone(to_mg_per_l(""))
        self.assertIsNone(to_mg_per_l("缺测"))
        self.assertIsNone(to_mg_per_l("0.2", "未知单位"))


class EvidenceFormationTests(NutrientTestCase):
    def test_only_dual_exceed_sample_proforms_claimable_evidence(self):
        # 当前规则 V2：硝酸盐 0.50、磷酸盐 0.10 mg/L。
        dual = self.create_sample("STAT-DUAL", "0.60", "0.12")
        nitrate_only = self.create_sample("STAT-NO3", "0.60", "0.05")
        phosphate_only = self.create_sample("STAT-PO4", "0.40", "0.12")
        missing_p = self.create_sample("STAT-MISS", "0.60", None)
        for sample in (dual, nitrate_only, phosphate_only, missing_p):
            self.analyze(sample["id"])

        entry, message = self.nutrient_service.run_action(dual["id"], "标记预警")
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "超标预警")
        receipt = entry["evidence_receipt_no"]
        evidence = self.nutrient_service.get_evidence(receipt)
        self.assertIsNotNone(evidence)
        self.assertEqual(evidence["status"], "可领用")
        self.assertEqual(evidence["rule_version"], "NUTRIENT-RULE-V2")
        # 证据快照实际界线，供日后追溯。
        self.assertEqual(evidence["nitrate_limit_mg_l"], 0.50)
        self.assertEqual(evidence["phosphate_limit_mg_l"], 0.10)

        for sample_id in (nitrate_only["id"], phosphate_only["id"], missing_p["id"]):
            entry, message = self.nutrient_service.run_action(sample_id, "标记预警")
            self.assertIsNone(entry, f"样品 {sample_id} 不应形成证据")
            self.assertIn("未形成双营养盐共超标证据", message)
            self.assertEqual(
                self.nutrient_service.get_entry(sample_id)["status"], "已分析"
            )

        open_items = self.nutrient_service.list_evidences(status="可领用")
        self.assertEqual([item["sample_id"] for item in open_items], [dual["id"]])

    def test_value_equal_to_limit_is_not_exceedance(self):
        equal_both = self.create_sample("STAT-EQ", "0.50", "0.10")
        self.analyze(equal_both["id"])
        entry, message = self.nutrient_service.run_action(equal_both["id"], "标记预警")
        self.assertIsNone(entry)
        self.assertIn("未严格超过界线", message)
        self.assertEqual(self.nutrient_service.list_evidences(), [])

    def test_single_exceed_samples_cannot_be_stitched_together(self):
        # 两条样品同站点同深度，各超一项；判定按单条样品进行，不得拼出共超标。
        first = self.create_sample("STAT-SPLIT", "0.60", "0.05", depth="表层0.5m")
        second = self.create_sample("STAT-SPLIT", "0.40", "0.12", depth="表层0.5m")
        for sample in (first, second):
            self.analyze(sample["id"])
            entry, _ = self.nutrient_service.run_action(sample["id"], "标记预警")
            self.assertIsNone(entry)
        self.assertEqual(self.nutrient_service.list_evidences(), [])

    def test_different_depths_keep_samples_separate(self):
        shallow = self.create_sample("STAT-DEPTH", "0.60", "0.05", depth="表层0.5m")
        deep = self.create_sample("STAT-DEPTH", "0.40", "0.12", depth="底层10m")
        for sample in (shallow, deep):
            self.analyze(sample["id"])
            entry, _ = self.nutrient_service.run_action(sample["id"], "标记预警")
            self.assertIsNone(entry)

    def test_unit_conversion_feeds_exceedance_judgment(self):
        # 硝酸盐 600 μg/L = 0.6 mg/L；磷酸盐 120 μg/L = 0.12 mg/L，换算后双超。
        sample = self.create_sample(
            "STAT-UNIT", "600", "120", nitrate_unit="μg/L", phosphate_unit="μg/L"
        )
        self.analyze(sample["id"])
        entry, message = self.nutrient_service.run_action(sample["id"], "标记预警")
        self.assertIsNotNone(entry, message)
        evidence = self.nutrient_service.get_evidence(entry["evidence_receipt_no"])
        self.assertAlmostEqual(evidence["nitrate_mg_l"], 0.6)
        self.assertAlmostEqual(evidence["phosphate_mg_l"], 0.12)


class RuleCorrectionTests(NutrientTestCase):
    def test_correction_moves_phosphate_limit_and_preserves_history(self):
        # 先在 V1（磷酸盐界线 0.08）下让 0.09 的样品形成证据。
        self.reset_module("nutrient_rules", [self.nutrient_rules.catalog_rows()[0]])
        old_sample = self.create_sample("STAT-OLD", "0.60", "0.09")
        self.analyze(old_sample["id"])
        entry, message = self.nutrient_service.run_action(old_sample["id"], "标记预警")
        self.assertIsNotNone(entry, message)
        old_receipt = entry["evidence_receipt_no"]
        old_evidence = self.nutrient_service.get_evidence(old_receipt)
        self.assertEqual(old_evidence["rule_version"], "NUTRIENT-RULE-V1")
        self.assertEqual(old_evidence["phosphate_limit_mg_l"], 0.08)

        # 规则更正：界线 0.08 → 0.10，以新版本追加，V1 仍可查。
        new_rule = self.nutrient_service.correct_rule(
            nitrate_limit_mg_l=0.50,
            phosphate_limit_mg_l=0.10,
            note="规则更正：磷酸盐界线调整为0.10",
            effective_date="2026-11-30",
        )
        self.assertEqual(new_rule["rule_version"], "NUTRIENT-RULE-V2")
        rules = {row["rule_version"]: row for row in self.nutrient_service.list_rules()}
        self.assertEqual(rules["NUTRIENT-RULE-V1"]["phosphate_limit_mg_l"], 0.08)
        self.assertEqual(rules["NUTRIENT-RULE-V2"]["phosphate_limit_mg_l"], 0.10)
        self.assertEqual(self.nutrient_service.current_rule_version(), "NUTRIENT-RULE-V2")

        # 同一读数 0.09 在新界线下不再超标，不能形成新证据。
        new_sample = self.create_sample("STAT-NEW", "0.60", "0.09")
        self.analyze(new_sample["id"])
        entry, message = self.nutrient_service.run_action(new_sample["id"], "标记预警")
        self.assertIsNone(entry)
        self.assertIn("磷酸盐 0.09 mg/L 未严格超过界线 0.1 mg/L", message)

        # 历史证据仍完整保留 V1 的实际界线，可被找回。
        retained = self.nutrient_service.get_evidence(old_receipt)
        self.assertEqual(retained["phosphate_limit_mg_l"], 0.08)
        self.assertEqual(retained["status"], "可领用")


class RedTideReportTests(NutrientTestCase):
    def _dual_evidence(self) -> tuple[dict, str]:
        sample = self.create_sample("STAT-DUAL", "0.60", "0.12")
        self.analyze(sample["id"])
        entry, message = self.nutrient_service.run_action(sample["id"], "标记预警")
        self.assertIsNotNone(entry, message)
        return sample, entry["evidence_receipt_no"]

    def test_report_consumes_evidence_links_sample_and_validates_sea_area(self):
        sample, receipt = self._dual_evidence()
        alert = self.create_alert(sea_area="东海长江口海域")

        entry, message = self.alert_service.run_action(
            alert["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已上报")
        self.assertEqual(entry["evidence_receipt_no"], receipt)
        self.assertEqual(entry["sample_id"], sample["id"])
        self.assertEqual(entry["rule_version"], "NUTRIENT-RULE-V2")

        evidence = self.nutrient_service.get_evidence(receipt)
        self.assertEqual(evidence["status"], "已领用")
        self.assertEqual(evidence["consumed_by_alert_id"], alert["id"])
        linked_sample = self.nutrient_service.get_entry(sample["id"])
        self.assertEqual(linked_sample["linked_alert_id"], alert["id"])

    def test_report_without_receipt_is_rejected(self):
        alert = self.create_alert()
        entry, message = self.alert_service.run_action(alert["id"], "上报赤潮", {})
        self.assertIsNone(entry)
        self.assertIn("必须领用双营养盐共超标证据", message)
        self.assertEqual(self.alert_service.get_entry(alert["id"])["status"], "已发现")

    def test_sea_area_mismatch_blocks_report_and_keeps_evidence_open(self):
        _, receipt = self._dual_evidence()
        alert = self.create_alert(sea_area="南海珠江口海域")
        entry, message = self.alert_service.run_action(
            alert["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNone(entry)
        self.assertIn("海域校验不一致", message)
        # 失败不占用证据，案件状态不变。
        self.assertEqual(self.nutrient_service.get_evidence(receipt)["status"], "可领用")
        self.assertEqual(self.alert_service.get_entry(alert["id"])["status"], "已发现")

    def test_consumed_evidence_cannot_be_reused(self):
        _, receipt = self._dual_evidence()
        first = self.create_alert()
        entry, _ = self.alert_service.run_action(
            first["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNotNone(entry)
        second = self.create_alert()
        entry, message = self.alert_service.run_action(
            second["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNone(entry)
        self.assertIn("已被赤潮记录", message)

    def test_retry_after_success_is_idempotent_and_rechecks_actual_limits(self):
        _, receipt = self._dual_evidence()
        alert = self.create_alert()
        self.alert_service.run_action(
            alert["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        # 规则随后更正，重试仍按证据快照的 V2 界线核验，不重复领用、不改状态。
        self.nutrient_service.correct_rule(
            nitrate_limit_mg_l=0.50,
            phosphate_limit_mg_l=0.15,
            note="再次收紧磷酸盐界线",
        )
        entry, message = self.alert_service.run_action(
            alert["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["status"], "已上报")
        self.assertIn("重试幂等", message)
        self.assertIn("NUTRIENT-RULE-V2", message)
        self.assertIn("磷酸盐界线 0.1 mg/L", message)
        self.assertEqual(
            self.nutrient_service.get_evidence(receipt)["consumed_by_alert_id"],
            alert["id"],
        )

    def test_retry_after_failure_still_verifies_evidence_limits(self):
        # 首次因海域不符失败后修正海域，重试时仍按证据规则复核界线并成功领用。
        sample, receipt = self._dual_evidence()
        alert = self.create_alert(sea_area="南海珠江口海域")
        entry, _ = self.alert_service.run_action(
            alert["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNone(entry)
        # 排查员补正海域后重试：通过仓库更新案件，再按证据规则复核界线。
        self.update_entry(
            "red_tide_alert", alert["id"], {"发生海域": "东海长江口海域"}
        )
        entry, message = self.alert_service.run_action(
            alert["id"], "上报赤潮", {"evidence_receipt_no": receipt}
        )
        self.assertIsNotNone(entry, message)
        self.assertEqual(entry["sample_id"], sample["id"])
        self.assertEqual(self.nutrient_service.get_evidence(receipt)["status"], "已领用")

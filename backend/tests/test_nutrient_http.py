"""通过 ASGI 接口走通完整业务流：登记→判定→规则更正→赤潮上报→回执排查。"""
from __future__ import annotations

import os
import tempfile

import unittest

from tests.asgi_client import AsgiJsonClient

_tmp = tempfile.TemporaryDirectory()
os.environ["WORKBENCH_DB"] = os.path.join(_tmp.name, "http-test.sqlite3")

from app.main import app  # noqa: E402
from app.store import store  # noqa: E402

store.reset_path()
client = AsgiJsonClient(app)


def _create_sample(station: str, nitrate, phosphate, area: str) -> int:
    payload = {
        "values": {
            "监测站点": station,
            "硝酸盐浓度": nitrate,
            "磷酸盐浓度": phosphate,
            "采样深度": "表层0.5m",
            "监测时间": "2026-11-30",
            "所属海域": area,
        }
    }
    status, body = client.post("/api/nutrient_monitor", payload)
    assert status == 200 and body["ok"], body
    return body["entry"]["id"]


def _flow(sample_id: int):
    for action in ("采集水样", "提交数据"):
        status, body = client.post(
            f"/api/nutrient_monitor/{sample_id}/actions", {"action": action}
        )
        assert body["ok"], body


class NutrientHttpFlowTest(unittest.TestCase):
    def test_full_http_flow(self):
        status, health = client.get("/api/health")
        self.assertTrue(health["ok"])
    status, rules = client.get("/api/nutrient/rules")
    assert rules["current_version"] == "NUTRIENT-RULE-V2"
    assert rules["items"][-1]["phosphate_limit_mg_l"] == 0.10

    # 双超样品形成可领用证据；硝酸盐单超与磷酸盐未测样品均被拒。
    dual_id = _create_sample("STAT-D", "0.60", "0.12", "东海长江口海域")
    no3_id = _create_sample("STAT-N", "0.60", "0.05", "东海长江口海域")
    miss_id = _create_sample("STAT-M", "0.60", "", "东海长江口海域")
    for sid in (dual_id, no3_id, miss_id):
        _flow(sid)

    status, body = client.post(
        f"/api/nutrient_monitor/{dual_id}/actions", {"action": "标记预警"}
    )
    assert body["ok"], body
    receipt = body["entry"]["evidence_receipt_no"]

    for sid in (no3_id, miss_id):
        status, body = client.post(
            f"/api/nutrient_monitor/{sid}/actions", {"action": "标记预警"}
        )
        assert not body["ok"]

    # 排查员从回执区分领用状态并找回实际规则。
    status, evidence = client.get(f"/api/nutrient/evidences/{receipt}")
    assert evidence["status"] == "可领用"
    assert evidence["rule_version"] == "NUTRIENT-RULE-V2"
    status, listing = client.get("/api/nutrient/evidences?status=%E5%8F%AF%E9%A2%86%E7%94%A8")
    assert listing["total"] == 1

    # 赤潮上报：无回执被拒、海域不符被拒、正确领用成功。
    status, alert_body = client.post(
        "/api/red_tide_alert",
        {"values": {"发生海域": "东海长江口海域", "优势藻种": "甲藻", "藻密度": "1e6"}},
    )
    alert_id = alert_body["entry"]["id"]

    status, body = client.post(
        f"/api/red_tide_alert/{alert_id}/actions", {"action": "上报赤潮"}
    )
    assert not body["ok"]

    status, wrong_body = client.post(
        "/api/red_tide_alert",
        {"values": {"发生海域": "南海", "优势藻种": "甲藻", "藻密度": "1e6"}},
    )
    wrong_id = wrong_body["entry"]["id"]
    status, body = client.post(
        f"/api/red_tide_alert/{wrong_id}/actions",
        {"action": "上报赤潮", "evidence_receipt_no": receipt},
    )
    assert not body["ok"] and "海域校验不一致" in body["message"]

    status, report = client.post(
        f"/api/red_tide_alert/{alert_id}/actions",
        {"action": "上报赤潮", "evidence_receipt_no": receipt},
    )
    assert report["ok"], report
    assert report["entry"]["evidence_receipt_no"] == receipt
    assert report["entry"]["sample_id"] == dual_id

    # 证据已被领用；重试本案幂等并回显实际界线。
    status, evidence = client.get(f"/api/nutrient/evidences/{receipt}")
    assert evidence["status"] == "已领用"
    assert evidence["consumed_by_alert_id"] == alert_id

    status, again = client.post(
        f"/api/red_tide_alert/{alert_id}/actions",
        {"action": "上报赤潮", "evidence_receipt_no": receipt},
    )
    assert again["ok"] and "重试幂等" in again["message"]
    assert "NUTRIENT-RULE-V2" in again["message"]

    # 规则更正追加 V3，历史证据的界线快照不变。
    status, correction = client.post(
        "/api/nutrient/rules/corrections",
        {
            "nitrate_limit_mg_l": 0.50,
            "phosphate_limit_mg_l": 0.15,
            "note": "收紧磷酸盐界线",
            "effective_date": "2026-12-01",
        },
    )
    assert correction["ok"] and correction["entry"]["rule_version"] == "NUTRIENT-RULE-V3"
    status, evidence = client.get(f"/api/nutrient/evidences/{receipt}")
    assert evidence["phosphate_limit_mg_l"] == 0.10

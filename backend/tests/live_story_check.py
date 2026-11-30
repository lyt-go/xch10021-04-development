"""端到端脚本：起服务后用真实 HTTP 重放故事场景（通过 ASGI，无需额外依赖）。"""
from __future__ import annotations

import os
import tempfile

_tmp = tempfile.TemporaryDirectory()
os.environ["WORKBENCH_DB"] = os.path.join(_tmp.name, "live.sqlite3")

from app.main import app  # noqa: E402
from app.store import store  # noqa: E402
from tests.asgi_client import AsgiJsonClient  # noqa: E402

store.reset_path()
c = AsgiJsonClient(app)


def check(name: str, cond: bool, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail)
    assert cond, f"{name} {detail}"


# 1. 当前规则 V2：磷酸盐界线 0.10。
_, rules = c.get("/api/nutrient/rules")
check("当前规则为V2", rules["current_version"] == "NUTRIENT-RULE-V2")

# 2. 磷酸盐读数 0.09 在 0.10 界线下不超标。
def make_sample(station, no3, po4, area="东海长江口海域"):
    _, body = c.post("/api/nutrient_monitor", {"values": {
        "监测站点": station, "硝酸盐浓度": no3, "磷酸盐浓度": po4,
        "采样深度": "表层0.5m", "所属海域": area, "监测时间": "2026-11-30"}})
    assert body["ok"], body
    return body["entry"]["id"]

def advance(sid):
    for act in ("采集水样", "提交数据"):
        _, b = c.post(f"/api/nutrient_monitor/{sid}/actions", {"action": act})
        assert b["ok"], b

def mark(sid):
    return c.post(f"/api/nutrient_monitor/{sid}/actions", {"action": "标记预警"})

s09 = make_sample("S-09", "0.60", "0.09")
advance(s09)
_, body = mark(s09)
check("0.09在0.10界线下不超标", not body["ok"] and "0.1" in body["message"], body["message"])

# 3. 规则更正把磷酸盐界线改回 0.08（新版本追加，V2 保留）。
_, corr = c.post("/api/nutrient/rules/corrections", {
    "nitrate_limit_mg_l": 0.50, "phosphate_limit_mg_l": 0.08,
    "note": "演示更正", "effective_date": "2026-11-30"})
check("更正追加V3", corr["entry"]["rule_version"] == "NUTRIENT-RULE-V3")
_, rules2 = c.get("/api/nutrient/rules")
versions = {r["rule_version"]: r["phosphate_limit_mg_l"] for r in rules2["items"]}
check("历史界线保留", versions.get("NUTRIENT-RULE-V2") == 0.10 and versions.get("NUTRIENT-RULE-V3") == 0.08)

# 4. 同一读数 0.09 在 0.08 界线下超标，形成证据，快照留存 0.08。
_, body = mark(s09)
check("0.09在0.08界线下超标", body["ok"], body["message"])
receipt = body["entry"]["evidence_receipt_no"]
_, ev = c.get(f"/api/nutrient/evidences/{receipt}")
check("证据快照实际界线", ev["phosphate_limit_mg_l"] == 0.08 and ev["rule_version"] == "NUTRIENT-RULE-V3")
check("证据可领用", ev["status"] == "可领用")

# 5. 四类样品仅双超形成证据。
n_id = make_sample("S-NO3", "0.60", "0.05")
p_id = make_sample("S-PO4", "0.40", "0.12")
m_id = make_sample("S-MISS", "0.60", "")
for sid in (n_id, p_id, m_id):
    advance(sid)
    _, b = mark(sid)
    assert not b["ok"], sid
_, listing = c.get("/api/nutrient/evidences?status=%E5%8F%AF%E9%A2%86%E7%94%A8")
check("仅双超样品形成可领用证据", listing["total"] == 1 and listing["items"][0]["sample_id"] == s09)

# 6. 赤潮上报：无回执拒、海域不符拒、正确领用、关联样品、回执变已领用。
def make_alert(area):
    _, b = c.post("/api/red_tide_alert", {"values": {
        "发生海域": area, "优势藻种": "甲藻", "藻密度": "1e6"}})
    return b["entry"]["id"]

alert = make_alert("东海长江口海域")
_, b = c.post(f"/api/red_tide_alert/{alert}/actions", {"action": "上报赤潮"})
check("无回执拒绝上报", not b["ok"] and "必须领用" in b["message"])

wrong = make_alert("南海珠江口海域")
_, b = c.post(f"/api/red_tide_alert/{wrong}/actions",
              {"action": "上报赤潮", "evidence_receipt_no": receipt})
check("海域不符拒绝", not b["ok"] and "海域校验不一致" in b["message"])
_, ev_open = c.get(f"/api/nutrient/evidences/{receipt}")
check("失败不占用证据", ev_open["status"] == "可领用")

_, b = c.post(f"/api/red_tide_alert/{alert}/actions",
              {"action": "上报赤潮", "evidence_receipt_no": receipt})
check("正确领用上报成功", b["ok"] and b["entry"]["sample_id"] == s09, b.get("message"))
_, ev_used = c.get(f"/api/nutrient/evidences/{receipt}")
check("回执变已领用并回写案件", ev_used["status"] == "已领用"
      and ev_used["consumed_by_alert_id"] == alert)
_, sample = c.get(f"/api/nutrient_monitor/{s09}")
check("样品关联本案", sample["linked_alert_id"] == alert)

# 7. 重试幂等，回显证据实际采用的界线（即使之后规则再变）。
c.post("/api/nutrient/rules/corrections", {
    "nitrate_limit_mg_l": 0.50, "phosphate_limit_mg_l": 0.15, "note": "再次调整"})
_, b = c.post(f"/api/red_tide_alert/{alert}/actions",
              {"action": "上报赤潮", "evidence_receipt_no": receipt})
check("重试幂等且复核实际界线", b["ok"] and "重试幂等" in b["message"]
      and "NUTRIENT-RULE-V3" in b["message"] and "0.08" in b["message"], b["message"])

# 8. 已领用证据不能被第二个案件重复使用。
alert2 = make_alert("东海长江口海域")
_, b = c.post(f"/api/red_tide_alert/{alert2}/actions",
              {"action": "上报赤潮", "evidence_receipt_no": receipt})
check("已领用证据不可重复使用", not b["ok"] and "已被赤潮记录" in b["message"])

print("\n全部端到端校验通过")

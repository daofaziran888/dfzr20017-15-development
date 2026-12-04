"""合作交割清单（合作到期逐件交割）业务规则测试。

覆盖需求中的全部关键不变量：
- 同一份协议两件成果（件甲已归还；件乙已归还但照片展示期由原合作方合法保留、
  下一期权利人持独立许可可办实物商品登记），照片与实物逐条区分、分别核验；
- 只有协议覆盖且确已归还的范围完成交割并签发凭据；延期/保护期/争议逐条给原因、
  保留原协议引用；
- 同一清单重复提交幂等，不重复释放；分件硬失败整批恢复；凭据与分件绑定、不得换件；
- 知识产权登记消费清单实际释放范围，重复消费/跨范围/跨权利人拒绝；
- 实物使用可立即办理或留待分项复核、展示结束后再发；照片/商品依据分别回查；
- 通用 /api/delivery_list 别名路由与专用 /api/delivery-lists 契约均可用。
"""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def client(reset_store):
    from app.main import app as fastapi_app
    from fastapi.testclient import TestClient
    return TestClient(fastapi_app)


AGREEMENT_NO = "COOP-JY-2025-001"
PARTNER = "原合作方·姑苏影像工作室"
NEXT_HOLDER = "下一期权利人·新文创公司"
INDEP_LICENSE = "LIC-NEXT-2026-007"


def create_signed_agreement(client, no=AGREEMENT_NO, partner=PARTNER,
                            content="苏绣合作项目到期交割：件甲样品归还；件乙成果已归还，"
                                    "含照片下一场展出保留与实物商品使用（文创商品登记）范围"):
    resp = client.post("/api/cooperation", json={"values": {
        "合作方": partner,
        "合作内容": content,
        "签署日期": "2025-01-01",
        "协议期限": "2025-01-01 至 2026-12-31",
        "登记编号": no,
        "负责人": "法务林某",
    }})
    assert resp.status_code == 200 and resp.json()["ok"]
    aid = resp.json()["entry"]["id"]
    action = client.post(f"/api/cooperation/{aid}/actions", json={"action": "签订协议"})
    assert action.json()["ok"]
    return aid, no


def canonical_items():
    return [
        {
            "件号": "件甲",
            "成果名称": "苏绣件甲·归还样品",
            "范围": "样品归还",
            "已归还": True,
            "协议覆盖": True,
        },
        {
            "件号": "件乙",
            "成果名称": "苏绣件乙·照片展出范围",
            "范围": "照片展示",
            "已归还": True,
            "协议覆盖": True,
            "原批准展示期": "2025-03-01 至 2026-08-31",
            "展示期开始": "2025-03-01",
            "展示期结束": "2026-08-31",
            "保留方": PARTNER,
            "保留依据": "原协议第7条：原合作方合法保留下一场照片展出期限至2027春季展",
            "下一场": "2027春季非遗展",
        },
        {
            "件号": "件乙",
            "成果名称": "苏绣件乙·实物商品",
            "范围": "实物商品使用",
            "已归还": True,
            "协议覆盖": True,
            "下一期权利人": NEXT_HOLDER,
            "独立许可编号": INDEP_LICENSE,
            "许可依据": "独立许可（非原协议展期扩展），可办实物商品登记",
        },
    ]


def submit_canonical(client, list_no="DL-2026-EXP-001", items=None, agreement_no=AGREEMENT_NO):
    payload = {
        "清单编号": list_no,
        "协议编号": agreement_no,
        "提交人": "法务·林某",
        "备注说明": "合作到期交割清单（一次提交）",
        "items": items if items is not None else canonical_items(),
    }
    resp = client.post("/api/delivery-lists", json=payload)
    assert resp.status_code == 200
    return resp.json()


def find_line(list_row, code, scope_code):
    return next(line for line in list_row["items"]
                if line["件号"] == code and line["scope"] == scope_code)


def credential_of(list_row, release_no):
    return next(c for c in list_row["credentials"] if c["release_no"] == release_no)


# ---------------------------------------------------------------- 1. 标准场景

def test_canonical_two_items_split_photo_and_physical(client):
    create_signed_agreement(client)
    data = submit_canonical(client)

    assert data["ok"] is True
    assert data["idempotent"] is False
    lst = data["entry"]
    assert lst["清单编号"] == "DL-2026-EXP-001"
    assert lst["协议编号"] == AGREEMENT_NO
    assert lst["提交人"] == "法务·林某"

    jia = find_line(lst, "件甲", "sample_return")
    assert jia["conclusion"] == "已交割"
    assert jia["release_no"]
    jia_cred = credential_of(lst, jia["release_no"])
    assert jia_cred["scope"] == "sample_return"
    assert jia_cred["status"] == "已释放"
    assert AGREEMENT_NO in jia["原协议引用"]

    photo = find_line(lst, "件乙", "photo_exhibition")
    assert photo["conclusion"] == "照片展示保留"
    assert not photo.get("release_no"), "照片保留条线不得签发交割凭据"
    assert "展示期" in photo["reason"]
    assert "2026-08-31" in photo["reason"] or "2026-08-31" in json.dumps(
        photo["display_period"], ensure_ascii=False)
    assert PARTNER in photo["reason"]
    assert AGREEMENT_NO in photo["原协议引用"]
    assert "独占实物许可" in photo["reason"]
    assert photo["retention"]["basis_ref"].startswith("原协议第7条")
    assert photo["display_period"]["end"] == "2026-08-31"

    phys = find_line(lst, "件乙", "physical_product")
    assert phys["conclusion"] == "已交割"
    assert phys["release_no"]
    phys_cred = credential_of(lst, phys["release_no"])
    assert phys_cred["scope"] == "physical_product"
    assert phys_cred["件号"] == "件乙"
    assert phys_cred["holder"] == NEXT_HOLDER
    assert phys_cred["independent_license_no"] == INDEP_LICENSE
    assert AGREEMENT_NO in phys["原协议引用"]

    summary = lst["summary"]
    assert summary["released"] == 2          # 件甲样品 + 件乙实物
    assert summary["photo_retained"] == 1
    assert summary["credentials"] == 2
    assert summary["buckets"]["已归还样品"] == 1
    assert summary["buckets"]["照片展示保留条线"] == 1
    assert summary["buckets"]["实物商品交割条线"] == 1

    # 详情接口可回读
    detail = client.get(f"/api/delivery-lists/{lst['id']}").json()
    assert len(detail["items"]) == 3
    assert detail["credentials"] == lst["credentials"]


def json_dumps(value):
    import json
    return json.dumps(value, ensure_ascii=False)


# ---------------------------------------------------------------- 2. 幂等
def test_repeat_same_list_is_idempotent(client):
    create_signed_agreement(client)
    first = submit_canonical(client)
    lst_id = first["entry"]["id"]
    first_numbers = [c["release_no"] for c in first["entry"]["credentials"]]

    second = submit_canonical(client)
    assert second["ok"] is True
    assert second["idempotent"] is True
    assert second["entry"]["id"] == lst_id
    second_numbers = [c["release_no"] for c in second["entry"]["credentials"]]
    assert second_numbers == first_numbers

    listing = client.get("/api/delivery-lists").json()
    assert listing["total"] == 1
    detail = client.get(f"/api/delivery-lists/{lst_id}").json()
    assert len(detail["credentials"]) == 2

    # 同编号但内容被改动 -> 拒绝覆盖
    changed = submit_canonical(client, items=canonical_items()[:1])
    assert changed["ok"] is False
    assert "不一致" in changed["message"]
    assert client.get("/api/delivery-lists").json()["total"] == 1


def test_repeat_without_list_no_uses_fingerprint(client):
    create_signed_agreement(client)
    payload = {"协议编号": AGREEMENT_NO, "提交人": "法务", "items": canonical_items()}
    r1 = client.post("/api/delivery-lists", json=payload).json()
    r2 = client.post("/api/delivery-lists", json=payload).json()
    assert r1["ok"] and r2["ok"]
    assert r2["idempotent"] is True
    assert r2["entry"]["id"] == r1["entry"]["id"]


# ---------------------------------------------------------------- 3. 失败恢复与凭据绑定

def test_hard_failure_restores_original_list_and_keeps_credentials_bound(client):
    aid, no = create_signed_agreement(client)

    good = submit_canonical(client, list_no="DL-GOOD-001",
                            items=[canonical_items()[0]])  # 仅件甲样品
    assert good["ok"]
    jia_no = good["entry"]["credentials"][0]["release_no"]
    jia_cred_id = good["entry"]["credentials"][0]["credential_id"]

    # 坏清单：一条分件缺少可识别范围 -> 整批硬失败
    bad_payload = {
        "清单编号": "DL-BAD-001",
        "协议id": aid,
        "提交人": "法务",
        "items": [
            {"件号": "件乙", "成果名称": "件乙实物", "范围": "实物商品使用",
             "已归还": True, "协议覆盖": True},
            {"件号": "件丙", "成果名称": "坏分件", "已归还": True},  # 无范围
        ],
    }
    bad = client.post("/api/delivery-lists", json=bad_payload).json()
    assert bad["ok"] is False
    assert bad["restored"] is True
    assert any("范围" in e for e in bad["errors"])

    listing = client.get("/api/delivery-lists").json()
    assert listing["total"] == 1  # 失败清单没有落库
    detail = client.get(f"/api/delivery-lists/{good['entry']['id']}").json()
    assert len(detail["credentials"]) == 1
    cred = detail["credentials"][0]
    assert cred["release_no"] == jia_no
    assert cred["credential_id"] == jia_cred_id
    assert cred["件号"] == "件甲"
    assert cred["scope"] == "sample_return"


def test_unsigned_agreement_cannot_submit(client):
    # 创建协议但不签订
    resp = client.post("/api/cooperation", json={"values": {
        "合作方": "未签订合作方", "合作内容": "到期交割", "签署日期": "2026-01-01",
        "登记编号": "COOP-DRAFT-001"}})
    draft_id = resp.json()["entry"]["id"]

    payload = {"清单编号": "DL-DRAFT-001", "协议id": draft_id, "items": canonical_items()}
    result = client.post("/api/delivery-lists", json=payload).json()
    assert result["ok"] is False
    assert "尚未逐份签订确认" in result["message"]
    assert client.get("/api/delivery-lists").json()["total"] == 0


def test_unknown_agreement_reference_rejected(client):
    result = client.post("/api/delivery-lists", json={
        "清单编号": "DL-NOREF-001", "协议编号": "COOP-NOT-EXIST",
        "items": canonical_items(),
    }).json()
    assert result["ok"] is False
    assert "找不到" in result["message"]


def test_credential_cannot_be_swapped_across_scope_or_holder(client):
    create_signed_agreement(client)
    data = submit_canonical(client)
    jia = find_line(data["entry"], "件甲", "sample_return")
    phys = find_line(data["entry"], "件乙", "physical_product")

    # 用件甲的样品凭据去登记实物商品范围 -> 拒绝（凭据不得换范围/换件）
    wrong_scope = client.post("/api/rights", json={"values": {
        "权利类型": "外观设计专利", "登记号": "REG-WRONG-SCOPE",
        "权利人": "某公司", "交割凭据": jia["release_no"], "消费范围": "实物商品使用",
    }}).json()
    assert wrong_scope["ok"] is False
    assert "不一致" in wrong_scope["message"]

    # 用件乙实物凭据但权利人不是独立许可的下一期权利人 -> 拒绝
    wrong_holder = client.post("/api/rights", json={"values": {
        "权利类型": "商标权", "登记号": "REG-WRONG-HOLDER",
        "权利人": "冒名权利人", "交割凭据": phys["release_no"],
        "消费范围": "实物商品使用",
    }}).json()
    assert wrong_holder["ok"] is False
    assert "权利人" in wrong_holder["message"]

    # 照片条线没有凭据，拿照片范围去登记 -> 拒绝
    fake = client.post("/api/rights", json={"values": {
        "权利类型": "著作权", "登记号": "REG-PHOTO-NO-CRED",
        "权利人": PARTNER, "交割凭据": "JG-NOT-EXIST",
        "消费范围": "照片展示",
    }}).json()
    assert fake["ok"] is False
    assert "找不到凭据" in fake["message"]


# ---------------------------------------------------------------- 4. 三类台账

def test_list_distinguishes_protected_and_disputed_and_exceptions(client):
    create_signed_agreement(client)
    payload = {
        "清单编号": "DL-CATEGORIES-001",
        "协议编号": AGREEMENT_NO,
        "提交人": "法务",
        "items": [
            {"件号": "件丙", "成果名称": "保护期内的绣样", "范围": "成果交割",
             "已归还": True, "协议覆盖": True, "在保护期": True,
             "保护期至": "2028-06-30", "保护期原因": "核心纹样专利保护期内"},
            {"件号": "件丁", "成果名称": "争议绣品", "范围": "成果交割",
             "已归还": True, "协议覆盖": True, "争议": True,
             "争议原因": "双方对权属份额存在争议", "争议编号": "DISP-2026-09"},
            {"件号": "件戊", "成果名称": "未退回样品", "范围": "样品归还",
             "已归还": False, "协议覆盖": True},
            {"件号": "件己", "成果名称": "协议外衍生摆件", "范围": "实物商品使用",
             "已归还": True, "协议覆盖": False},
        ],
    }
    data = client.post("/api/delivery-lists", json=payload).json()
    assert data["ok"] is True
    lst = data["entry"]

    protected = find_line(lst, "件丙", "deliverable")
    assert protected["conclusion"] == "保护期延期"
    assert "2028-06-30" in protected["reason"]
    assert AGREEMENT_NO in protected["原协议引用"]
    assert not protected.get("release_no")

    disputed = find_line(lst, "件丁", "deliverable")
    assert disputed["conclusion"] == "争议待处理"
    assert "权属份额" in disputed["reason"]
    assert "DISP-2026-09" in disputed["reason"]
    assert AGREEMENT_NO in disputed["原协议引用"]
    assert not disputed.get("release_no")

    not_returned = find_line(lst, "件戊", "sample_return")
    assert not_returned["conclusion"] == "未归还不予交割"
    assert AGREEMENT_NO in not_returned["原协议引用"]

    not_covered = find_line(lst, "件己", "physical_product")
    assert not_covered["conclusion"] == "不在协议范围"
    assert AGREEMENT_NO in not_covered["原协议引用"]

    s = lst["summary"]
    assert s["protected"] == 1 and s["disputed"] == 1
    assert s["not_returned"] == 1 and s["not_covered"] == 1
    assert s["released"] == 0 and len(lst["credentials"]) == 0
    assert lst["abnormal"] is True


# ---------------------------------------------------------------- 5. 产权登记消费

def test_rights_registration_consumes_released_scope_once(client):
    create_signed_agreement(client)
    data = submit_canonical(client)
    lst = data["entry"]
    phys = find_line(lst, "件乙", "physical_product")
    phys_no = phys["release_no"]

    rights_resp = client.post("/api/rights", json={"values": {
        "权利类型": "外观设计专利",
        "登记号": "REG-B-PHYS-2026-01",
        "权利人": NEXT_HOLDER,
        "保护期限": "10年",
        "交割凭据": phys_no,
        "消费范围": "实物商品使用",
        "独立许可编号": INDEP_LICENSE,
    }})
    assert rights_resp.status_code == 200
    rights_data = rights_resp.json()
    assert rights_data["ok"] is True, rights_data
    rights_entry = rights_data["entry"]
    rid = rights_entry["id"]
    assert rights_entry["交割凭据"] == phys_no
    assert rights_entry["消费范围"] == "实物商品使用"
    assert rights_entry["交割已消费"] is True

    cred_resp = client.get(f"/api/delivery/credentials/{phys_no}").json()
    cred = cred_resp["credential"]
    assert cred["status"] == "已消费"
    assert cred["consumed_by_rights_id"] == rid
    assert cred["consumed_reg_no"] == "REG-B-PHYS-2026-01"

    # 同一凭据不能被第二次登记消费
    second = client.post("/api/rights", json={"values": {
        "权利类型": "商标权", "登记号": "REG-B-DUP", "权利人": NEXT_HOLDER,
        "交割凭据": phys_no, "消费范围": "实物商品使用",
    }}).json()
    assert second["ok"] is False
    assert "已被产权登记" in second["message"]

    # 件甲凭据仍可独立消费（凭据不换件）
    jia = find_line(lst, "件甲", "sample_return")
    jia_rights = client.post("/api/rights", json={"values": {
        "权利类型": "著作权", "登记号": "REG-A-SAMPLE", "权利人": "苏州刺绣保护单位",
        "交割凭据": jia["release_no"], "消费范围": "样品归还",
    }}).json()
    assert jia_rights["ok"] is True, jia_rights


def test_explicit_consume_endpoint_on_existing_rights(client):
    create_signed_agreement(client)
    data = submit_canonical(client)
    phys = find_line(data["entry"], "件乙", "physical_product")

    r = client.post("/api/rights", json={"values": {
        "权利类型": "商标权", "登记号": "REG-EXPLICIT-1", "权利人": NEXT_HOLDER}})
    rid = r.json()["entry"]["id"]

    consumed = client.post(f"/api/rights/{rid}/consume-delivery", json={
        "交割凭据": phys["release_no"], "消费范围": "实物商品使用"}).json()
    assert consumed["ok"] is True
    cred = client.get(f"/api/delivery/credentials/{phys['release_no']}").json()["credential"]
    assert cred["status"] == "已消费"
    assert cred["consumed_by_rights_id"] == rid


# ---------------------------------------------------------------- 6. 发放/复核流程

def test_issue_direct_and_review_then_wait_exhibition_end(client):
    create_signed_agreement(client)
    data = submit_canonical(client)
    lid = data["entry"]["id"]
    phys = find_line(data["entry"], "件乙", "physical_product")
    photo = find_line(data["entry"], "件乙", "photo_exhibition")

    # 照片条线不能办理实物使用
    photo_issue = client.post(
        f"/api/delivery-lists/{lid}/lines/{photo['line_id']}/issue",
        json={"mode": "issue"}).json()
    assert photo_issue["ok"] is False
    assert "照片展示保留" in photo_issue["message"]

    # 先留待分项复核
    review = client.post(
        f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/issue",
        json={"mode": "review", "holder": NEXT_HOLDER, "license_ref": INDEP_LICENSE}).json()
    assert review["ok"] is True
    issuance = review["entry"]["issuances"][0]
    assert issuance["status"] == "待分项复核"
    assert issuance["credential_no"] == phys["release_no"]

    # 展示未结束前不能直接发放
    early = client.post(
        f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/issue",
        json={"mode": "issue"}).json()
    assert early["ok"] is False
    assert "展示尚未结束" in early["message"]

    # 登记原项目展示结束
    end = client.post(f"/api/delivery-lists/{lid}/exhibition-end", json={
        "ended_at": "2026-12-01 18:00:00"}).json()
    assert end["ok"] is True
    assert end["entry"]["exhibition_ended"] is True

    # 展后发放
    issued = client.post(
        f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/issue",
        json={"mode": "issue", "holder": NEXT_HOLDER, "license_ref": INDEP_LICENSE}).json()
    assert issued["ok"] is True
    iss = issued["entry"]["issuances"][0]
    assert iss["status"] == "已发放"
    assert iss["issued_at"]

    # 行动作别名：留待复核 / 展后发放
    action_review = client.post(
        f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/actions",
        json={"action": "留待分项复核"}).json()
    assert action_review["ok"] is True
    assert action_review["entry"]["issuances"][0]["status"] == "待分项复核"

    action_release = client.post(
        f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/actions",
        json={"action": "展后发放"}).json()
    assert action_release["ok"] is True
    assert action_release["entry"]["issuances"][0]["status"] == "已发放"


def test_direct_issue_without_review_is_allowed(client):
    create_signed_agreement(client)
    data = submit_canonical(client, list_no="DL-DIRECT-001")
    lid = data["entry"]["id"]
    phys = find_line(data["entry"], "件乙", "physical_product")

    resp = client.post(
        f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/issue",
        json={"mode": "issue", "holder": NEXT_HOLDER, "license_ref": INDEP_LICENSE}).json()
    assert resp["ok"] is True
    issuance = resp["entry"]["issuances"][0]
    assert issuance["status"] == "已发放"
    assert issuance["holder"] == NEXT_HOLDER


# ---------------------------------------------------------------- 7. 证据分别回查

def test_trace_separates_photo_basis_and_product_basis(client):
    create_signed_agreement(client)
    data = submit_canonical(client)
    lid = data["entry"]["id"]
    phys = find_line(data["entry"], "件乙", "physical_product")

    client.post(f"/api/delivery-lists/{lid}/lines/{phys['line_id']}/issue",
                json={"mode": "issue", "holder": NEXT_HOLDER, "license_ref": INDEP_LICENSE})
    rights = client.post("/api/rights", json={"values": {
        "权利类型": "外观设计专利", "登记号": "REG-TRACE-01", "权利人": NEXT_HOLDER,
        "交割凭据": phys["release_no"], "消费范围": "实物商品使用"}}).json()
    assert rights["ok"]

    trace = client.get(f"/api/delivery-lists/{lid}/trace").json()
    assert len(trace["photo_retention"]) == 1
    photo_chain = trace["photo_retention"][0]
    assert photo_chain["agreement_no"] == AGREEMENT_NO
    assert photo_chain["原批准展示期"]["end"] == "2026-08-31"
    assert "原协议第7条" in photo_chain["保留安排"]["basis_ref"]
    assert "独占" in photo_chain["边界"] and "实物许可" in photo_chain["边界"]
    assert "独占实物许可" in trace["principle"]

    assert len(trace["product_reregistration"]) == 1
    product_chain = trace["product_reregistration"][0]
    assert product_chain["交割凭据"]["release_no"] == phys["release_no"]
    assert product_chain["独立许可"]["license_no"] == INDEP_LICENSE
    assert product_chain["实物使用办理"]["status"] == "已发放"
    assert product_chain["产权登记"]["登记号"] == "REG-TRACE-01"
    assert product_chain["产权登记"]["权利人"] == NEXT_HOLDER

    # 单条回查
    one = client.get(f"/api/delivery-lists/{lid}/lines/{photo_chain['line_id']}/trace").json()
    assert len(one["photo_retention"]) == 1 and len(one["product_reregistration"]) == 0


# ---------------------------------------------------------------- 8. 别名与通用路由

def test_generic_delivery_list_module_route(client):
    create_signed_agreement(client)
    # 通用资源 POST /api/delivery_list，使用 {"values": {...}} 契约
    resp = client.post("/api/delivery_list", json={"values": {
        "清单编号": "DL-GENERIC-001",
        "协议编号": AGREEMENT_NO,
        "提交人": "法务",
        "items": canonical_items(),
    }})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["entry"]["清单编号"] == "DL-GENERIC-001"

    listing = client.get("/api/delivery_list").json()
    assert listing["total"] == 1
    assert listing["items"][0]["清单编号"] == "DL-GENERIC-001"

    # 其他别名路径同样可达
    assert client.get("/api/delivery-lists").json()["total"] == 1
    assert client.get("/api/handover-lists").json()["total"] == 1
    assert client.get("/api/delivery/overview").json()["list_count"] == 1


def test_submit_route_aliases_and_values_wrapper(client):
    create_signed_agreement(client)
    item = [{"件号": "件甲", "成果名称": "样品", "范围": "样品归还",
             "已归还": True, "协议覆盖": True}]

    for path in ("/api/delivery/submit", "/api/cooperation/delivery-lists"):
        resp = client.post(path, json={
            "清单编号": f"DL-ALIAS-{path[-6:]}", "协议编号": AGREEMENT_NO,
            "提交人": "法务", "items": item,
        })
        assert resp.status_code == 200, path
        assert resp.json()["ok"] is True, (path, resp.text)

    # 通用资源契约 {"values": {...}} 包装也能被专用提交入口解包受理
    wrapped = client.post("/api/delivery", json={"values": {
        "清单编号": "DL-WRAPPER-001", "协议编号": AGREEMENT_NO,
        "items": item,
    }})
    assert wrapped.json()["ok"] is True, wrapped.text

    # GET 别名与详情别名
    listing = client.get("/api/delivery/lists").json()
    assert listing["total"] >= 3
    first_id = listing["items"][0]["id"]
    detail = client.get(f"/api/delivery/lists/{first_id}")
    assert detail.status_code == 200 and detail.json()["id"] == first_id

    # 全局分件动作别名
    data = submit_canonical(client, list_no="DL-ITEM-ALIAS-001")
    phys = find_line(data["entry"], "件乙", "physical_product")
    resp = client.post(f"/api/delivery-items/{phys['line_id']}/issue",
                       json={"mode": "review"})
    assert resp.json()["ok"] is True, resp.text


def test_delivery_service_direct_rules():
    """服务层直接调用也满足幂等与计数（不依赖 HTTP）。"""
    import os
    import tempfile
    os.environ["WORKBENCH_DB"] = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False).name
    from app.store import store
    store.path = type(store.path)(os.environ["WORKBENCH_DB"])
    store.__init__()

    from app.services.cooperation import CooperationService
    from app.services.delivery import DeliveryListService

    cs = CooperationService()
    ag, _ = cs.create_entry({
        "合作方": PARTNER, "合作内容": "件甲样品 件乙照片 实物商品",
        "签署日期": "2025-01-01", "登记编号": AGREEMENT_NO,
    })
    cs.run_action(ag["id"], "签订协议")

    svc = DeliveryListService()
    payload = {"清单编号": "DL-SVC-1", "协议id": ag["id"], "items": canonical_items()}
    r1 = svc.submit_list(payload)
    r2 = svc.submit_list(payload)
    assert r1["ok"] and r2["ok"] and r2["idempotent"] is True
    assert len(r1["list"]["credentials"]) == 2
    assert svc.overview()["credential_count"] == 2

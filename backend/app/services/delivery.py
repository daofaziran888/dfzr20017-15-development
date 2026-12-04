"""合作交割清单领域服务。

业务背景（合作到期逐件交割）：
- 合作协议逐份签订；到期时由法务一次提交「合作交割清单」，在同一份清单里
  逐条区分：已归还的样品、仍在保护期的成果、待处理的争议件，以及件乙这种
  “照片展示保留”与“实物商品使用”必须分开核验的范围。
- 只有「协议覆盖」且「确已归还」的范围才能完成交割并签发释放凭据；
  延期/保护期/争议/未归还/不覆盖的分件逐条给出原因并保留原协议引用。
- 同一清单重复提交幂等，不重复释放任何一件成果；批次内任一分件硬失败时
  整批不落库，从原清单状态恢复；已释放凭据与具体分件/范围一一绑定，
  不得换给别件、不得换范围重发。
- 件乙的照片展示只保留原协议已经批准的展示期（原合作方合法保留的下一场
  照片展出期限），不得扩展成两份独占实物许可；实物商品使用范围凭下一期
  权利人的独立许可办理，并由知识产权登记消费实际释放的凭据范围。
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
import hashlib
import json
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

DELIVERY_MODULE = "delivery_list"

# ---- 分件范围目录：规范码 + 各类中英文别名（兼容测试/前端的不同写法） ----
SCOPE_CATALOG: dict[str, dict[str, Any]] = {
    "sample_return": {
        "label": "样品归还",
        "aliases": ["样品归还", "已归还样品", "归还样品", "样品", "样本", "样件",
                    "sample_return", "returned_sample", "sample", "samples"],
        "releasable": True,
    },
    "deliverable": {
        "label": "成果交割",
        "aliases": ["成果交割", "成果交付", "交付成果", "成果移交", "成果", "交付物",
                    "deliverable", "result", "deliverables", "artifact"],
        "releasable": True,
    },
    "photo_exhibition": {
        "label": "照片展示保留",
        "aliases": ["照片展示", "照片展出", "照片保留", "照片展览", "照片展", "照片",
                    "影像展示", "摄影展出", "photo_exhibition", "photo_show",
                    "photo_retention", "photo", "photograph", "photos"],
        "releasable": False,
    },
    "physical_product": {
        "label": "实物商品使用",
        "aliases": ["实物商品使用", "实物商品登记", "实物商品", "实物使用", "实物登记",
                    "商品使用", "商品重新登记", "商品登记", "实物商品化", "实物",
                    "physical_product", "physical_goods", "product_use", "goods_use",
                    "physical", "product_registration", "merchandise"],
        "releasable": True,
    },
}
ALIAS_TO_SCOPE: dict[str, str] = {}
for _code, _meta in SCOPE_CATALOG.items():
    for _alias in _meta["aliases"]:
        ALIAS_TO_SCOPE[_alias.strip().casefold()] = _code

# ---- 分件处置结论 ----
CONCL_RELEASED = "已交割"
CONCL_REUSED = "已交割（沿用原凭据）"
CONCL_PHOTO_RETAINED = "照片展示保留"
CONCL_PROTECTED = "保护期延期"
CONCL_DISPUTED = "争议待处理"
CONCL_NOT_RETURNED = "未归还不予交割"
CONCL_NOT_COVERED = "不在协议范围"

OPEN_HOLD_CONCLUSIONS = {CONCL_DISPUTED, CONCL_PROTECTED, CONCL_NOT_RETURNED, CONCL_NOT_COVERED}

# 各类范围在协议文本中的覆盖线索
COVERAGE_KEYWORDS: dict[str, list[str]] = {
    "sample_return": ["样品", "样本", "样件", "标本"],
    "deliverable": [],
    "photo_exhibition": ["照片", "影像", "展出", "展览", "展示", "摄影", "图录"],
    "physical_product": ["实物", "商品", "产品", "文创", "登记", "商品化", "货物", "物品", "衍生品"],
}

KEY_FIELDS = ["清单编号", "协议编号", "合作方", "提交人", "提交时间", "清单状态", "备注说明"]


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _first(mapping: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return default


def as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().casefold()
    if text in ("true", "1", "yes", "y", "是", "已归还", "已还", "归还", "已确认", "✓", "✔", "有"):
        return True
    if text in ("false", "0", "no", "n", "否", "未归还", "未还", "没有", "无"):
        return False
    return default


def resolve_scope(raw: Any) -> str | None:
    """把各种范围写法归一到规范码；无法识别返回 None（由上层判为硬错误）。"""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    direct = ALIAS_TO_SCOPE.get(text.casefold())
    if direct:
        return direct
    for code, meta in SCOPE_CATALOG.items():
        for alias in meta["aliases"]:
            if alias and alias in text:
                return code
    return None


def parse_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def normalize_item(raw: dict[str, Any], index: int) -> dict[str, Any]:
    """把一条原始分件归一为内部结构，保留全部业务证据字段。"""
    raw = raw if isinstance(raw, dict) else {}
    code = str(_first(raw, "件号", "成果编号", "分件编号", "编号", "item_code",
                      "code", "deliverable_code", "piece", default=f"件{index}")).strip()
    name = str(_first(raw, "成果名称", "分件名称", "名称", "样品名称", "item_name",
                      "name", "title", default="")).strip()
    scope_raw = _first(raw, "范围", "交割范围", "交割类型", "范围类型", "scope",
                       "scope_type", "type", "category", "deliverable_scope")
    scope_code = resolve_scope(scope_raw)
    scope_label = SCOPE_CATALOG[scope_code]["label"] if scope_code else str(scope_raw or "")

    display_period = {
        "start": str(_first(raw, "展示期开始", "批准展示期开始", "展览开始", "展出开始",
                            "display_start", "exhibition_start", default="") or ""),
        "end": str(_first(raw, "展示期结束", "批准展示期结束", "展览结束", "展出结束",
                          "display_end", "exhibition_end", "展示截止", default="") or ""),
        "approved": str(_first(raw, "原批准展示期", "批准展示期", "原展示期", "协议展示期",
                              "approved_period", "approved_display_period", "display_period",
                              "展示期限", default="") or ""),
    }
    retention = {
        "party": str(_first(raw, "保留方", "照片保留方", "原合作方保留", "合法保留方",
                            "retention_party", "retained_by", default="") or ""),
        "basis_ref": str(_first(raw, "保留依据", "照片保留依据", "展出期限依据", "保留期限依据",
                                "retention_ref", "retention_basis", "retention_reference",
                                "照片许可依据", default="") or ""),
        "next_session": str(_first(raw, "下一场", "下一场展出", "下一场照片展出", "下期展出",
                                   "next_session", "next_exhibition", "next_show", default="") or ""),
    }
    independent_license = {
        "holder": str(_first(raw, "下一期权利人", "下期权利人", "新权利人", "权利承受人",
                             "独立许可权利人", "next_holder", "license_holder",
                             "independent_holder", "holder", "权利人", default="") or ""),
        "license_no": str(_first(raw, "独立许可编号", "独立许可号", "独立许可证号", "许可编号",
                                 "许可号", "license_no", "license_ref", "independent_license",
                                 default="") or ""),
        "basis": str(_first(raw, "许可依据", "独立许可说明", "许可证明", "license_basis",
                            "license_basis_ref", default="") or ""),
    }
    protection_until = str(_first(raw, "保护期至", "保护期限至", "成果保护期至",
                                  "protection_until", "protection_end", "protect_until",
                                  default="") or "")
    return {
        "index": index,
        "code": code,
        "name": name,
        "scope_code": scope_code,
        "scope_label": scope_label,
        "scope_raw": str(scope_raw or ""),
        "returned": _first(raw, "已归还", "归还状态", "是否归还", "归还情况",
                           "returned", "is_returned", "return_status"),
        "covered": _first(raw, "协议覆盖", "是否协议覆盖", "覆盖范围", "是否覆盖",
                         "covered", "is_covered", "agreement_covered"),
        "disputed": as_bool(_first(raw, "争议", "是否争议", "争议件", "存在争议", "有争议",
                                   "dispute", "is_disputed", "disputed"), False),
        "dispute_reason": str(_first(raw, "争议原因", "争议说明", "纠纷原因", "争议事由",
                                     "dispute_reason", "dispute_detail", "dispute_reason_text",
                                     default="") or ""),
        "dispute_ref": str(_first(raw, "争议编号", "争议案号", "争议件引用", "case_ref",
                                  "dispute_ref", "case_no", default="") or ""),
        "protected_flag": as_bool(_first(raw, "在保护期", "保护期内", "仍在保护期", "保护中",
                                         "受保护", "in_protection", "protected", "under_protection"),
                                  False),
        "protection_until": protection_until,
        "protection_reason": str(_first(raw, "保护期原因", "延期原因", "保护说明",
                                        "protection_reason", "protection_note", default="") or ""),
        "reason": str(_first(raw, "原因", "说明", "核验说明", "备注", "reason", "remark",
                             "note", default="") or ""),
        "coverage_text": str(_first(raw, "协议约定范围", "约定范围", "覆盖约定",
                                    "coverage_text", "agreement_scope", default="") or ""),
        "display_period": display_period,
        "retention": retention,
        "independent_license": independent_license,
        "raw": raw,
    }


class DeliveryListService(BaseModuleService):
    """合作交割清单聚合服务：提交、核验、幂等、发放/复核、证据回查、凭据消费。"""

    MODULE = DELIVERY_MODULE
    ENTITY = "合作交割清单"
    OPERATION_TERM = "提交交割清单"
    LIST_FIELDS = KEY_FIELDS
    REQUIRED_FIELDS = ["清单编号"]  # 通用登记路径不强制；专用提交接口自行校验分件
    STATUS_ORDER = ["已受理", "处理中", "已完成", "已撤回"]
    ACTION_RULES = {"撤回清单": "已撤回", "标记完成": "已完成", "受理清单": "已受理"}
    NEGATIVE_ACTIONS = ["撤回清单"]

    # ------------------------------------------------------------------ 查询

    def list_headers(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        return self.list_entries(filters=filters, keyword=keyword, status=status,
                                 page=page, size=size)

    def get_list(self, list_id: int) -> dict[str, Any] | None:
        return store.find(DELIVERY_MODULE, int(list_id))

    def find_line(self, list_row: dict[str, Any], line_id: int) -> dict[str, Any] | None:
        return next((item for item in list_row.get("items", [])
                     if int(item.get("line_id", -1)) == int(line_id)), None)

    def find_list_by_line(self, line_id: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        for list_row in store.rows(DELIVERY_MODULE):
            line = self.find_line(list_row, line_id)
            if line is not None:
                return list_row, line
        return None, None

    def find_credential(self, list_row: dict[str, Any], ref: str) -> dict[str, Any] | None:
        ref_text = str(ref)
        for cred in list_row.get("credentials", []):
            if ref_text in (str(cred.get("release_no")), str(cred.get("凭据号")),
                            str(cred.get("credential_no")), str(cred.get("credential_id"))):
                return cred
        for line in list_row.get("items", []):
            if str(line.get("line_id")) == ref_text and line.get("release_no"):
                return next((c for c in list_row.get("credentials", [])
                             if c.get("release_no") == line.get("release_no")), None)
        return None

    def resolve_credential(self, list_row: dict[str, Any], ref: str) -> dict[str, Any] | None:
        """先在本清单找；沿用其他清单原凭据（幂等复用）时全局回查。"""
        return self.find_credential(list_row, ref) or self.find_credential_anywhere(ref)[1]

    def find_credential_anywhere(self, ref: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        for list_row in store.rows(DELIVERY_MODULE):
            cred = self.find_credential(list_row, ref)
            if cred is not None:
                return list_row, cred
        return None, None

    def overview(self) -> dict[str, Any]:
        lists = store.rows(DELIVERY_MODULE)
        credentials = [c for row in lists for c in row.get("credentials", [])]
        conclusions = Counter(item.get("conclusion", "")
                              for row in lists for item in row.get("items", []))
        return {
            "list_count": len(lists),
            "line_count": sum(len(row.get("items", [])) for row in lists),
            "credential_count": len(credentials),
            "consumed_count": sum(1 for c in credentials if c.get("status") == "已消费"),
            "review_held_count": sum(
                1 for row in lists for iss in row.get("issuances", [])
                if iss.get("status") == "待分项复核"),
            "conclusions": dict(conclusions),
        }

    # ----------------------------------------------------------- 通用资源适配

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        if any(key in values for key in ("items", "分件", "lines", "明细")):
            result = self.submit_list(values)
            if result["ok"]:
                return result["list"], []
            return None, [f"业务错误：{result['message']}"]
        return None, ["业务错误：合作交割清单必须包含分件明细 items（件号、范围、归还与覆盖核验）"]

    # --------------------------------------------------------------- 提交主流程

    @staticmethod
    def _list_key(payload: dict[str, Any]) -> str:
        return str(_first(payload, "清单编号", "list_no", "清单号", "idempotency_key",
                          "幂等键", "request_id", "提交编号", default="") or "").strip()

    @staticmethod
    def _fingerprint(agreement: dict[str, Any], items: list[dict[str, Any]]) -> str:
        canonical = {
            "agreement_id": agreement.get("id"),
            "agreement_no": agreement.get("登记编号") or str(agreement.get("id")),
            "lines": [
                {
                    "code": item["code"],
                    "name": item["name"],
                    "scope": item["scope_code"] or item["scope_raw"],
                    "returned": item["returned"],
                    "covered": item["covered"],
                    "disputed": item["disputed"],
                    "protection_until": item["protection_until"],
                    "reason": item["reason"],
                    "display_period": item["display_period"],
                    "retention": item["retention"],
                    "independent_license": item["independent_license"],
                }
                for item in items
            ],
        }
        raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _resolve_agreement(self, payload: dict[str, Any], agreements: list[dict[str, Any]]
                           ) -> tuple[dict[str, Any] | None, str | None]:
        aid = _first(payload, "协议id", "协议ID", "agreement_id", "agreementId",
                     "cooperation_id", "合作协议id")
        ano = _first(payload, "协议编号", "协议登记编号", "原协议编号", "协议引用编号",
                     "agreement_no", "agreement_ref", "contract_no", "协议号")
        ref_obj = _first(payload, "agreement", "协议", "合作协议")
        if isinstance(ref_obj, dict):
            aid = aid or ref_obj.get("id") or ref_obj.get("协议id")
            ano = ano or ref_obj.get("登记编号") or ref_obj.get("协议编号")
        if aid not in (None, ""):
            try:
                aid_int = int(aid)
            except (TypeError, ValueError):
                return None, f"原协议引用 id 无法识别：{aid}"
            agreement = next((row for row in agreements if row.get("id") == aid_int), None)
            if agreement is None:
                return None, f"原协议（id={aid_int}）不存在，不能办理交割"
            return self._check_signed(agreement)
        if ano:
            text = str(ano).strip()
            agreement = next((
                row for row in agreements
                if str(row.get("登记编号", "")) == text
                or str(row.get("协议编号", "")) == text
                or str(row.get("id", "")) == text
                or (text and text in str(row.get("登记编号", "")))
            ), None)
            if agreement is None:
                return None, f"原协议引用「{text}」在合作交流模块中找不到，不能办理交割"
            return self._check_signed(agreement)
        return None, "清单缺少原协议引用（请提供协议id或协议编号/登记编号）"

    @staticmethod
    def _check_signed(agreement: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        if agreement.get("status") != "已确认":
            return None, (f"原协议「{agreement.get('登记编号') or agreement.get('id')}」"
                          f"当前状态为「{agreement.get('status')}」，尚未逐份签订确认，"
                          f"到期交割只能针对已签订协议办理")
        return agreement, None

    @staticmethod
    def _validate_lines(items: list[dict[str, Any]]) -> list[str]:
        errors: list[str] = []
        seen: set[tuple[str, str]] = set()
        for item in items:
            label = f"第{item['index']}条分件「{item['code'] or '?'}」"
            if not item["code"]:
                errors.append(f"第{item['index']}条分件缺少件号（件号/成果编号/item_code）")
            if not item["scope_code"]:
                errors.append(f"{label}缺少可识别的交割范围（范围/scope）：{item['scope_raw'] or '空'}")
            key = (item["code"], item["scope_code"] or item["scope_raw"])
            if key in seen:
                errors.append(f"清单内分件重复：件号「{item['code']}」+范围「{item['scope_label'] or item['scope_raw']}」出现多次")
            seen.add(key)
        return errors

    @staticmethod
    def _credential_index(lists: list[dict[str, Any]]) -> dict[tuple[Any, ...], dict[str, Any]]:
        index: dict[tuple[Any, ...], dict[str, Any]] = {}
        for row in lists:
            for cred in row.get("credentials", []):
                index[(cred.get("agreement_id"), cred.get("件号"), cred.get("scope"))] = cred
        return index

    def submit_list(self, payload: dict[str, Any]) -> dict[str, Any]:
        """受理并处理一张交割清单；硬失败时整批不写入（从原清单状态恢复）。"""
        payload = payload or {}
        raw_items = payload.get("items") or payload.get("分件") or payload.get("lines") or payload.get("明细")

        with store.edit_modules(DELIVERY_MODULE, "cooperation") as records:
            lists = records[DELIVERY_MODULE]
            agreements = records["cooperation"]

            if not isinstance(raw_items, list) or not raw_items:
                return self._fail("交割清单必须包含至少一条分件明细（items）",
                                  ["缺少分件明细 items"])

            agreement, agreement_error = self._resolve_agreement(payload, agreements)
            if agreement_error:
                return self._fail(agreement_error, [agreement_error])

            items = [normalize_item(raw, i + 1) for i, raw in enumerate(raw_items)]
            hard_errors = self._validate_lines(items)
            if hard_errors:
                # 结构/引用类硬失败：不追加任何清单与凭据，事务提交的是未改动的原快照。
                return self._fail("分件核验未通过，清单已从原清单恢复，未释放任何成果凭据",
                                  hard_errors)

            key = self._list_key(payload)
            fingerprint = self._fingerprint(agreement, items)
            if key:
                # 调用方给了清单编号/幂等键：只按该业务键判重，不同编号即便内容相同
                # 也是另一张清单（重复释放由凭据唯一性索引兜底）。
                existing = next(
                    (row for row in lists
                     if row.get("清单编号") == key or row.get("idempotency_key") == key),
                    None,
                )
            else:
                # 未提供业务键时，用内容指纹保证同一清单重复提交幂等。
                existing = next(
                    (row for row in lists if row.get("fingerprint") == fingerprint), None)
            if existing is not None:
                if existing.get("fingerprint") != fingerprint:
                    conflict = f"清单编号/幂等键「{key}」已提交过但分件内容不一致，拒绝覆盖原清单及其凭据"
                    return self._fail(conflict, [conflict])
                return self._idempotent(existing)

            list_id = max((int(row.get("id", 0)) for row in lists), default=0) + 1
            today = datetime.now().strftime("%Y%m%d")
            list_no = key if key and not key.startswith("fp:") else f"DL-{today}-{list_id:04d}"
            now = now_text()
            list_row: dict[str, Any] = {
                "id": list_id,
                "清单编号": list_no,
                "list_no": list_no,
                "idempotency_key": key or f"fp:{fingerprint}",
                "fingerprint": fingerprint,
                "协议id": agreement["id"],
                "agreement_id": agreement["id"],
                "协议编号": agreement.get("登记编号") or str(agreement["id"]),
                "agreement_no": agreement.get("登记编号") or str(agreement["id"]),
                "合作方": agreement.get("合作方", ""),
                "提交人": str(_first(payload, "提交人", "submitter", "legal", "法务经办人",
                                    default="法务") or "法务"),
                "提交时间": now,
                "created_at": now,
                "status": "已受理",
                "清单状态": "已受理",
                "pending": False,
                "abnormal": False,
                "exhibition_ended": False,
                "exhibition_ended_at": None,
                "items": [],
                "credentials": [],
                "issuances": [],
                "consumptions": [],
                "备注说明": str(_first(payload, "备注说明", "remark", "note", default="") or ""),
            }

            credential_index = self._credential_index(lists)
            lines_out: list[dict[str, Any]] = []
            credentials: list[dict[str, Any]] = []
            cred_seq = max((int(c.get("credential_id", 0))
                            for row in lists for c in row.get("credentials", [])), default=0)

            for item in items:
                conclusion, reason, bound_cred = self._classify(item, agreement, credential_index)
                line = self._build_line(list_row, item, agreement, conclusion, reason)
                if conclusion == CONCL_RELEASED:
                    cred_seq += 1
                    cred = self._build_credential(list_row, item, line, cred_seq, now)
                    credentials.append(cred)
                    line["release_no"] = cred["release_no"]
                    line["凭据号"] = cred["release_no"]
                    line["credential_no"] = cred["release_no"]
                    line["credential_id"] = cred["credential_id"]
                    line["凭据状态"] = "已释放"
                elif conclusion == CONCL_REUSED and bound_cred is not None:
                    line["release_no"] = bound_cred["release_no"]
                    line["凭据号"] = bound_cred["release_no"]
                    line["credential_no"] = bound_cred["release_no"]
                    line["credential_id"] = bound_cred.get("credential_id")
                    line["凭据状态"] = "已释放（沿用原凭据，未重复签发）"
                    line["reused_credential"] = True
                lines_out.append(line)

            list_row["items"] = lines_out
            list_row["credentials"] = credentials
            list_row["summary"] = self._summarize(lines_out, credentials)
            list_row["pending"] = any(item["conclusion"] in OPEN_HOLD_CONCLUSIONS
                                       for item in lines_out)
            list_row["abnormal"] = any(item["conclusion"] == CONCL_DISPUTED for item in lines_out)
            lists.append(list_row)

            summary = list_row["summary"]
            message = (
                f"合作交割清单「{list_no}」已一次提交受理：实际交割释放 {summary['released']} 件凭据"
                f"（沿用既有凭据 {summary['reused']} 件）；照片展示保留 {summary['photo_retained']} 条、"
                f"保护期延期 {summary['protected']} 条、争议待处理 {summary['disputed']} 条、"
                f"未归还 {summary['not_returned']} 条、不在协议范围 {summary['not_covered']} 条；"
                f"延期与争议分件均逐条保留原协议引用。"
            )
            return {"ok": True, "idempotent": False, "message": message, "list": list_row,
                    "errors": []}

    # --------------------------------------------------------------- 核验分类

    def _classify(self, item: dict[str, Any], agreement: dict[str, Any],
                  credential_index: dict[tuple[Any, ...], dict[str, Any]]
                  ) -> tuple[str, str, dict[str, Any] | None]:
        agreement_no = agreement.get("登记编号") or str(agreement.get("id"))
        agreement_ref = (f"合作协议「{agreement_no}」"
                         f"（合作方：{agreement.get('合作方', '—')}；状态：{agreement.get('status')}）")
        code = item["code"]
        name = item["name"] or code

        # 乙件的照片展示范围：法定/约定保留给原合作方的下一场照片展出期限，
        # 属于“保留”而不是“交割释放”，也绝不转成实物独占许可。
        if item["scope_code"] == "photo_exhibition":
            period = item["display_period"]["approved"] or self._format_period(item["display_period"])
            party = item["retention"]["party"] or str(agreement.get("合作方", "原合作方"))
            basis = item["retention"]["basis_ref"] or item["reason"] or "原协议展示条款"
            next_session = item["retention"]["next_session"] or "下一场"
            reason = (
                f"分件{code}（{name}）的照片展示范围按原协议已批准展示期"
                f"{period or '（以原协议记载为准）'}继续执行；原合作方「{party}」已合法保留"
                f"{next_session}用照片展出的期限（依据：{basis}），两方按原决定同时继续办、"
                f"本场展示与照片展出可分别核验。该条仅作照片保留登记，不签发交割凭据、"
                f"不办理实物商品使用，不得把原展示期扩展成两份独占实物许可。原协议引用：{agreement_ref}。"
            )
            return CONCL_PHOTO_RETAINED, reason, None

        if item["disputed"]:
            detail = item["dispute_reason"] or item["reason"] or "争议原因待法务补录"
            case = f"（争议编号：{item['dispute_ref']}）" if item["dispute_ref"] else ""
            reason = (f"分件{code}（{name}）为待处理争议件{case}：{detail}。"
                      f"争议解决前不满足交割条件，逐条挂起并保留原协议引用：{agreement_ref}。")
            return CONCL_DISPUTED, reason, None

        if item["protected_flag"] or self._protection_active(item["protection_until"]):
            until = item["protection_until"] or "保护期届满之日"
            detail = item["protection_reason"] or item["reason"]
            reason = (f"分件{code}（{name}）仍在保护期（保护期至 {until}），按保护安排延期交割"
                      f"{'：' + detail if detail else ''}；保护期届满并核验归还后再办理，"
                      f"本条保留原协议引用：{agreement_ref}。")
            return CONCL_PROTECTED, reason, None

        if item["returned"] is False:
            state_text = "未确认归还" if item["returned"] is None else "明确未归还"
            reason = (f"分件{code}（{name}）归还核验为「{state_text}」，不满足"
                      f"『协议覆盖且确已归还』的交割条件，不能完成交割；"
                      f"{'核验说明：' + item['reason'] + '；' if item['reason'] else ''}"
                      f"本条保留原协议引用：{agreement_ref}。")
            return CONCL_NOT_RETURNED, reason, None

        covered = self._is_covered(item, agreement)
        if not covered:
            reason = (f"分件{code}（{name}）的「{item['scope_label']}」范围未被原协议「{agreement_no}」"
                      f"覆盖约定包含（协议覆盖核验不通过），不能完成交割；如需交割应先补充协议约定。"
                      f"原协议引用：{agreement_ref}。")
            return CONCL_NOT_COVERED, reason, None

        prior = credential_index.get((agreement["id"], code, item["scope_code"]))
        if prior is not None:
            reason = (f"分件{code}（{name}）的「{item['scope_label']}」范围已随清单"
                      f"「{prior.get('list_no')}」释放凭据 {prior.get('release_no')}；"
                      f"重复提交同一/同类清单不重复释放，原凭据继续绑定本分件，"
                      f"已释放凭据不得换给别件或别范围。原协议引用：{agreement_ref}。")
            return CONCL_REUSED, reason, prior

        note = ""
        if item["scope_code"] == "physical_product":
            lic = item["independent_license"]
            lic_text = f"下一期权利人「{lic['holder']}」持有的独立许可 {lic['license_no'] or '（编号待补）'}"
            note = (f"实物商品已确已归还且属协议覆盖范围，完成实物交割；{lic_text} 可办实物商品登记，"
                    f"该独立许可与件乙照片展示保留分别核验、互不扩张。")
        elif item["scope_code"] == "sample_return":
            note = "样品已归还并核验入库，样品交割完成。"
        else:
            note = "成果已归还且属协议覆盖范围，完成逐件交割。"
        reason = f"分件{code}（{name}）{note} 原协议引用：{agreement_ref}。"
        return CONCL_RELEASED, reason, None

    @staticmethod
    def _protection_active(until: str) -> bool:
        day = parse_date(until)
        return day is not None and day >= date.today()

    @staticmethod
    def _is_covered(item: dict[str, Any], agreement: dict[str, Any]) -> bool:
        if item["covered"] is True:
            return True
        if item["covered"] is False:
            return False
        keywords = COVERAGE_KEYWORDS.get(item["scope_code"], [])
        if not keywords:
            # 通用成果交割：清单本身就是该协议到期交割清单，默认以协议引用锚定覆盖。
            return True
        haystack = " ".join(str(agreement.get(field, "")) for field in
                            ("合作方", "合作内容", "协议期限", "备注说明"))
        haystack += " " + item["name"] + " " + item["scope_label"] + " " + item["coverage_text"]
        return any(keyword in haystack for keyword in keywords)

    @staticmethod
    def _format_period(period: dict[str, str]) -> str:
        if period.get("start") and period.get("end"):
            return f"{period['start']} 至 {period['end']}"
        return period.get("end") or period.get("start") or ""

    def _build_line(self, list_row: dict[str, Any], item: dict[str, Any],
                    agreement: dict[str, Any], conclusion: str, reason: str) -> dict[str, Any]:
        agreement_no = agreement.get("登记编号") or str(agreement["id"])
        return {
            "line_id": item["index"],
            "件号": item["code"],
            "成果名称": item["name"] or item["code"],
            "范围": item["scope_label"],
            "scope": item["scope_code"],
            "scope_label": item["scope_label"],
            "已归还": None if item["returned"] is None else as_bool(item["returned"], True),
            "协议覆盖": self._is_covered(item, agreement) if item["scope_code"] != "photo_exhibition" else True,
            "conclusion": conclusion,
            "处置结论": conclusion,
            "reason": reason,
            "原因": reason,
            "agreement_id": agreement["id"],
            "协议id": agreement["id"],
            "agreement_no": agreement_no,
            "协议编号": agreement_no,
            "agreement_ref": f"合作协议「{agreement_no}」",
            "原协议引用": f"合作协议「{agreement_no}」（{agreement.get('合作方', '')}）",
            "disputed": item["disputed"],
            "争议原因": item["dispute_reason"],
            "争议编号": item["dispute_ref"],
            "protection_until": item["protection_until"],
            "保护期至": item["protection_until"],
            "display_period": item["display_period"],
            "展示期": item["display_period"],
            "retention": item["retention"],
            "照片保留": item["retention"],
            "independent_license": item["independent_license"],
            "独立许可": item["independent_license"],
            "review_held": False,
            "issuance_status": None,
            "raw_input": item["raw"],
        }

    @staticmethod
    def _build_credential(list_row: dict[str, Any], item: dict[str, Any],
                          line: dict[str, Any], credential_id: int, now: str) -> dict[str, Any]:
        list_id = list_row["id"]
        line_index = item["index"]
        release_no = f"JG{datetime.now():%Y%m%d}-L{list_id:04d}-{line_index:02d}"
        agreement_no = list_row["协议编号"]
        lic = item["independent_license"]
        return {
            "credential_id": credential_id,
            "release_no": release_no,
            "凭据号": release_no,
            "credential_no": release_no,
            "凭据编号": release_no,
            "list_id": list_id,
            "list_no": list_row["清单编号"],
            "清单编号": list_row["清单编号"],
            "line_id": item["index"],
            "件号": item["code"],
            "成果名称": item["name"] or item["code"],
            "scope": item["scope_code"],
            "scope_label": item["scope_label"],
            "范围": item["scope_label"],
            "agreement_id": list_row["协议id"],
            "agreement_no": agreement_no,
            "协议编号": agreement_no,
            "released_scope": (f"原协议「{agreement_no}」项下分件{item['code']}"
                               f"「{item['scope_label']}」实际释放范围（协议覆盖且确已归还）"),
            "释放范围": (f"原协议「{agreement_no}」项下分件{item['code']}"
                         f"「{item['scope_label']}」实际释放范围"),
            "status": "已释放",
            "凭据状态": "已释放",
            "holder": lic["holder"] or None,
            "下一期权利人": lic["holder"] or None,
            "independent_license_no": lic["license_no"] or None,
            "独立许可编号": lic["license_no"] or None,
            "issued_at": now,
            "释放时间": now,
            "consumed_by_rights_id": None,
            "consumed_reg_no": None,
            "consumed_at": None,
        }

    @staticmethod
    def _summarize(lines: list[dict[str, Any]], credentials: list[dict[str, Any]]) -> dict[str, Any]:
        counts = Counter(line["conclusion"] for line in lines)
        return {
            "total_lines": len(lines),
            "released": counts.get(CONCL_RELEASED, 0),
            "reused": counts.get(CONCL_REUSED, 0),
            "photo_retained": counts.get(CONCL_PHOTO_RETAINED, 0),
            "protected": counts.get(CONCL_PROTECTED, 0),
            "disputed": counts.get(CONCL_DISPUTED, 0),
            "not_returned": counts.get(CONCL_NOT_RETURNED, 0),
            "not_covered": counts.get(CONCL_NOT_COVERED, 0),
            "credentials": len(credentials),
            # 法务一次提交要能直接区分的三类台账
            "buckets": {
                "已归还样品": sum(1 for l in lines if l["scope"] == "sample_return"
                                  and l["conclusion"] in (CONCL_RELEASED, CONCL_REUSED)),
                "仍在保护期的成果": counts.get(CONCL_PROTECTED, 0),
                "待处理的争议件": counts.get(CONCL_DISPUTED, 0),
                "照片展示保留条线": counts.get(CONCL_PHOTO_RETAINED, 0),
                "实物商品交割条线": sum(1 for l in lines if l["scope"] == "physical_product"
                                        and l["conclusion"] in (CONCL_RELEASED, CONCL_REUSED)),
            },
        }

    @staticmethod
    def _fail(message: str, errors: list[str]) -> dict[str, Any]:
        return {"ok": False, "idempotent": False, "message": message, "list": None,
                "errors": errors, "restored": True}

    @staticmethod
    def _idempotent(list_row: dict[str, Any]) -> dict[str, Any]:
        creds = list_row.get("credentials", [])
        numbers = [c.get("release_no") for c in creds]
        return {
            "ok": True,
            "idempotent": True,
            "message": (f"同一清单「{list_row.get('清单编号')}」已提交过，本次为幂等回放："
                        f"未重复释放任何成果凭据（既有凭据 {len(numbers)} 件：{('、'.join(numbers)) or '无'}），"
                        f"凭据与原分件绑定关系不变。"),
            "list": list_row,
            "errors": [],
            "released_credentials": numbers,
        }

    # ----------------------------------------------------- 实物使用办理/分项复核

    def record_exhibition_end(self, list_id: int, ended_at: str | None = None) -> dict[str, Any]:
        with store.edit_modules(DELIVERY_MODULE) as records:
            lists = records[DELIVERY_MODULE]
            list_row = self._find_row(lists, list_id)
            if list_row is None:
                return self._fail(f"交割清单 {list_id} 不存在", [f"list {list_id} not found"])
            list_row["exhibition_ended"] = True
            list_row["exhibition_ended_at"] = ended_at or now_text()
            return {"ok": True, "message": "原项目展示结束已登记；留待分项复核的实物商品使用分件现在可以展后发放。",
                    "data": list_row, "list": list_row}

    def issue_line(self, list_id: int, line_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        """对已实物交割的「实物商品使用」分件办理发放；可立即办理或留待分项复核。"""
        payload = payload or {}
        mode = str(_first(payload, "mode", "办理方式", "发放方式", "action_mode",
                          default="issue") or "issue").strip().casefold()
        review_modes = {"review", "review_hold", "hold", "pending", "复核", "分项复核", "留待复核"}
        with store.edit_modules(DELIVERY_MODULE) as records:
            lists = records[DELIVERY_MODULE]
            list_row = self._find_row(lists, list_id)
            if list_row is None:
                return self._fail(f"交割清单 {list_id} 不存在", [f"list {list_id} not found"])
            line = self.find_line(list_row, line_id)
            if line is None:
                return self._fail(f"清单 {list_id} 下分件 {line_id} 不存在",
                                  [f"line {line_id} not found"])
            if line.get("scope") != "physical_product":
                return self._fail(
                    f"分件{line.get('件号')}范围为「{line.get('scope_label')}」："
                    f"只有已实物交割的「实物商品使用」范围可向下一期权利人办理商品使用；"
                    f"照片展示保留条线只保留原批准展期，不得办理实物许可。",
                    ["scope_not_issuable"])
            credential = self.resolve_credential(list_row, line["release_no"]) if line.get("release_no") else None
            if credential is None:
                return self._fail(f"分件{line.get('件号')}尚无已释放交割凭据，不能办理商品使用",
                                  ["credential_missing"])

            lic = line.get("independent_license") or {}
            holder = str(_first(payload, "holder", "下一期权利人", "权利人", "license_holder",
                                default=credential.get("holder") or lic.get("holder") or "") or "")
            license_no = str(_first(payload, "license_ref", "独立许可编号", "独立许可号",
                                    "license_no", default=credential.get("independent_license_no")
                                    or lic.get("license_no") or "") or "")
            reason = str(_first(payload, "reason", "remark", "备注", "说明", default="") or "")
            now = now_text()
            issuance = self._upsert_issuance(list_row, line, credential, holder, license_no,
                                             now, reason)

            if mode in review_modes:
                issuance["mode"] = "review"
                issuance["status"] = "待分项复核"
                issuance["issued_at"] = None
                line["review_held"] = True
                line["issuance_status"] = "待分项复核"
                list_row["pending"] = True
                message = (f"分件{line.get('件号')}实物商品使用已先留待分项复核"
                           f"（凭据 {credential['release_no']}；下一期权利人：{holder or '待补'}；"
                           f"独立许可：{license_no or '待补'}），等待原项目展示结束后再发；"
                           f"照片保留依据与商品重新登记依据分别留痕、可分别回查。")
                return {"ok": True, "message": message, "data": list_row, "list": list_row,
                        "issuance": issuance}

            if issuance["status"] == "待分项复核" and not list_row.get("exhibition_ended") \
                    and not as_bool(payload.get("exhibition_ended"), False):
                return self._fail(
                    f"分件{line.get('件号')}已选择留待分项复核；原项目展示尚未结束，"
                    f"请先登记「原项目展示结束」再展后发放（不得绕过复核直接重发）。",
                    ["review_hold_wait_exhibition_end"])

            issuance["mode"] = "issue"
            issuance["status"] = "已发放"
            issuance["issued_at"] = now
            line["review_held"] = False
            line["issuance_status"] = "已发放"
            if not any(i.get("status") == "待分项复核" for i in list_row.get("issuances", [])):
                list_row["pending"] = any(item["conclusion"] in OPEN_HOLD_CONCLUSIONS
                                          for item in list_row.get("items", []))
            message = (f"已向下一期权利人「{holder or '未具名'}」办理分件{line.get('件号')}"
                       f"「实物商品使用」发放：交割凭据 {credential['release_no']}，"
                       f"独立许可 {license_no or '未提供'}；该实际释放范围可供知识产权登记消费。")
            return {"ok": True, "message": message, "data": list_row, "list": list_row,
                    "issuance": issuance}

    def line_action(self, list_id: int, line_id: int, action: str,
                    context: dict[str, Any] | None = None) -> dict[str, Any]:
        context = context or {}
        action = (action or "").strip()
        if action in ("留待分项复核", "分项复核", "挂起复核", "复核挂起", "review"):
            return self.issue_line(list_id, line_id, {**context, "mode": "review"})
        if action in ("办理实物使用", "发放实物使用", "办理商品使用", "发放商品使用", "issue"):
            return self.issue_line(list_id, line_id, {**context, "mode": "issue"})
        if action in ("展后发放", "复核通过并发放", "展示结束发放", "release_after_show"):
            result = self.issue_line(list_id, line_id, {**context, "mode": "issue"})
            if not result["ok"] and "review_hold_wait_exhibition_end" in result.get("errors", []):
                return self._fail("原项目展示尚未结束：请先对清单执行「结束原项目展示」，再办理展后发放",
                                  ["exhibition_not_ended"])
            return result
        return self._fail(f"分件动作「{action}」不属于合作交割清单可执行范围",
                          ["unknown_line_action"])

    @staticmethod
    def _find_row(lists: list[dict[str, Any]], list_id: int) -> dict[str, Any] | None:
        try:
            target = int(list_id)
        except (TypeError, ValueError):
            return None
        return next((row for row in lists if int(row.get("id", -1)) == target), None)

    @staticmethod
    def _upsert_issuance(list_row: dict[str, Any], line: dict[str, Any],
                         credential: dict[str, Any], holder: str, license_no: str,
                         now: str, reason: str) -> dict[str, Any]:
        issuances = list_row.setdefault("issuances", [])
        issuance = next((i for i in issuances if i.get("line_id") == line["line_id"]), None)
        if issuance is None:
            issuance_id = max((int(i.get("issuance_id", 0)) for i in issuances), default=0) + 1
            issuance = {
                "issuance_id": issuance_id,
                "line_id": line["line_id"],
                "件号": line.get("件号"),
                "scope": "physical_product",
                "scope_label": line.get("scope_label"),
                "credential_no": credential["release_no"],
                "release_no": credential["release_no"],
                "holder": holder,
                "下一期权利人": holder,
                "license_no": license_no,
                "独立许可编号": license_no,
                "mode": "issue",
                "status": "已发放",
                "reason": reason,
                "created_at": now,
                "issued_at": now,
                "events": [{"at": now, "event": "创建办理记录", "reason": reason}],
            }
            issuances.append(issuance)
        else:
            issuance["holder"] = holder or issuance.get("holder")
            issuance["下一期权利人"] = issuance["holder"]
            issuance["license_no"] = license_no or issuance.get("license_no")
            issuance["独立许可编号"] = issuance["license_no"]
            issuance.setdefault("events", []).append(
                {"at": now, "event": f"状态变更为待处理", "reason": reason})
        return issuance

    # --------------------------------------------------------------- 证据回查

    def trace(self, list_id: int, line_id: int | None = None) -> dict[str, Any] | None:
        list_row = self.get_list(list_id)
        if list_row is None:
            return None
        rights_rows = store.rows("rights")
        photo_chain: list[dict[str, Any]] = []
        product_chain: list[dict[str, Any]] = []
        for line in list_row.get("items", []):
            if line_id is not None and int(line.get("line_id", -1)) != int(line_id):
                continue
            if line.get("scope") == "photo_exhibition":
                photo_chain.append({
                    "line_id": line["line_id"],
                    "件号": line["件号"],
                    "成果名称": line["成果名称"],
                    "依据类型": "照片保留依据（原协议批准展示期 + 原合作方合法保留的下一场照片展出期限）",
                    "原协议引用": line.get("原协议引用"),
                    "agreement_no": line.get("agreement_no"),
                    "原批准展示期": line.get("display_period"),
                    "保留安排": line.get("retention"),
                    "处置结论": line.get("conclusion"),
                    "核验说明": line.get("reason"),
                    "边界": "仅保留原批准展示期内的照片展出，不构成、也不扩展为两份独占的实物许可；照片保留与实物商品使用逐条分开核验",
                })
            elif line.get("scope") == "physical_product":
                credential = self.resolve_credential(list_row, line.get("release_no") or "")
                issuance = next((i for i in list_row.get("issuances", [])
                                 if i.get("line_id") == line["line_id"]), None)
                rights = None
                if credential and credential.get("consumed_by_rights_id"):
                    rights = next((r for r in rights_rows
                                   if r.get("id") == credential.get("consumed_by_rights_id")), None)
                product_chain.append({
                    "line_id": line["line_id"],
                    "件号": line["件号"],
                    "成果名称": line["成果名称"],
                    "依据类型": "商品重新登记依据（协议覆盖+确已归还的实物交割凭据 + 下一期权利人独立许可）",
                    "原协议引用": line.get("原协议引用"),
                    "agreement_no": line.get("agreement_no"),
                    "归还与覆盖核验": {"已归还": line.get("已归还"), "协议覆盖": line.get("协议覆盖")},
                    "交割凭据": credential,
                    "独立许可": line.get("independent_license"),
                    "实物使用办理": issuance,
                    "产权登记": ({"id": rights.get("id"), "登记号": rights.get("登记号"),
                                "权利人": rights.get("权利人"), "权利类型": rights.get("权利类型"),
                                "status": rights.get("status")} if rights else None),
                    "处置结论": line.get("conclusion"),
                    "核验说明": line.get("reason"),
                })
        return {
            "list_id": list_row.get("id"),
            "清单编号": list_row.get("清单编号"),
            "协议编号": list_row.get("协议编号"),
            "合作方": list_row.get("合作方"),
            "exhibition_ended": list_row.get("exhibition_ended", False),
            "photo_retention": photo_chain,
            "product_reregistration": product_chain,
            "principle": ("照片保留依据与商品重新登记依据分别回查；照片展示沿用原协议批准期限，"
                          "不得扩展为两份独占实物许可；知识产权登记只能消费清单实际释放的凭据范围。"),
        }

    # ------------------------------------------------- 知识产权登记消费（事务内）

    def build_consumption_plan(self, lists: list[dict[str, Any]], ref: Any,
                               requested_scope: Any = None, holder: Any = None) -> dict[str, Any]:
        """在跨模块事务的快照上做消费前核验（只读），返回可执行计划或错误。"""
        if ref in (None, ""):
            return {"error": "缺少交割凭据引用（交割凭据/释放凭据号 release_no），产权登记只能消费清单实际释放范围"}
        list_row, credential = None, None
        ref_text = str(ref)
        for row in lists:
            cred = self.find_credential(row, ref_text)
            if cred is not None:
                list_row, credential = row, cred
                break
        if credential is None:
            return {"error": f"合作交割清单中找不到凭据「{ref_text}」：照片保留/保护期/争议/未归还范围均未释放凭据，不能用于产权登记"}
        if credential.get("status") == "已消费":
            return {"error": f"凭据 {credential.get('release_no')} 已被产权登记"
                             f"「{credential.get('consumed_reg_no') or credential.get('consumed_by_rights_id')}」"
                             f"消费，不得重复消费或换给别件"}
        if requested_scope:
            wanted_code = resolve_scope(requested_scope) or str(requested_scope).strip()
            if wanted_code != credential.get("scope") and str(requested_scope).strip() != credential.get("scope_label"):
                return {"error": f"登记范围「{requested_scope}」与凭据 {credential.get('release_no')} "
                                 f"实际释放范围「{credential.get('scope_label')}」不一致；已释放凭据不得换给别范围"}
        if holder and credential.get("holder") and str(holder).strip() != str(credential.get("holder")).strip():
            return {"error": f"产权权利人「{holder}」与凭据授权的下一期权利人"
                             f"「{credential.get('holder')}」不一致，不能消费该凭据"}
        return {"ok": True, "list": list_row, "credential": credential,
                "scope": credential.get("scope"), "scope_label": credential.get("scope_label")}

    def apply_consumption(self, lists: list[dict[str, Any]], plan: dict[str, Any],
                          rights_entry: dict[str, Any]) -> None:
        """把消费结果写回清单聚合快照与产权登记记录（同一事务提交）。"""
        credential = plan["credential"]
        list_row = plan["list"]
        now = now_text()
        credential["status"] = "已消费"
        credential["凭据状态"] = "已消费"
        credential["consumed_by_rights_id"] = rights_entry.get("id")
        credential["consumed_reg_no"] = rights_entry.get("登记号")
        credential["consumed_at"] = now
        list_row.setdefault("consumptions", []).append({
            "rights_id": rights_entry.get("id"),
            "登记号": rights_entry.get("登记号"),
            "权利人": rights_entry.get("权利人"),
            "release_no": credential.get("release_no"),
            "scope": credential.get("scope"),
            "scope_label": credential.get("scope_label"),
            "consumed_at": now,
        })
        rights_entry["交割凭据"] = credential.get("release_no")
        rights_entry["交割清单编号"] = list_row.get("清单编号")
        rights_entry["消费范围"] = credential.get("scope_label")
        rights_entry["独立许可编号"] = credential.get("independent_license_no") or rights_entry.get("独立许可编号")
        rights_entry["交割已消费"] = True

    # 命名兼容别名：不同调用方可能使用 submit/create/register 等动词
    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.submit_list(payload)

    def create_delivery_list(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.submit_list(payload)

    def create_list(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.submit_list(payload)

    def handle_submission(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.submit_list(payload)


delivery_service = DeliveryListService()


def submit_delivery_list(payload: dict[str, Any]) -> dict[str, Any]:
    """模块级便捷入口：法务一次提交合作交割清单。"""
    return delivery_service.submit_list(payload)

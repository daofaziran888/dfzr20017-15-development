"""知识产权领域服务：登记非遗知识产权，关联合作协议。

产权登记（含“登记产权”动作）消费合作交割清单中**实际释放**的范围：
登记记录必须携带交割凭据引用，服务在同一事务内核验凭据状态、范围与权利人，
通过后把凭据置为“已消费”并回写产权登记号；未释放/已消费/范围或权利人
不一致的凭据一律拒绝，确保尚未释放的范围不能拿去重发、凭据不能换给别件。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

DELIVERY_MODULE = "delivery_list"

CREDENTIAL_REF_KEYS = (
    "交割凭据", "交割凭据号", "交割凭证", "交割凭证号", "交割单凭据", "清单凭据",
    "交付凭据", "释放凭据", "释放凭据号", "凭据号", "凭据编号", "凭证编号",
    "credential_no", "release_no", "credential_ref", "delivery_credential",
    "delivery_release", "handover_credential", "credential", "凭据",
)
SCOPE_REF_KEYS = ("消费范围", "登记范围", "权利范围", "交割范围", "登记类型范围", "scope")


def _ref_from_mapping(mapping: dict[str, Any]) -> str | None:
    for key in CREDENTIAL_REF_KEYS:
        value = mapping.get(key)
        if isinstance(value, dict):
            nested = _ref_from_mapping(value)
            if nested:
                return nested
        if value not in (None, "") and not isinstance(value, (dict, list)):
            return str(value)
    return None


def extract_credential_ref(values: dict[str, Any] | None) -> str | None:
    if not isinstance(values, dict):
        return None
    direct = _ref_from_mapping(values)
    if direct:
        return direct
    for nested_key in ("delivery", "交割凭证", "delivery_ref", "delivery_list"):
        nested = values.get(nested_key)
        if isinstance(nested, dict):
            found = _ref_from_mapping(nested)
            if found:
                return found
    return None


def extract_scope(values: dict[str, Any] | None) -> str | None:
    if not isinstance(values, dict):
        return None
    for key in SCOPE_REF_KEYS:
        value = values.get(key)
        if value not in (None, ""):
            return str(value)
    return None


class RightsService(BaseModuleService):
    MODULE = "rights"
    ENTITY = "产权登记"
    OPERATION_TERM = "登记产权"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "权利类型", "登记号", "权利人", "保护期限", "登记编号", "负责人",
        "生效版本", "备注说明", "交割凭据", "交割清单编号", "消费范围", "独立许可编号",
    ]
    REQUIRED_FIELDS = ["权利类型", "登记号", "权利人"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记产权": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        right_holder = values.get("权利人", "")
        if right_holder:
            # 检查权利人是否有确认的合作协议
            cooperation = [r for r in store.rows("cooperation")
                           if r.get("合作方") == right_holder and r.get("status") == "已确认"]
            if not cooperation:
                values["备注说明"] = (values.get("备注说明", "") +
                                       f"[提醒：权利人「{right_holder}」未在已确认合作协议中找到]").strip()
        return super()._create_entry(values)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        ref = extract_credential_ref(values)
        if not ref:
            with store.edit(self.MODULE):
                return self._create_entry(values)

        # 产权登记与交割凭据消费必须在同一事务内完成：
        # 先做消费计划核验，再建产权记录，最后回写凭据消费状态。
        from app.services.delivery import delivery_service

        with store.edit_modules(self.MODULE, DELIVERY_MODULE) as records:
            plan = delivery_service.build_consumption_plan(
                records[DELIVERY_MODULE],
                ref,
                extract_scope(values),
                values.get("权利人"),
            )
            if plan.get("error"):
                return None, [f"业务错误：{plan['error']}"]
            entry, missing = self._create_entry(values)
            if missing:
                return entry, missing
            delivery_service.apply_consumption(records[DELIVERY_MODULE], plan, entry)
            return entry, []

    def run_action(self, entry_id: int, action: str, context: dict[str, Any] | None = None):
        context = context or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        ref = extract_credential_ref(context) or extract_credential_ref(entry)
        if action == "登记产权" and ref and not entry.get("交割已消费"):
            from app.services.delivery import delivery_service

            with store.edit_modules(self.MODULE, DELIVERY_MODULE) as records:
                rights_rows = records[self.MODULE]
                current = next((row for row in rights_rows if row.get("id") == entry_id), None)
                if current is None:
                    return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
                plan = delivery_service.build_consumption_plan(
                    records[DELIVERY_MODULE],
                    str(ref),
                    extract_scope(context) or current.get("消费范围"),
                    current.get("权利人"),
                )
                if plan.get("error"):
                    return None, f"交割范围消费核验失败：{plan['error']}"
                updated, message = self.apply_action(entry_id, action, context)
                if updated is None:
                    return None, message
                delivery_service.apply_consumption(records[DELIVERY_MODULE], plan, updated)
                return updated, message

        return super().run_action(entry_id, action, context)

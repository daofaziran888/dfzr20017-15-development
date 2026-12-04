"""合作交割清单 HTTP 接口。

主路径使用 REST 名词 ``/api/delivery-lists``；同时保留 /api/delivery、
/api/cooperation/delivery-lists、/api/delivery_list 等别名，便于不同调用方
（法务工作台、跨模块脚本、回归测试）按同一契约访问。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas import ActionPayload, ActionResult
from app.services.delivery import delivery_service

router = APIRouter(tags=["合作交割清单"])


def _submit_response(result: dict[str, Any]) -> dict[str, Any]:
    """统一返回体：同时给出 ok/message 与 entry/list，兼容 ActionResult 调用方。"""
    return {
        "ok": bool(result.get("ok")),
        "message": result.get("message", ""),
        "entry": result.get("list"),
        "list": result.get("list"),
        "idempotent": bool(result.get("idempotent")),
        "errors": result.get("errors", []),
        "restored": bool(result.get("restored")),
    }


def _action_response(result: dict[str, Any]) -> ActionResult:
    return ActionResult(
        ok=bool(result.get("ok")),
        message=result.get("message", ""),
        entry=result.get("data") or result.get("list") or result.get("issuance"),
    )


# ---------------------------------------------------------------- 提交清单

def _unwrap_body(body: dict[str, Any]) -> dict[str, Any]:
    """兼容两种请求体：专用接口直接提交清单字段，或通用资源契约的 {"values": {...}}。"""
    if isinstance(body, dict) and isinstance(body.get("values"), dict):
        return dict(body["values"])
    return body or {}


@router.post("/api/delivery-lists")
@router.post("/api/delivery/submit")
@router.post("/api/delivery")
@router.post("/api/handover-lists")
@router.post("/api/cooperation/delivery-lists")
def submit_delivery_list(body: dict[str, Any]) -> dict[str, Any]:
    """法务一次提交合作交割清单（含逐条分件）；同清单重复提交幂等。"""
    return _submit_response(delivery_service.submit_list(_unwrap_body(body)))


# ---------------------------------------------------------------- 查询清单

@router.get("/api/delivery-lists")
@router.get("/api/delivery/lists")
@router.get("/api/delivery")
@router.get("/api/handover-lists")
@router.get("/api/cooperation/delivery-lists")
def list_delivery_lists(
    request: Request,
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in delivery_service.LIST_FIELDS and value.strip()
    }
    items, total = delivery_service.list_entries(
        filters=filters, status=status, page=page, size=size)
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/api/delivery/overview")
def delivery_overview() -> dict[str, Any]:
    return delivery_service.overview()


@router.get("/api/delivery-lists/{list_id:int}")
@router.get("/api/delivery/lists/{list_id:int}")
@router.get("/api/cooperation/delivery-lists/{list_id:int}")
def get_delivery_list(list_id: int) -> dict[str, Any]:
    list_row = delivery_service.get_list(list_id)
    if list_row is None:
        raise HTTPException(status_code=404, detail=f"合作交割清单 {list_id} 不存在")
    return list_row


@router.get("/api/delivery/credentials/{credential_no}")
def get_credential(credential_no: str) -> dict[str, Any]:
    list_row, credential = delivery_service.find_credential_anywhere(credential_no)
    if credential is None:
        raise HTTPException(status_code=404, detail=f"交割凭据 {credential_no} 不存在")
    return {"ok": True, "credential": credential, "list_id": list_row.get("id"),
            "清单编号": list_row.get("清单编号")}


# ------------------------------------------------------- 展示结束 / 发放复核

@router.post("/api/delivery-lists/{list_id:int}/exhibition-end", response_model=ActionResult)
@router.post("/api/delivery/lists/{list_id:int}/exhibition-end", response_model=ActionResult)
def record_exhibition_end(list_id: int, body: dict[str, Any] | None = None) -> ActionResult:
    body = body or {}
    result = delivery_service.record_exhibition_end(
        list_id, ended_at=body.get("ended_at") or body.get("结束时间"))
    if not result["ok"]:
        return ActionResult(ok=False, message=result["message"])
    return _action_response(result)


@router.post("/api/delivery-lists/{list_id:int}/lines/{line_id:int}/issue", response_model=ActionResult)
@router.post("/api/delivery/lists/{list_id:int}/lines/{line_id:int}/issue", response_model=ActionResult)
def issue_delivery_line(list_id: int, line_id: int, body: dict[str, Any] | None = None) -> ActionResult:
    return _action_response(delivery_service.issue_line(list_id, line_id, body or {}))


@router.post("/api/delivery-lists/{list_id:int}/lines/{line_id:int}/actions", response_model=ActionResult)
@router.post("/api/delivery/lists/{list_id:int}/lines/{line_id:int}/actions", response_model=ActionResult)
def delivery_line_action(list_id: int, line_id: int, payload: ActionPayload) -> ActionResult:
    context = payload.model_dump()
    return _action_response(
        delivery_service.line_action(list_id, line_id, payload.action.strip(), context))


@router.post("/api/delivery-lists/{list_id:int}/actions", response_model=ActionResult)
@router.post("/api/delivery/lists/{list_id:int}/actions", response_model=ActionResult)
def delivery_list_action(list_id: int, payload: ActionPayload) -> ActionResult:
    action = payload.action.strip()
    if action in ("结束原项目展示", "确认展示结束", "原项目展示结束", "展示结束"):
        return _action_response(delivery_service.record_exhibition_end(
            list_id, ended_at=payload.remark))
    return ActionResult(ok=False, message=f"清单动作「{action}」不属于合作交割清单可执行范围")


# 以分件全局 id 为入口的别名（只有一张清单或调用方只持有 line_id 时使用）
@router.post("/api/delivery-items/{line_id:int}/issue", response_model=ActionResult)
def issue_delivery_item(line_id: int, body: dict[str, Any] | None = None) -> ActionResult:
    body = body or {}
    list_row, line = delivery_service.find_list_by_line(line_id)
    if list_row is None:
        return ActionResult(ok=False, message=f"交割分件 {line_id} 不存在")
    list_id = body.get("list_id") or body.get("清单id") or list_row["id"]
    return _action_response(delivery_service.issue_line(int(list_id), line_id, body))


@router.post("/api/delivery-items/{line_id:int}/actions", response_model=ActionResult)
def delivery_item_action(line_id: int, payload: ActionPayload) -> ActionResult:
    list_row, _line = delivery_service.find_list_by_line(line_id)
    if list_row is None:
        return ActionResult(ok=False, message=f"交割分件 {line_id} 不存在")
    context = payload.model_dump()
    list_id = context.get("list_id") or context.get("清单id") or list_row["id"]
    return _action_response(
        delivery_service.line_action(int(list_id), line_id, payload.action.strip(), context))


# ---------------------------------------------------------------- 证据回查

@router.get("/api/delivery-lists/{list_id:int}/trace")
@router.get("/api/delivery/lists/{list_id:int}/trace")
def delivery_trace(list_id: int, line_id: int | None = Query(default=None)) -> dict[str, Any]:
    trace = delivery_service.trace(list_id, line_id=line_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"合作交割清单 {list_id} 不存在")
    return trace


@router.get("/api/delivery-lists/{list_id:int}/lines/{line_id:int}/trace")
def delivery_line_trace(list_id: int, line_id: int) -> dict[str, Any]:
    trace = delivery_service.trace(list_id, line_id=line_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"合作交割清单 {list_id} 不存在")
    return trace


# ------------------------------------------------- 产权登记显式消费凭据（别名）

@router.post("/api/rights/{rights_id:int}/consume-delivery", response_model=ActionResult)
def rights_consume_delivery(rights_id: int, body: dict[str, Any] | None = None) -> ActionResult:
    """对已创建的产权登记补做交割范围消费（与 /api/rights 创建时带凭据等价）。"""
    from app.store import store

    body = body or {}
    rights_entry = store.find("rights", rights_id)
    if rights_entry is None:
        raise HTTPException(status_code=404, detail=f"产权登记 {rights_id} 不存在")
    ref = body.get("交割凭据") or body.get("release_no") or body.get("credential_no") \
        or rights_entry.get("交割凭据")
    scope = body.get("消费范围") or body.get("scope") or rights_entry.get("消费范围")
    from app.services.delivery import delivery_service as svc

    with store.edit_modules("rights", "delivery_list") as records:
        plan = svc.build_consumption_plan(
            records["delivery_list"], ref, scope, rights_entry.get("权利人"))
        if plan.get("error"):
            return ActionResult(ok=False, message=plan["error"])
        current = next((r for r in records["rights"] if r.get("id") == rights_id), rights_entry)
        svc.apply_consumption(records["delivery_list"], plan, current)
        return ActionResult(ok=True,
                            message=f"产权登记 {rights_id} 已消费交割凭据 {plan['credential'].get('release_no')}"
                                    f"的实际释放范围「{plan.get('scope_label')}」",
                            entry=current)

"""兼容模块名：合作交割清单服务（规范实现见 app.services.delivery）。"""
from __future__ import annotations

from app.services.delivery import (
    DELIVERY_MODULE,
    SCOPE_CATALOG,
    DeliveryListService,
    delivery_service,
    normalize_item,
    resolve_scope,
    submit_delivery_list,
)

# 参考实现若以模块 key 命名服务类，可直接使用 DeliveryService 这一别名。
DeliveryService = DeliveryListService

__all__ = [
    "DELIVERY_MODULE",
    "SCOPE_CATALOG",
    "DeliveryListService",
    "DeliveryService",
    "delivery_service",
    "normalize_item",
    "resolve_scope",
    "submit_delivery_list",
]

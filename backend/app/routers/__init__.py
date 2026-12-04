"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import business, delivery, resource

# delivery 必须在 resource 之前注册：/api/delivery-lists 等专用路径
# 优先于 /api/{module} 动态资源路由匹配。
ROUTERS = [business, delivery, resource]

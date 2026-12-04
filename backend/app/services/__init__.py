"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.heritage_item import HeritageItemService
from app.services.inheritor import InheritorService
from app.services.skill_record import SkillRecordService
from app.services.workshop import WorkshopService
from app.services.training import TrainingService
from app.services.exhibition import ExhibitionService
from app.services.survey import SurveyService
from app.services.endangerment import EndangermentService
from app.services.funding import FundingService
from app.services.audit import AuditService
from app.services.documentation import DocumentationService
from app.services.restoration import RestorationService
from app.services.product_dev import ProductDevService
from app.services.festival import FestivalService
from app.services.digital_archive import DigitalArchiveService
from app.services.cooperation import CooperationService
from app.services.rights import RightsService
from app.services.annual_report import AnnualReportService
from app.services.delivery import DeliveryListService, delivery_service

SERVICES: dict[str, BaseModuleService] = {
    "heritage_item": HeritageItemService(),
    "inheritor": InheritorService(),
    "skill_record": SkillRecordService(),
    "workshop": WorkshopService(),
    "training": TrainingService(),
    "exhibition": ExhibitionService(),
    "survey": SurveyService(),
    "endangerment": EndangermentService(),
    "funding": FundingService(),
    "audit": AuditService(),
    "documentation": DocumentationService(),
    "restoration": RestorationService(),
    "product_dev": ProductDevService(),
    "festival": FestivalService(),
    "digital_archive": DigitalArchiveService(),
    "cooperation": CooperationService(),
    "rights": RightsService(),
    "annual_report": AnnualReportService(),
}


# 合作交割清单是跨合作协议与知识产权的聚合清单，使用专用路由与聚合服务；
# 同时把常见模块 key 别名解析到同一服务，使通用资源路由 /api/{module} 也能受理。
DELIVERY_KEY_ALIASES = {
    "delivery_list", "delivery-list", "delivery_lists", "delivery-lists",
    "delivery", "deliveries", "handover_list", "handover", "handover_lists",
    "cooperation_delivery", "cooperation-delivery", "交割清单", "合作交割清单",
}


def service_for(module: str) -> BaseModuleService | None:
    if module in SERVICES:
        return SERVICES[module]
    if module in DELIVERY_KEY_ALIASES:
        return delivery_service
    return None

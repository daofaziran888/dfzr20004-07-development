"""换班可接泊位路由：检索、预约、延长复核、靠泊核验。

路由层只做参数接收和异常转译，全部业务判断在 PortBerthService 内完成。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.services.berth_time import WindowError
from app.services.port_berth import PortBerthService

router = APIRouter(prefix="/api/port-berth", tags=["换班可接泊位"])
service = PortBerthService()


def _fail(message: str) -> dict[str, Any]:
    return {"ok": False, "message": message}


class SearchPayload(BaseModel):
    port: str
    vessel_length: Any
    arrival_time: Any


class ReservationPayload(BaseModel):
    berth_id: int
    port: str
    vessel_length: Any
    arrival_time: Any
    window_start: Any
    window_end: Any
    vessel_name: str | None = None
    voyage_id: int | None = None


class ReservationNoPayload(BaseModel):
    reservation_no: str


class ExtensionPayload(BaseModel):
    berth_id: int
    vessel_name: str
    window_start: Any
    window_end: Any
    reason: str | None = None


class ExtensionReviewPayload(BaseModel):
    application_no: str
    approve: bool = True


class BerthingPayload(BaseModel):
    reservation_no: str
    port: str
    actual_start: Any
    actual_end: Any


@router.post("/available-search")
def available_search(payload: SearchPayload):
    """按 港口 + 船长 + 到港时间 一起检索可接泊位。"""
    try:
        result = service.search_available(
            port=payload.port,
            vessel_length=payload.vessel_length,
            arrival_time=payload.arrival_time,
        )
    except WindowError as exc:
        return _fail(str(exc))
    return {"ok": True, **result}


@router.post("/reservations")
def create_reservation(payload: ReservationPayload):
    """提交带具体时段的预约，返回泊位预约号及释放时刻快照。"""
    try:
        record = service.create_reservation(
            berth_id=payload.berth_id,
            port=payload.port,
            vessel_length=payload.vessel_length,
            arrival_time=payload.arrival_time,
            window_start=payload.window_start,
            window_end=payload.window_end,
            vessel_name=payload.vessel_name,
            voyage_id=payload.voyage_id,
        )
    except WindowError as exc:
        return _fail(str(exc))
    return {"ok": True, "message": "可接泊位预约已提交", "entry": record}


@router.get("/reservations/{reservation_no}")
def get_reservation(reservation_no: str):
    """回查已提交预约：当时看到的释放时刻快照与请求时段。"""
    record = service.get_reservation(reservation_no)
    if record is None:
        return _fail(f"预约号 {reservation_no} 不存在")
    return {"ok": True, "entry": record}


@router.get("/reservations")
def list_reservations(berth_id: int | None = None):
    return {"ok": True, "items": service.list_reservations(berth_id=berth_id)}


@router.post("/reservations/confirm")
def confirm_reservation(payload: ReservationNoPayload):
    try:
        record = service.confirm_reservation(payload.reservation_no)
    except WindowError as exc:
        return _fail(str(exc))
    return {"ok": True, "message": "预约已确认", "entry": record}


@router.post("/reservations/withdraw")
def withdraw_reservation(payload: ReservationNoPayload):
    try:
        record = service.withdraw_reservation(payload.reservation_no)
    except WindowError as exc:
        return _fail(str(exc))
    return {"ok": True, "message": "预约已撤回", "entry": record}


@router.post("/extensions")
def request_extension(payload: ExtensionPayload):
    """在泊后船申请延长占用，进入待港方复核。"""
    try:
        record = service.request_extension(
            berth_id=payload.berth_id,
            vessel_name=payload.vessel_name,
            window_start=payload.window_start,
            window_end=payload.window_end,
            reason=payload.reason,
        )
    except WindowError as exc:
        return _fail(str(exc))
    return {"ok": True, "message": "延长占用申请已提交，待港方复核", "entry": record}


@router.post("/extensions/review")
def review_extension(payload: ExtensionReviewPayload):
    """港方复核延长申请：通过则推进释放时刻并联动在途预约。"""
    try:
        record = service.review_extension(payload.application_no, approve=payload.approve)
    except WindowError as exc:
        return _fail(str(exc))
    action = "通过" if payload.approve else "驳回"
    return {"ok": True, "message": f"延长申请已{action}", "entry": record}


@router.get("/extensions")
def list_extensions(berth_id: int | None = None):
    return {"ok": True, "items": service._extensions(berth_id)}


@router.post("/voyage-berthing-check")
def voyage_berthing_check(payload: BerthingPayload):
    """航次计划确认靠泊：凭预约号校验港口和实际靠泊窗口。"""
    try:
        result = service.verify_voyage_berthing(
            reservation_no=payload.reservation_no,
            port=payload.port,
            actual_start=payload.actual_start,
            actual_end=payload.actual_end,
        )
    except WindowError as exc:
        return _fail(str(exc))
    return result

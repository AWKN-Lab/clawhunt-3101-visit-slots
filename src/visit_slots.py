# -*- coding: utf-8 -*-
"""参观时段排班与预约查询后台接口（ClawHunt #3101，任务编码 S4-SITE-038）最小可验证样品。

内存模型 + 纯函数接口层：5 个接口的业务规则与状态码映射与平台约定一致，
生产时把 src/api.py 的 handle_* 挂到 FastAPI 路由、把内存仓换成 SQLAlchemy 仓即可。
只用虚构测试数据，不含任何真实个人信息、企业信息与客户名称。

接口（前缀 /api/site-admin/visit，均须员工登录并具备 site_admin 权限）：
  POST /slots/batch            批量生成时段，同日同时段已存在则跳过
  POST /slots/{id}/close       关闭时段，必填 reason；已确认预约逐个取消并发出事件
  GET  /bookings               按日期范围、状态、来源筛选并分页；姓名与手机号打码
  POST /bookings/export        导出指定日期到访名单 CSV（不含完整手机号），每次写审计日志
  POST /bookings/{no}/mark     confirmed 改为 checked_in 或 no_show（人工补录）
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, timedelta

CANCEL_REASON_SLOT_CLOSED = "时段关闭"
MAX_BATCH_SPAN_DAYS = 60


class ApiError(Exception):
    """带 HTTP 状态码与业务错误码的接口错误。"""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass
class Actor:
    user_id: str
    roles: tuple[str, ...] = ()

    @property
    def is_site_admin(self) -> bool:
        return "site_admin" in self.roles


@dataclass
class Slot:
    id: str
    slot_date: date
    start_time: str
    end_time: str
    capacity: int
    status: str = "open"  # open / closed


@dataclass
class Booking:
    booking_no: str
    slot_id: str
    visit_date: date
    visitor_name: str
    phone: str
    company: str
    headcount: int
    verify_code: str
    status: str = "confirmed"  # confirmed / cancelled / checked_in / no_show
    source: str = "miniapp"
    cancelled_reason: str = ""


@dataclass
class Store:
    """内存仓：时段、预约、事件、审计日志。生产时替换为数据库仓。"""

    slots: dict[str, Slot] = field(default_factory=dict)
    bookings: dict[str, Booking] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    audit_log: list[dict] = field(default_factory=list)
    _seq: int = 0

    def next_slot_id(self) -> str:
        self._seq += 1
        return "slot-%04d" % self._seq


def require_site_admin(actor: Actor) -> None:
    if not actor.is_site_admin:
        raise ApiError(403, "VISIT_FORBIDDEN", "无 site_admin 权限")


def mask_name(name: str) -> str:
    """访客姓名只返回首字，其余以星号代替。"""
    if not name:
        return ""
    return name[0] + "*" * (len(name) - 1)


def mask_phone(phone: str) -> str:
    """手机号只返回后 4 位，前段以星号代替，完整号码永不外泄。"""
    if len(phone) <= 4:
        return "****"
    return "****" + phone[-4:]


def _parse_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ApiError(422, "VISIT_INVALID_DATE", "%s 不是合法日期" % field_name)


def _valid_time(value: str) -> bool:
    parts = value.split(":")
    if len(parts) != 2:
        return False
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    return 0 <= hour <= 23 and 0 <= minute <= 59


def batch_create_slots(store: Store, actor: Actor, date_from: str, date_to: str,
                       weekdays: list[int], templates: list[dict],
                       skip_dates: list[str] | None = None) -> dict:
    """POST /slots/batch：批量生成时段。

    同日同时段已存在则跳过，返回 created 与 skipped 数量，不产生重复时段。
    """
    require_site_admin(actor)
    start = _parse_date(date_from, "date_from")
    end = _parse_date(date_to, "date_to")
    span = (end - start).days
    if span < 0:
        raise ApiError(422, "VISIT_INVALID_RANGE", "date_to 早于 date_from")
    if span > MAX_BATCH_SPAN_DAYS:
        raise ApiError(422, "VISIT_BATCH_SPAN_TOO_LONG", "批量跨度不超过 60 天")
    if not weekdays or any(w not in range(7) for w in weekdays):
        raise ApiError(422, "VISIT_INVALID_WEEKDAYS", "weekdays 须为 0-6 的列表")
    if not templates:
        raise ApiError(422, "VISIT_INVALID_TEMPLATE", "时段模板数组不能为空")
    for tpl in templates:
        if not _valid_time(tpl.get("start_time", "")) or not _valid_time(tpl.get("end_time", "")):
            raise ApiError(422, "VISIT_INVALID_TEMPLATE", "时段模板时间格式须为 HH:MM")
        if tpl["start_time"] >= tpl["end_time"]:
            raise ApiError(422, "VISIT_INVALID_TEMPLATE", "start_time 须早于 end_time")
        if not isinstance(tpl.get("capacity"), int) or tpl["capacity"] <= 0:
            raise ApiError(422, "VISIT_INVALID_TEMPLATE", "capacity 须为正整数")

    skip = {_parse_date(d, "skip_dates") for d in (skip_dates or [])}
    existing_keys = {(s.slot_date, s.start_time, s.end_time) for s in store.slots.values()}
    created, skipped = 0, 0
    created_ids: list[str] = []
    day = start
    while day <= end:
        if day.weekday() in weekdays and day not in skip:
            for tpl in templates:
                key = (day, tpl["start_time"], tpl["end_time"])
                if key in existing_keys:
                    skipped += 1
                    continue
                slot = Slot(id=store.next_slot_id(), slot_date=day,
                            start_time=tpl["start_time"], end_time=tpl["end_time"],
                            capacity=tpl["capacity"])
                store.slots[slot.id] = slot
                existing_keys.add(key)
                created += 1
                created_ids.append(slot.id)
        day += timedelta(days=1)
    return {"created": created, "skipped": skipped, "slot_ids": created_ids}


def close_slot(store: Store, actor: Actor, slot_id: str, reason: str) -> dict:
    """POST /slots/{id}/close：关闭时段。

    reason 必填；该时段已有 confirmed 预约时逐个改为 cancelled，
    cancelled_reason 记为时段关闭，并为每个预约发出 1 次取消通知事件。
    """
    require_site_admin(actor)
    if not reason:
        raise ApiError(422, "VISIT_CLOSE_REASON_REQUIRED", "关闭时段须填写 reason")
    slot = store.slots.get(slot_id)
    if slot is None:
        raise ApiError(404, "VISIT_SLOT_NOT_FOUND", "时段不存在")
    if slot.status == "closed":
        raise ApiError(409, "VISIT_SLOT_ALREADY_CLOSED", "时段已关闭")
    cancelled = 0
    for booking in store.bookings.values():
        if booking.slot_id == slot_id and booking.status == "confirmed":
            booking.status = "cancelled"
            booking.cancelled_reason = CANCEL_REASON_SLOT_CLOSED
            store.events.append({
                "type": "booking.cancelled",
                "booking_no": booking.booking_no,
                "slot_id": slot_id,
                "reason": CANCEL_REASON_SLOT_CLOSED,
            })
            cancelled += 1
    slot.status = "closed"
    return {"slot_id": slot_id, "cancelled_count": cancelled, "events_emitted": cancelled}


def _booking_view(store: Store, booking: Booking) -> dict:
    slot = store.slots.get(booking.slot_id)
    slot_label = ""
    if slot is not None:
        slot_label = "%s-%s" % (slot.start_time, slot.end_time)
    return {
        "booking_no": booking.booking_no,
        "visit_date": booking.visit_date.isoformat(),
        "slot": slot_label,
        "visitor_name": mask_name(booking.visitor_name),
        "phone": mask_phone(booking.phone),
        "company": booking.company,
        "headcount": booking.headcount,
        "verify_code": booking.verify_code,
        "status": booking.status,
        "source": booking.source,
    }


def list_bookings(store: Store, actor: Actor, date_from: str | None = None,
                  date_to: str | None = None, status: str | None = None,
                  source: str | None = None, page: int = 1, page_size: int = 20) -> dict:
    """GET /bookings：按日期范围、状态、来源筛选并分页；姓名与手机号打码返回。"""
    require_site_admin(actor)
    start = _parse_date(date_from, "date_from") if date_from else None
    end = _parse_date(date_to, "date_to") if date_to else None
    if page < 1 or page_size < 1 or page_size > 100:
        raise ApiError(422, "VISIT_INVALID_PAGE", "page 与 page_size 须为正整数，page_size 不超过 100")
    items = [b for b in store.bookings.values()
             if (start is None or b.visit_date >= start)
             and (end is None or b.visit_date <= end)
             and (status is None or b.status == status)
             and (source is None or b.source == source)]
    items.sort(key=lambda b: (b.visit_date, b.booking_no))
    total = len(items)
    window = items[(page - 1) * page_size: page * page_size]
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_booking_view(store, b) for b in window],
    }


def export_bookings(store: Store, actor: Actor, visit_date: str) -> dict:
    """POST /bookings/export：导出指定日期的到访名单 CSV。

    列为时段、打码姓名、公司、人数、核验码，不含完整手机号；每次导出写审计日志。
    """
    require_site_admin(actor)
    day = _parse_date(visit_date, "date")
    rows = [b for b in store.bookings.values() if b.visit_date == day]
    rows.sort(key=lambda b: b.booking_no)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["时段", "打码姓名", "公司", "人数", "核验码"])
    for booking in rows:
        view = _booking_view(store, booking)
        writer.writerow([view["slot"], view["visitor_name"], booking.company,
                         booking.headcount, booking.verify_code])
    store.audit_log.append({
        "action": "bookings.export",
        "date": visit_date,
        "rows": len(rows),
        "actor": actor.user_id,
    })
    return {"date": visit_date, "rows": len(rows), "csv": buf.getvalue()}


def mark_booking(store: Store, actor: Actor, booking_no: str, target: str) -> dict:
    """POST /bookings/{booking_no}/mark：confirmed 改为 checked_in 或 no_show。

    供前台未使用接待端设备时人工补录；仅 confirmed 可改。
    """
    require_site_admin(actor)
    if target not in ("checked_in", "no_show"):
        raise ApiError(422, "VISIT_INVALID_MARK_TARGET", "mark 目标只能是 checked_in 或 no_show")
    booking = store.bookings.get(booking_no)
    if booking is None:
        raise ApiError(404, "VISIT_BOOKING_NOT_FOUND", "预约不存在")
    if booking.status != "confirmed":
        raise ApiError(409, "VISIT_BOOKING_NOT_CONFIRMED", "只有 confirmed 预约可以补录")
    booking.status = target
    return {"booking_no": booking_no, "status": target}

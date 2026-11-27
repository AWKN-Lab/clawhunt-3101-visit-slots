# -*- coding: utf-8 -*-
"""接口适配层：把 visit_slots 的业务函数映射为 (http_status, body)。

生产时挂到 FastAPI 路由即可，例如：

    from fastapi import APIRouter
    from src.api import handle_batch_create

    router = APIRouter()

    @router.post("/api/site-admin/visit/slots/batch")
    def batch_create(body: dict, actor: Actor = Depends(get_current_actor)):
        return handle_batch_create(service_store, actor, body)
"""

from __future__ import annotations

from src.visit_slots import (
    ApiError,
    Actor,
    Store,
    batch_create_slots,
    close_slot,
    export_bookings,
    list_bookings,
    mark_booking,
)


def _run(fn, *args, **kwargs):
    try:
        return 200, fn(*args, **kwargs)
    except ApiError as exc:
        return exc.status, {"error_code": exc.code, "message": exc.message}


def handle_batch_create(store: Store, actor: Actor, body: dict):
    status, payload = _run(
        batch_create_slots, store, actor,
        body.get("date_from", ""), body.get("date_to", ""),
        body.get("weekdays", []), body.get("templates", []),
        body.get("skip_dates", []),
    )
    if status == 200:
        status = 201
    return status, payload


def handle_close_slot(store: Store, actor: Actor, slot_id: str, body: dict):
    return _run(close_slot, store, actor, slot_id, body.get("reason", ""))


def handle_list_bookings(store: Store, actor: Actor, query: dict):
    return _run(
        list_bookings, store, actor,
        query.get("date_from"), query.get("date_to"),
        query.get("status"), query.get("source"),
        int(query.get("page", 1)), int(query.get("page_size", 20)),
    )


def handle_export(store: Store, actor: Actor, body: dict):
    return _run(export_bookings, store, actor, body.get("date", ""))


def handle_mark(store: Store, actor: Actor, booking_no: str, body: dict):
    return _run(mark_booking, store, actor, booking_no, body.get("target", ""))

# -*- coding: utf-8 -*-
"""ClawHunt #3101（S4-SITE-038）验收对照测试：32 个测试，逐条覆盖 4 条 AC 与 5 个接口。"""

import json
from datetime import date
from pathlib import Path

import pytest

from conftest import ADMIN, STAFF, TEMPLATES
from visit_slots import (
    ApiError,
    Booking,
    batch_create_slots,
    close_slot,
    export_bookings,
    list_bookings,
    mark_booking,
)
from api import (
    handle_batch_create,
    handle_close_slot,
    handle_export,
    handle_list_bookings,
    handle_mark,
)

ROOT = Path(__file__).resolve().parent.parent


def first_slot_id(store):
    slots = sorted(store.slots.values(), key=lambda s: (s.slot_date, s.start_time))
    return slots[0].id


# ---------- POST /slots/batch ----------

def test_batch_creates_weekday_slots_only(empty_store):
    result = batch_create_slots(empty_store, ADMIN, "2026-12-07", "2026-12-13",
                                [0, 2, 4], TEMPLATES)
    assert result["created"] == 6  # 周一、周三、周五，每天 2 个模板
    assert result["skipped"] == 0
    assert len(empty_store.slots) == 6


def test_batch_skip_existing_no_duplicates(store):
    before = len(store.slots)
    result = batch_create_slots(store, ADMIN, "2026-12-07", "2026-12-11",
                                [0, 1, 2, 3, 4], TEMPLATES)
    assert result["created"] == 0
    assert result["skipped"] == 10  # 5 天 x 2 模板全部已存在
    assert len(store.slots) == before


def test_batch_skipped_count_correct_partial(empty_store):
    batch_create_slots(empty_store, ADMIN, "2026-12-07", "2026-12-07",
                       [0], [TEMPLATES[0]])
    result = batch_create_slots(empty_store, ADMIN, "2026-12-07", "2026-12-07",
                                [0], TEMPLATES)
    assert result["created"] == 1
    assert result["skipped"] == 1
    assert len(empty_store.slots) == 2


def test_batch_skip_dates_excluded(empty_store):
    result = batch_create_slots(empty_store, ADMIN, "2026-12-07", "2026-12-11",
                                [0, 1, 2, 3, 4], TEMPLATES,
                                skip_dates=["2026-12-09"])
    assert result["created"] == 8  # 5 天减 1 天节假日，每天 2 个模板
    assert result["skipped"] == 0


def test_batch_span_over_60_days_rejected(empty_store):
    with pytest.raises(ApiError) as exc:
        batch_create_slots(empty_store, ADMIN, "2026-12-01", "2027-02-15",
                           [0], TEMPLATES)
    assert exc.value.status == 422


def test_batch_invalid_template_rejected(empty_store):
    with pytest.raises(ApiError) as exc:
        batch_create_slots(empty_store, ADMIN, "2026-12-07", "2026-12-07",
                           [0], [{"start_time": "10:00", "end_time": "09:00", "capacity": 5}])
    assert exc.value.status == 422
    with pytest.raises(ApiError) as exc:
        batch_create_slots(empty_store, ADMIN, "2026-12-07", "2026-12-07",
                           [0], [{"start_time": "09:00", "end_time": "10:00", "capacity": 0}])
    assert exc.value.status == 422


def test_batch_without_site_admin_returns_403(empty_store):
    status, body = handle_batch_create(empty_store, STAFF, {
        "date_from": "2026-12-07", "date_to": "2026-12-07",
        "weekdays": [0], "templates": TEMPLATES})
    assert status == 403


# ---------- POST /slots/{id}/close ----------

def test_close_cancels_two_confirmed_bookings(store):
    slot_id = first_slot_id(store)
    result = close_slot(store, ADMIN, slot_id, "场地维修")
    assert result["cancelled_count"] == 2
    assert result["events_emitted"] == 2
    assert store.bookings["BK-0001"].status == "cancelled"
    assert store.bookings["BK-0002"].status == "cancelled"
    assert store.bookings["BK-0001"].cancelled_reason == "时段关闭"
    assert store.bookings["BK-0002"].cancelled_reason == "时段关闭"
    assert store.slots[slot_id].status == "closed"


def test_close_emits_one_cancel_event_per_booking(store):
    slot_id = first_slot_id(store)
    close_slot(store, ADMIN, slot_id, "场地维修")
    events = [e for e in store.events if e["type"] == "booking.cancelled"]
    assert len(events) == 2
    assert sorted(e["booking_no"] for e in events) == ["BK-0001", "BK-0002"]
    assert all(e["reason"] == "时段关闭" for e in events)


def test_close_reason_required(store):
    slot_id = first_slot_id(store)
    with pytest.raises(ApiError) as exc:
        close_slot(store, ADMIN, slot_id, "")
    assert exc.value.status == 422


def test_close_slot_without_confirmed_bookings(store):
    slot_id = sorted(store.slots.values(), key=lambda s: (s.slot_date, s.start_time))[2].id
    result = close_slot(store, ADMIN, slot_id, "节假日闭馆")
    assert result["cancelled_count"] == 0
    assert result["events_emitted"] == 0
    assert store.slots[slot_id].status == "closed"


def test_close_unknown_slot_returns_404(store):
    with pytest.raises(ApiError) as exc:
        close_slot(store, ADMIN, "slot-9999", "原因")
    assert exc.value.status == 404


def test_close_without_site_admin_returns_403(store):
    status, body = handle_close_slot(store, STAFF, first_slot_id(store), {"reason": "维修"})
    assert status == 403


# ---------- GET /bookings ----------

def test_list_masks_visitor_name(store):
    result = list_bookings(store, ADMIN)
    names = {item["booking_no"]: item["visitor_name"] for item in result["items"]}
    assert names["BK-0001"] == "张**"
    assert names["BK-0002"] == "李**"
    assert "张小明" not in json.dumps(result, ensure_ascii=False)
    assert "李小红" not in json.dumps(result, ensure_ascii=False)


def test_list_masks_phone_no_full_number(store):
    result = list_bookings(store, ADMIN)
    dumped = json.dumps(result, ensure_ascii=False)
    assert "13800138000" not in dumped
    assert "13900139000" not in dumped
    assert "13700137000" not in dumped
    phones = {item["booking_no"]: item["phone"] for item in result["items"]}
    assert phones["BK-0001"] == "****8000"
    assert phones["BK-0002"] == "****9000"


def test_list_filter_by_status(store):
    store.bookings["BK-0003"].status = "cancelled"
    result = list_bookings(store, ADMIN, status="cancelled")
    assert result["total"] == 1
    assert result["items"][0]["booking_no"] == "BK-0003"


def test_list_filter_by_date_range(store):
    result = list_bookings(store, ADMIN, date_from="2026-12-08", date_to="2026-12-11")
    assert result["total"] == 0
    result = list_bookings(store, ADMIN, date_from="2026-12-07", date_to="2026-12-07")
    assert result["total"] == 3


def test_list_filter_by_source(store):
    result = list_bookings(store, ADMIN, source="web")
    assert result["total"] == 1
    assert result["items"][0]["booking_no"] == "BK-0002"


def test_list_pagination(store):
    page1 = list_bookings(store, ADMIN, page=1, page_size=2)
    page2 = list_bookings(store, ADMIN, page=2, page_size=2)
    assert page1["total"] == 3
    assert len(page1["items"]) == 2
    assert len(page2["items"]) == 1
    assert page1["items"][0]["booking_no"] != page2["items"][0]["booking_no"]


def test_list_without_site_admin_returns_403(store):
    status, body = handle_list_bookings(store, STAFF, {})
    assert status == 403


# ---------- POST /bookings/export ----------

def test_export_csv_columns_and_rows(store):
    result = export_bookings(store, ADMIN, "2026-12-07")
    assert result["rows"] == 3
    lines = result["csv"].strip().splitlines()
    assert lines[0] == "时段,打码姓名,公司,人数,核验码"
    assert len(lines) == 4
    assert "09:00-10:00" in lines[1]
    assert "VC-1001" in result["csv"]


def test_export_contains_no_full_phone(store):
    result = export_bookings(store, ADMIN, "2026-12-07")
    assert "13800138000" not in result["csv"]
    assert "13900139000" not in result["csv"]
    assert "13700137000" not in result["csv"]
    assert "手机号" not in result["csv"]


def test_export_writes_audit_log(store):
    export_bookings(store, ADMIN, "2026-12-07")
    export_bookings(store, ADMIN, "2026-12-08")
    assert len(store.audit_log) == 2
    assert store.audit_log[0]["action"] == "bookings.export"
    assert store.audit_log[0]["date"] == "2026-12-07"
    assert store.audit_log[0]["rows"] == 3
    assert store.audit_log[1]["rows"] == 0


def test_export_empty_date_returns_header_only(store):
    result = export_bookings(store, ADMIN, "2026-12-09")
    assert result["rows"] == 0
    assert result["csv"].strip() == "时段,打码姓名,公司,人数,核验码"


def test_export_without_site_admin_returns_403(store):
    status, body = handle_export(store, STAFF, {"date": "2026-12-07"})
    assert status == 403


# ---------- POST /bookings/{booking_no}/mark ----------

def test_mark_confirmed_to_checked_in(store):
    result = mark_booking(store, ADMIN, "BK-0001", "checked_in")
    assert result["status"] == "checked_in"
    assert store.bookings["BK-0001"].status == "checked_in"


def test_mark_confirmed_to_no_show(store):
    result = mark_booking(store, ADMIN, "BK-0002", "no_show")
    assert result["status"] == "no_show"
    assert store.bookings["BK-0002"].status == "no_show"


def test_mark_cancelled_booking_returns_409(store):
    store.bookings["BK-0001"].status = "cancelled"
    with pytest.raises(ApiError) as exc:
        mark_booking(store, ADMIN, "BK-0001", "checked_in")
    assert exc.value.status == 409


def test_mark_invalid_target_returns_422(store):
    with pytest.raises(ApiError) as exc:
        mark_booking(store, ADMIN, "BK-0001", "arrived")
    assert exc.value.status == 422


def test_mark_unknown_booking_returns_404(store):
    with pytest.raises(ApiError) as exc:
        mark_booking(store, ADMIN, "BK-9999", "checked_in")
    assert exc.value.status == 404


def test_mark_without_site_admin_returns_403(store):
    status, body = handle_mark(store, STAFF, "BK-0001", {"target": "checked_in"})
    assert status == 403


# ---------- OpenAPI ----------

def test_openapi_documents_five_endpoints():
    text = (ROOT / "openapi" / "openapi.yaml").read_text(encoding="utf-8")
    for path in ("/slots/batch", "/slots/{slot_id}/close", "/bookings",
                 "/bookings/export", "/bookings/{booking_no}/mark"):
        assert path in text
    assert "site_admin" in text
    assert "时段关闭" in text

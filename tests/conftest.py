# -*- coding: utf-8 -*-
"""pytest 夹具：把 src 加入路径，提供带虚构数据的内存仓。"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pytest

from visit_slots import Actor, Booking, Store, batch_create_slots

ADMIN = Actor(user_id="admin-001", roles=("site_admin",))
STAFF = Actor(user_id="staff-001", roles=("site_staff",))

TEMPLATES = [
    {"start_time": "09:00", "end_time": "10:00", "capacity": 10},
    {"start_time": "14:00", "end_time": "15:00", "capacity": 8},
]


def seed_store() -> Store:
    """一周时段（2026-12-07 周一至 2026-12-11 周五，每天 2 个时段）+ 3 个预约。"""
    store = Store()
    batch_create_slots(store, ADMIN, "2026-12-07", "2026-12-11",
                       [0, 1, 2, 3, 4], TEMPLATES)
    slot_ids = sorted(store.slots.values(), key=lambda s: (s.slot_date, s.start_time))
    first = slot_ids[0]
    store.bookings["BK-0001"] = Booking(
        booking_no="BK-0001", slot_id=first.id, visit_date=date(2026, 12, 7),
        visitor_name="张小明", phone="13800138000", company="虚构科技有限公司",
        headcount=3, verify_code="VC-1001", status="confirmed", source="miniapp")
    store.bookings["BK-0002"] = Booking(
        booking_no="BK-0002", slot_id=first.id, visit_date=date(2026, 12, 7),
        visitor_name="李小红", phone="13900139000", company="虚构贸易有限公司",
        headcount=2, verify_code="VC-1002", status="confirmed", source="web")
    store.bookings["BK-0003"] = Booking(
        booking_no="BK-0003", slot_id=slot_ids[1].id, visit_date=date(2026, 12, 7),
        visitor_name="王大力", phone="13700137000", company="虚构咨询有限公司",
        headcount=1, verify_code="VC-1003", status="confirmed", source="miniapp")
    return store


@pytest.fixture
def store() -> Store:
    return seed_store()


@pytest.fixture
def empty_store() -> Store:
    return Store()

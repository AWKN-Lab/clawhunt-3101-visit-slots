# -*- coding: utf-8 -*-
"""S2-IAM 接口桩与真实对接点说明（ClawHunt #3101，S4-SITE-038）。

本单依赖 S2-IAM（身份、角色与数据范围），可先用接口桩或 mock 先行。
样品用内存桩代替真实 S2-IAM；生产接线时把 get_actor 换成真实调用，
其余业务代码（src/visit_slots.py）不用改。
"""

from __future__ import annotations

from src.visit_slots import Actor

# 内存桩：user_id -> 角色列表。生产时删除本表，改为调 S2-IAM 查询角色。
_FAKE_ROLES = {
    "admin-001": ("site_admin",),
    "staff-001": ("site_staff",),
    "guest-001": (),
}


def get_actor(user_id: str) -> Actor:
    """桩：按 user_id 返回带角色的 Actor。真实接线：调 S2-IAM 查身份与角色。"""
    return Actor(user_id=user_id, roles=_FAKE_ROLES.get(user_id, ()))


def has_site_scope(actor: Actor, site_id: str) -> bool:
    """桩：数据范围校验。真实接线：S2-IAM 的站点数据范围接口；无权返回 False。"""
    return actor.is_site_admin

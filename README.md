# clawhunt-3101-visit-slots

ClawHunt #3101 样品仓（任务编码 S4-SITE-038）：会员空间平台 · 参观时段排班与预约查询后台接口：批量生成、关闭与导出。

实现后台接口（前缀 `/api/site-admin/visit`，均须员工登录并具备 `site_admin` 权限，无权限返回 403）：

| 接口 | 规则 |
|---|---|
| POST `/slots/batch` | 参数 `date_from`、`date_to`（跨度不超过 60 天）、`weekdays`、时段模板数组 `[{start_time, end_time, capacity}]`、`skip_dates` 节假日列表；同日同时段已存在则跳过，返回 `created` 与 `skipped` 数量 |
| POST `/slots/{id}/close` | 必填 `reason`；该时段已有 confirmed 预约时逐个改为 cancelled，`cancelled_reason` 记为时段关闭，并为每个预约发出 1 次取消通知事件 |
| GET `/bookings` | 按日期范围、状态、来源筛选并分页；访客姓名只返回首字，其余以星号代替，手机号只返回后 4 位 |
| POST `/bookings/export` | 导出指定日期的到访名单 CSV（时段、打码姓名、公司、人数、核验码，不含完整手机号），每次导出写审计日志 |
| POST `/bookings/{booking_no}/mark` | 把 confirmed 改为 checked_in 或 no_show，供前台未使用接待端设备时人工补录 |

只用虚构测试数据，不含任何真实个人信息、企业信息与客户名称。

## 运行与测试

```bash
bash setup.sh
```

一键自测分三步：1/3 pytest；2/3 变异自证；3/3 MANIFEST 核验。
全部通过打印 `SELFTEST: PASS`。首次运行会自动建仓内 `.venv` 并安装 pytest。

也可直接跑：

```bash
python3 -m pytest -q tests/                 # 32 个测试
python3 scripts/mutation_check.py           # 变异自证（3 个变异均须被测试抓住）
```

## 验收结果（本机实测，见 evidence/ 原始日志）

- pytest：32 passed（见 `evidence/pytest-20261127.log`）。
- 变异自证：MUTATION CHECK: PASS，3/3 变异均被对应测试抓住（见 `evidence/mutation-check-20261127.log`）。
- 一键复跑：SELFTEST: PASS（见 `evidence/selftest-setup-sh-20261127.log`）。

验收标准对照：

1. 批量生成遇到已存在时段时跳过且不重复，返回的 skipped 数量正确（测试通过）——`test_batch_skip_existing_no_duplicates`（全量重复：created 0、skipped 10）与 `test_batch_skipped_count_correct_partial`（部分重复：created 1、skipped 1）通过。
2. 关闭含 2 个已确认预约的时段后，2 个预约均为 cancelled 且各发出 1 次取消事件（测试通过）——`test_close_cancels_two_confirmed_bookings` 与 `test_close_emits_one_cancel_event_per_booking` 通过。
3. 列表与导出结果中不出现完整手机号（测试断言）——`test_list_masks_phone_no_full_number` 与 `test_export_contains_no_full_phone` 断言完整号码不在序列化结果与 CSV 文本中；手机号只返回后 4 位（形如 `****8000`）。
4. 无 site_admin 权限调用任一接口返回 403（测试通过）——5 个接口各有 1 个无权限测试，全部返回 403。

## 文件说明

- `src/visit_slots.py`：业务本体（批量生成、关闭、查询打码、导出、补录、权限校验、审计日志、取消事件）。
- `src/api.py`：接口适配层，`handle_*` 返回 `(http_status, body)`，与约定接口的映射一致。
- `src/stubs.py`：S2-IAM 内存桩与真实对接点说明。
- `tests/test_visit_slots.py`：32 个 pytest 测试；`tests/conftest.py`：虚构数据夹具。
- `scripts/mutation_check.py`：变异自证脚本。
- `openapi/openapi.yaml`：5 个接口的 OpenAPI 文档。
- `MANIFEST`：交付文件 SHA256 清单（不含 MANIFEST 自身与自测输出日志 `evidence/selftest-setup-sh-20261127.log`——后者是自测的输出文件，写入即改变自身哈希，无法列入清单自证）。

## 生产接线（FastAPI）

`handle_*` 是约定接口的纯函数等价实现，生产时挂到 FastAPI 路由即可：

```python
from fastapi import APIRouter, Depends
from src.api import handle_batch_create
from src.stubs import get_actor

router = APIRouter()

@router.post("/api/site-admin/visit/slots/batch")
def batch_create(body: dict, actor=Depends(get_actor)):
    status, payload = handle_batch_create(store, actor, body)
    return payload
```

生产替换点：内存仓 `Store` 换成 SQLAlchemy 仓（时段表、预约表、审计日志表，含统一公共字段与软删除）；`src/stubs.py` 的 `get_actor` 换成真实 S2-IAM 调用；取消通知事件接入真实事件总线；CSV 导出按客户要求改为文件下载响应。

"""换班可接泊位检索/预约/延长冲突/靠泊核验测试。

覆盖需求：
- 候选泊位须同时符合 港口、船长限制、到港时间；
- 同港 110 米和 80 米两个泊位，给 95 米船查 15:00，只应返回 110 米泊位；
- 把 110 米泊位预计释放从 15:00 延到 15:40 后，重新查询与已提交预约分别怎样；
- 相交的实际占用窗口不能确认给两艘船；
- 已提交预约可回查当时看到的释放时刻和请求时段（快照不被后续延长改写）；
- 航次计划凭预约号校验港口和实际靠泊窗口，窗口待核时给出需港方复核的空闲段。

种子数据固定：江阴港 JYB-110（berth_id=4，110 米，15:00 释放）、
JYB-080（berth_id=5，80 米，当日空闲）。
"""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.seed import SEED_ROWS
from app.store import store

client = TestClient(app)

PORT = "江阴港"
BERTH_110 = 4
BERTH_080 = 5

# 换班测试会改写泊位释放时刻、占用/延长/预约表；每个用例前恢复到种子快照，
# 既保证用例相互独立，又不触碰其他测试文件依赖的其余模块数据。
_BERTH_TABLES = ["port_berth", "berth_occupancy", "berth_extension", "berth_reservation"]
_SEED_SNAPSHOT = {name: copy.deepcopy(SEED_ROWS[name]) for name in _BERTH_TABLES}


@pytest.fixture(autouse=True)
def _reset_berth_tables():
    for name in _BERTH_TABLES:
        store.rows(name)[:] = copy.deepcopy(_SEED_SNAPSHOT[name])
    yield


def _search(vessel_length, arrival="15:00", port=PORT):
    resp = client.post(
        "/api/port-berth/available-search",
        json={"port": port, "vessel_length": vessel_length, "arrival_time": arrival},
    )
    assert resp.status_code == 200
    return resp.json()


def _reserve(berth_id, *, window_start, window_end, arrival="15:00", length="95米",
             vessel_name="换班测试船", port=PORT):
    resp = client.post(
        "/api/port-berth/reservations",
        json={
            "berth_id": berth_id, "port": port, "vessel_length": length,
            "arrival_time": arrival, "window_start": window_start, "window_end": window_end,
            "vessel_name": vessel_name,
        },
    )
    data = resp.json()
    assert data["ok"], data.get("message")
    return data["entry"]


def _extend_and_approve(berth_id, start="15:00", end="15:40"):
    created = client.post(
        "/api/port-berth/extensions",
        json={"berth_id": berth_id, "vessel_name": "皖江货206轮",
              "window_start": start, "window_end": end, "reason": "卸货未完成"},
    ).json()
    app_no = created["entry"]["申请号"]
    assert created["entry"]["状态"] == "待复核"
    reviewed = client.post(
        "/api/port-berth/extensions/review",
        json={"application_no": app_no, "approve": True},
    ).json()
    assert reviewed["ok"]
    return app_no


# ── 1. 候选泊位同时满足港口、船长、到港时间 ──────────────────────────

def test_search_filters_by_port_length_and_arrival():
    data = _search("95米", arrival="15:00")
    assert data["ok"]
    assert data["候选数量"] == 1
    only = data["候选泊位"][0]
    assert only["泊位编号"] == "JYB-110"          # 80 米泊位因船长限制被排除
    assert only["到港是否空闲"] is True
    assert only["预计释放时刻"] == "2026-11-28 15:00"

    # 70 米船两个泊位都能接
    data70 = _search("70米", arrival="15:00")
    numbers = {item["泊位编号"] for item in data70["候选泊位"]}
    assert numbers == {"JYB-110", "JYB-080"}

    # 到港早于释放时刻：110 米泊位不应出现（只剩当日空闲的 80 米，且需满足长度）
    early = _search("70米", arrival="10:00")
    assert all(item["泊位编号"] != "JYB-110" for item in early["候选泊位"])

    # 港口不一致：没有候选
    other_port = _search("95米", arrival="15:00", port="不存在的港口")
    assert other_port["候选数量"] == 0


# ── 2. 提交预约取得预约号，并保存释放时刻/请求时段快照 ───────────────

def test_reservation_returns_no_and_keeps_snapshot():
    entry = _reserve(BERTH_110, window_start="15:00", window_end="17:00")
    assert entry["预约号"].startswith("BR-")
    assert entry["状态"] == "待复核"
    assert entry["释放时刻快照"] == "2026-11-28 15:00"
    assert entry["请求开始"] == "2026-11-28 15:00"
    assert entry["请求结束"] == "2026-11-28 17:00"

    # 回查当时看到的释放时刻与请求时段
    looked = client.get(f"/api/port-berth/reservations/{entry['预约号']}").json()
    assert looked["ok"]
    assert looked["entry"]["释放时刻快照"] == "2026-11-28 15:00"
    assert looked["entry"]["请求开始"] == "2026-11-28 15:00"
    assert looked["entry"]["请求结束"] == "2026-11-28 17:00"


# ── 3. 主场景：15:00→15:40 延长后，重新查询与已提交预约的处理 ────────

def test_extension_to_1540_changes_research_but_keeps_reservation_snapshot():
    # 晚班先查到 110 米泊位并提交 15:00-17:00 预约
    entry = _reserve(BERTH_110, window_start="15:00", window_end="17:00")
    reservation_no = entry["预约号"]

    # 后船申请延长 15:00-15:40，复核前重新查询：泊位仍在候选，但带待复核标记
    pending = client.post(
        "/api/port-berth/extensions",
        json={"berth_id": BERTH_110, "vessel_name": "皖江货206轮",
              "window_start": "15:00", "window_end": "15:40"},
    ).json()["entry"]
    before_review = _search("95米", arrival="15:00")
    candidate = next(c for c in before_review["候选泊位"] if c["berth_id"] == BERTH_110)
    assert candidate["需港方复核"] is True
    assert candidate["待复核延长申请"][0]["申请号"] == pending["申请号"]

    # 港方复核通过，预计释放从 15:00 推进到 15:40
    _extend_and_approve(BERTH_110)

    # 重新查询：15:00 到港时 110 米泊位尚未释放，候选为空
    after = _search("95米", arrival="15:00")
    assert after["候选数量"] == 0
    # 改到 15:40 之后到港，又能查到
    later = _search("95米", arrival="16:00")
    only = next(c for c in later["候选泊位"] if c["berth_id"] == BERTH_110)
    assert only["预计释放时刻"] == "2026-11-28 15:40"

    # 已提交预约：历史快照仍是 15:00，当前释放时刻更新为 15:40，状态转冲突待处理
    record = client.get(f"/api/port-berth/reservations/{reservation_no}").json()["entry"]
    assert record["释放时刻快照"] == "2026-11-28 15:00"
    assert record["当前释放时刻"] == "2026-11-28 15:40"
    assert record["状态"] == "冲突待处理"


# ── 4. 相交的实际占用窗口不能确认给两艘船 ────────────────────────────

def test_overlapping_window_cannot_be_confirmed():
    entry = _reserve(BERTH_110, window_start="15:00", window_end="17:00")
    _extend_and_approve(BERTH_110)  # 占用变为 08:00-15:40，与 15:00-17:00 相交

    result = client.post(
        "/api/port-berth/reservations/confirm",
        json={"reservation_no": entry["预约号"]},
    ).json()
    assert result["ok"] is False
    assert "相交" in result["message"]

    # 首尾相接（15:40 开始）不算冲突，可正常确认
    follow = _reserve(BERTH_110, window_start="15:40", window_end="17:00", arrival="15:40")
    ok = client.post(
        "/api/port-berth/reservations/confirm",
        json={"reservation_no": follow["预约号"]},
    ).json()
    assert ok["ok"]
    assert ok["entry"]["状态"] == "已确认"


# ── 5. 航次计划凭预约号校验港口和实际靠泊窗口 ────────────────────────

def test_voyage_berthing_check_port_and_window():
    _extend_and_approve(BERTH_110)  # 占用到 15:40
    entry = _reserve(BERTH_110, window_start="16:00", window_end="18:00", arrival="16:00")
    no = entry["预约号"]

    # 港口不一致
    wrong_port = client.post(
        "/api/port-berth/voyage-berthing-check",
        json={"reservation_no": no, "port": "错误港",
              "actual_start": "16:00", "actual_end": "18:00"},
    ).json()
    assert wrong_port["核验通过"] is False
    assert "港口" in wrong_port["原因"]

    # 实际窗口与占用相交 → 窗口待核，定位仍空闲、需港方复核的时段
    pending = client.post(
        "/api/port-berth/voyage-berthing-check",
        json={"reservation_no": no, "port": PORT,
              "actual_start": "15:30", "actual_end": "18:00"},
    ).json()
    assert pending["核验通过"] is False
    assert pending["需港方复核"] is True
    assert pending["待复核空闲段"] == [
        {"开始": "2026-11-28 15:40", "结束": "2026-11-28 18:00"}
    ]

    # 合法实际窗口 → 核验通过并登记实际占用
    passed = client.post(
        "/api/port-berth/voyage-berthing-check",
        json={"reservation_no": no, "port": PORT,
              "actual_start": "16:00", "actual_end": "18:00"},
    ).json()
    assert passed["核验通过"] is True

    # 同一窗口再给另一艘船 → 与刚登记的实际占用相交，拒绝
    second = _reserve(BERTH_110, window_start="16:30", window_end="17:00", arrival="16:30")
    blocked = client.post(
        "/api/port-berth/voyage-berthing-check",
        json={"reservation_no": second["预约号"], "port": PORT,
              "actual_start": "16:30", "actual_end": "17:00"},
    ).json()
    assert blocked["核验通过"] is False
    assert blocked["需港方复核"] is True

    # 不存在的预约号
    missing = client.post(
        "/api/port-berth/voyage-berthing-check",
        json={"reservation_no": "BR-999-9999", "port": PORT,
              "actual_start": "16:00", "actual_end": "18:00"},
    ).json()
    assert missing["核验通过"] is False


# ── 6. 预约基础校验：港口/船长/释放时刻不符直接拒绝 ──────────────────

def test_reservation_rejects_invalid_constraints():
    # 船长超过泊位长度
    too_long = client.post(
        "/api/port-berth/reservations",
        json={"berth_id": BERTH_080, "port": PORT, "vessel_length": "95米",
              "arrival_time": "15:00", "window_start": "15:00", "window_end": "17:00"},
    ).json()
    assert too_long["ok"] is False
    assert "长度" in too_long["message"]

    # 到港早于预计释放
    early = client.post(
        "/api/port-berth/reservations",
        json={"berth_id": BERTH_110, "port": PORT, "vessel_length": "95米",
              "arrival_time": "10:00", "window_start": "10:00", "window_end": "11:00"},
    ).json()
    assert early["ok"] is False
    assert "释放" in early["message"]

    # 非法窗口（结束早于开始）
    bad_window = client.post(
        "/api/port-berth/reservations",
        json={"berth_id": BERTH_080, "port": PORT, "vessel_length": "70米",
              "arrival_time": "15:00", "window_start": "17:00", "window_end": "15:00"},
    ).json()
    assert bad_window["ok"] is False

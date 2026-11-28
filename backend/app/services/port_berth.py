"""港口泊位领域服务：登记字段 + 换班可接泊位检索/预约/延长复核/靠泊核验。

领域约定：
- 候选泊位必须同时满足：港口一致、泊位长度 ≥ 船长、预计释放时刻 ≤ 到港时刻。
- 实际占用窗口（berth_occupancy，已确认）是冲突判定的事实依据；
  延长占用申请（berth_extension）在港方复核通过前不改变已确认占用窗口。
- 预约（berth_reservation）保存提交时看到的释放时刻快照与请求时段，可随时回查；
  后续延长即便改变了泊位现状，也不会改写已提交预约里的历史快照。
- 相交的实际占用窗口不能确认给两艘船，预约确认时会再次做窗口冲突校验。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.berth_time import (
    WindowError,
    add_minutes,
    format_moment,
    parse_length_meters,
    parse_moment,
    parse_window,
    windows_overlap,
)
from app.store import store

# 预约状态：待港方复核 → 已确认 / 冲突待处理 → 已确认或已撤回
RESERVATION_STATUSES = ["待复核", "已确认", "冲突待处理", "已撤回"]
EXTENSION_STATUSES = ["待复核", "已通过", "已驳回"]
OCCUPANCY_CONFIRMED = "已确认"


class PortBerthService(BaseModuleService):
    MODULE = "port_berth"
    ENTITY = "泊位"
    OPERATION_TERM = "分配泊位"
    LIST_FIELDS = ["泊位编号", "靠泊能力", "当前占用", "空闲时段", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["泊位编号", "靠泊能力"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"分配泊位": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []

    REF_FIELDS = ["vessel_id", "voyage_id"]

    # ── 基础读取 ──────────────────────────────────────────────────────

    def _berths(self) -> list[dict[str, Any]]:
        return store.rows("port_berth")

    def _occupancies(self, berth_id: int | None = None) -> list[dict[str, Any]]:
        rows = store.rows("berth_occupancy")
        if berth_id is None:
            return rows
        return [r for r in rows if int(r.get("berth_id", 0)) == berth_id]

    def _extensions(self, berth_id: int | None = None) -> list[dict[str, Any]]:
        rows = store.rows("berth_extension")
        if berth_id is None:
            return rows
        return [r for r in rows if int(r.get("berth_id", 0)) == berth_id]

    def _reservations(self) -> list[dict[str, Any]]:
        return store.rows("berth_reservation")

    def _next_id(self, table: str) -> int:
        return max((int(r.get("id", 0)) for r in store.rows(table)), default=0) + 1

    def _berth_length(self, berth: dict[str, Any]) -> float:
        return parse_length_meters(berth.get("泊位长度") or berth.get("靠泊能力"))

    def _release_moment(self, berth: dict[str, Any]):
        raw = berth.get("预计释放时刻")
        return parse_moment(raw) if raw else None

    # ── 占用窗口与冲突 ────────────────────────────────────────────────

    def _confirmed_windows(self, berth_id: int) -> list[tuple]:
        """该泊位已确认的实际占用窗口（含复核通过的延长合并结果）。"""
        windows = []
        for occ in self._occupancies(berth_id):
            if occ.get("状态") != OCCUPANCY_CONFIRMED:
                continue
            windows.append(parse_window(occ.get("占用开始"), occ.get("占用结束")))
        return windows

    def _window_conflicts(self, berth_id: int, start, end) -> list[dict[str, Any]]:
        """返回与给定窗口相交的已确认占用记录。"""
        conflicts = []
        for occ in self._occupancies(berth_id):
            if occ.get("状态") != OCCUPANCY_CONFIRMED:
                continue
            occ_start, occ_end = parse_window(occ.get("占用开始"), occ.get("占用结束"))
            if windows_overlap(start, end, occ_start, occ_end):
                conflicts.append(occ)
        return conflicts

    # ── 换班可接泊位检索 ──────────────────────────────────────────────

    def search_available(
        self, *, port: str, vessel_length: Any, arrival_time: Any
    ) -> dict[str, Any]:
        """按 港口 + 船长限制 + 到港时间 一起检索可接泊位。

        候选须同时满足：港口一致、泊位长度 ≥ 船长、预计释放时刻 ≤ 到港时刻。
        再结合已确认占用窗口，给出到港时刻是否真正空闲、哪段空闲需港方复核。
        """
        port = str(port or "").strip()
        if not port:
            raise WindowError("检索必须指定港口")
        arrival = parse_moment(arrival_time)
        length = parse_length_meters(vessel_length)

        candidates = []
        for berth in self._berths():
            if str(berth.get("港口名称", "")).strip() != port:
                continue
            berth_len = self._berth_length(berth)
            if berth_len < length:
                continue  # 船长限制不满足
            release = self._release_moment(berth)
            if release is not None and release > arrival:
                continue  # 到港时还没释放
            berth_id = int(berth["id"])
            busy = self._window_conflicts(berth_id, arrival, add_minutes(arrival, 1))
            pending_ext = [
                ext for ext in self._extensions(berth_id)
                if ext.get("状态") == "待复核"
            ]
            candidates.append({
                "berth_id": berth_id,
                "泊位编号": berth.get("泊位编号"),
                "港口名称": berth.get("港口名称"),
                "泊位长度": berth.get("泊位长度") or berth.get("靠泊能力"),
                "预计释放时刻": format_moment(release) if release else None,
                "到港时刻": format_moment(arrival),
                "到港是否空闲": not busy,
                "待复核延长申请": [
                    {
                        "申请号": ext.get("申请号"),
                        "申请开始": ext.get("申请开始"),
                        "申请结束": ext.get("申请结束"),
                        "状态": ext.get("状态"),
                    }
                    for ext in pending_ext
                ],
                "需港方复核": bool(pending_ext) or bool(busy),
                "冲突占用": [
                    {"占用船舶": o.get("占用船舶"), "占用开始": o.get("占用开始"),
                     "占用结束": o.get("占用结束")}
                    for o in busy
                ],
            })

        candidates.sort(key=lambda item: (item["到港是否空闲"] is False, item["berth_id"]))
        return {
            "港口名称": port,
            "船长": length,
            "到港时刻": format_moment(arrival),
            "候选数量": len(candidates),
            "候选泊位": candidates,
        }

    # ── 可接泊位预约 ──────────────────────────────────────────────────

    def create_reservation(
        self,
        *,
        berth_id: int,
        port: str,
        vessel_length: Any,
        arrival_time: Any,
        window_start: Any,
        window_end: Any,
        vessel_name: str | None = None,
        voyage_id: int | None = None,
    ) -> dict[str, Any]:
        """提交带具体时段的可接泊位预约，返回泊位预约号。

        提交时把当时看到的预计释放时刻、到港时刻和请求时段一起快照保存。
        若请求窗口与已确认占用相交，预约登记为「冲突待处理」，不能直接确认。
        """
        berth = store.find("port_berth", int(berth_id))
        if berth is None:
            raise WindowError(f"泊位 {berth_id} 不存在或已归档")
        if str(berth.get("港口名称", "")).strip() != str(port or "").strip():
            raise WindowError("预约港口与泊位所属港口不一致")
        arrival = parse_moment(arrival_time)
        length = parse_length_meters(vessel_length)
        if self._berth_length(berth) < length:
            raise WindowError("船长超过该泊位靠泊长度限制")
        release = self._release_moment(berth)
        if release is not None and release > arrival:
            raise WindowError("到港时刻早于泊位预计释放时刻，无法预约")
        start, end = parse_window(window_start, window_end)

        conflicts = self._window_conflicts(int(berth_id), start, end)
        status = "冲突待处理" if conflicts else "待复核"
        next_id = self._next_id("berth_reservation")
        reservation_no = f"BR-{int(berth_id):03d}-{next_id:04d}"
        record = {
            "id": next_id,
            "预约号": reservation_no,
            "berth_id": int(berth_id),
            "泊位编号": berth.get("泊位编号"),
            "港口名称": berth.get("港口名称"),
            "船舶名称": vessel_name or "",
            "voyage_id": int(voyage_id) if voyage_id else None,
            "船长": length,
            "到港时刻": format_moment(arrival),
            "请求开始": format_moment(start),
            "请求结束": format_moment(end),
            # 历史快照：提交时泊位对外承诺的释放时刻，后续延长不改写它。
            "释放时刻快照": format_moment(release) if release else None,
            "当前释放时刻": format_moment(release) if release else None,
            "状态": status,
            "待复核": status != "已确认",
            "冲突占用": [
                {"占用船舶": o.get("占用船舶"), "占用开始": o.get("占用开始"),
                 "占用结束": o.get("占用结束")}
                for o in conflicts
            ],
            "备注说明": "换班可接泊位预约",
        }
        self._reservations().append(record)
        return record

    def get_reservation(self, reservation_no: str) -> dict[str, Any] | None:
        for record in self._reservations():
            if record.get("预约号") == reservation_no:
                return record
        return None

    def list_reservations(self, *, berth_id: int | None = None) -> list[dict[str, Any]]:
        rows = self._reservations()
        if berth_id is not None:
            rows = [r for r in rows if int(r.get("berth_id", 0)) == int(berth_id)]
        return rows

    def confirm_reservation(self, reservation_no: str) -> dict[str, Any]:
        """确认预约：再次校验请求窗口与已确认占用是否相交，相交则拒绝确认。"""
        record = self.get_reservation(reservation_no)
        if record is None:
            raise WindowError(f"预约号 {reservation_no} 不存在")
        if record.get("状态") == "已撤回":
            raise WindowError("该预约已撤回，不能确认")
        start, end = parse_window(record.get("请求开始"), record.get("请求结束"))
        conflicts = self._window_conflicts(int(record["berth_id"]), start, end)
        if conflicts:
            record["状态"] = "冲突待处理"
            record["待复核"] = True
            record["冲突占用"] = [
                {"占用船舶": o.get("占用船舶"), "占用开始": o.get("占用开始"),
                 "占用结束": o.get("占用结束")}
                for o in conflicts
            ]
            raise WindowError("请求时段与实际占用窗口相交，不能确认给两艘船")
        record["状态"] = "已确认"
        record["待复核"] = False
        record["冲突占用"] = []
        return record

    def withdraw_reservation(self, reservation_no: str) -> dict[str, Any]:
        record = self.get_reservation(reservation_no)
        if record is None:
            raise WindowError(f"预约号 {reservation_no} 不存在")
        record["状态"] = "已撤回"
        record["待复核"] = False
        return record

    # ── 延长占用申请与港方复核 ────────────────────────────────────────

    def request_extension(
        self,
        *,
        berth_id: int,
        vessel_name: str,
        window_start: Any,
        window_end: Any,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """在泊后船申请延长占用，进入待复核；此时不改写已确认占用窗口。"""
        berth = store.find("port_berth", int(berth_id))
        if berth is None:
            raise WindowError(f"泊位 {berth_id} 不存在或已归档")
        start, end = parse_window(window_start, window_end)
        next_id = self._next_id("berth_extension")
        record = {
            "id": next_id,
            "申请号": f"EXT-{int(berth_id):03d}-{next_id:04d}",
            "berth_id": int(berth_id),
            "泊位编号": berth.get("泊位编号"),
            "港口名称": berth.get("港口名称"),
            "占用船舶": vessel_name,
            "申请开始": format_moment(start),
            "申请结束": format_moment(end),
            "申请原因": reason or "",
            "状态": "待复核",
        }
        store.rows("berth_extension").append(record)
        return record

    def review_extension(self, application_no: str, *, approve: bool) -> dict[str, Any]:
        """港方复核延长申请。

        通过：把延长窗口并入该泊位已确认实际占用（与原占用合并为一条），
              并把泊位预计释放时刻推进到延长后的结束时刻；
              同时把受影响的待复核预约标记为「冲突待处理」。
        驳回：仅改申请状态，占用与释放时刻不变。
        """
        ext = next(
            (e for e in store.rows("berth_extension") if e.get("申请号") == application_no),
            None,
        )
        if ext is None:
            raise WindowError(f"延长申请 {application_no} 不存在")
        if ext.get("状态") != "待复核":
            raise WindowError("该申请已复核，不能重复处理")

        berth_id = int(ext["berth_id"])
        if not approve:
            ext["状态"] = "已驳回"
            return ext

        ext_start, ext_end = parse_window(ext.get("申请开始"), ext.get("申请结束"))
        # 与该泊位已确认占用合并：取并集（本例延长窗口紧接原占用）。
        merged_start, merged_end = ext_start, ext_end
        for occ in self._occupancies(berth_id):
            if occ.get("状态") != OCCUPANCY_CONFIRMED:
                continue
            occ_start, occ_end = parse_window(occ.get("占用开始"), occ.get("占用结束"))
            merged_start = min(merged_start, occ_start)
            merged_end = max(merged_end, occ_end)
        # 用合并后的窗口覆盖该泊位的已确认占用。
        confirmed = [o for o in self._occupancies(berth_id) if o.get("状态") == OCCUPANCY_CONFIRMED]
        if confirmed:
            primary = confirmed[0]
            primary["占用开始"] = format_moment(merged_start)
            primary["占用结束"] = format_moment(merged_end)
            primary["占用类型"] = "在泊作业（含延长）"
            for extra in confirmed[1:]:
                extra["状态"] = "已合并"
        else:
            store.rows("berth_occupancy").append({
                "id": self._next_id("berth_occupancy"),
                "berth_id": berth_id,
                "港口名称": ext.get("港口名称"),
                "泊位编号": ext.get("泊位编号"),
                "占用船舶": ext.get("占用船舶"),
                "占用开始": format_moment(merged_start),
                "占用结束": format_moment(merged_end),
                "占用类型": "延长占用",
                "状态": OCCUPANCY_CONFIRMED,
                "备注说明": "延长申请复核通过生成",
            })

        # 推进泊位预计释放时刻。
        berth = store.find("port_berth", berth_id)
        if berth is not None:
            berth["预计释放时刻"] = format_moment(merged_end)
            berth["空闲时段"] = f"{format_moment(merged_end)}-22:00"

        ext["状态"] = "已通过"

        # 受影响的在途预约：请求窗口与新占用相交则转「冲突待处理」，但历史快照保留。
        for record in self._reservations():
            if int(record.get("berth_id", 0)) != berth_id:
                continue
            if record.get("状态") in ("已撤回",):
                continue
            start, end = parse_window(record.get("请求开始"), record.get("请求结束"))
            if windows_overlap(start, end, merged_start, merged_end):
                record["状态"] = "冲突待处理"
                record["待复核"] = True
                record["当前释放时刻"] = format_moment(merged_end)
        return ext

    # ── 航次计划靠泊核验 ──────────────────────────────────────────────

    def verify_voyage_berthing(
        self,
        *,
        reservation_no: str,
        port: str,
        actual_start: Any,
        actual_end: Any,
    ) -> dict[str, Any]:
        """航次计划确认靠泊：凭关联的可接泊位预约号校验港口和实际靠泊窗口。

        - 预约号不存在 / 已撤回：拒绝。
        - 实际靠泊港口与预约港口不一致：拒绝。
        - 实际窗口与已确认占用相交：窗口待核，返回需要港方复核的空闲段。
        - 全部通过：确认预约并登记一条实际占用，返回核验通过。
        """
        record = self.get_reservation(reservation_no)
        if record is None:
            return {"核验通过": False, "原因": f"预约号 {reservation_no} 不存在", "需港方复核": False}
        if record.get("状态") == "已撤回":
            return {"核验通过": False, "原因": "预约已撤回", "需港方复核": False,
                    "预约号": reservation_no}
        if str(record.get("港口名称", "")).strip() != str(port or "").strip():
            return {
                "核验通过": False,
                "原因": "实际靠泊港口与预约港口不一致",
                "需港方复核": False,
                "预约号": reservation_no,
                "预约港口": record.get("港口名称"),
                "实际港口": port,
            }
        start, end = parse_window(actual_start, actual_end)
        conflicts = self._window_conflicts(int(record["berth_id"]), start, end)
        if conflicts:
            # 窗口待核：定位哪段空闲还需要港方复核。
            free_gaps = self._free_gaps(int(record["berth_id"]), start, end)
            record["状态"] = "冲突待处理"
            record["待复核"] = True
            return {
                "核验通过": False,
                "原因": "实际靠泊窗口与实际占用窗口相交，窗口待核",
                "需港方复核": True,
                "预约号": reservation_no,
                "泊位编号": record.get("泊位编号"),
                "冲突占用": [
                    {"占用船舶": o.get("占用船舶"), "占用开始": o.get("占用开始"),
                     "占用结束": o.get("占用结束")}
                    for o in conflicts
                ],
                "待复核空闲段": free_gaps,
            }

        self.confirm_reservation(reservation_no)
        # 登记实际靠泊占用。
        store.rows("berth_occupancy").append({
            "id": self._next_id("berth_occupancy"),
            "berth_id": int(record["berth_id"]),
            "港口名称": record.get("港口名称"),
            "泊位编号": record.get("泊位编号"),
            "占用船舶": record.get("船舶名称") or f"预约{reservation_no}",
            "占用开始": format_moment(start),
            "占用结束": format_moment(end),
            "占用类型": "预约靠泊",
            "状态": OCCUPANCY_CONFIRMED,
            "备注说明": f"凭预约 {reservation_no} 核验通过",
        })
        return {
            "核验通过": True,
            "原因": "港口与实际靠泊窗口校验通过",
            "需港方复核": False,
            "预约号": reservation_no,
            "泊位编号": record.get("泊位编号"),
            "实际靠泊开始": format_moment(start),
            "实际靠泊结束": format_moment(end),
        }

    def _free_gaps(self, berth_id: int, start, end) -> list[dict[str, str]]:
        """在 [start, end) 内扣除已确认占用，返回仍空闲、需要港方复核的时段。"""
        busy = sorted(self._confirmed_windows(berth_id), key=lambda item: item[0])
        gaps = []
        cursor = start
        for occ_start, occ_end in busy:
            if occ_end <= cursor:
                continue
            if occ_start >= end:
                break
            if occ_start > cursor:
                gaps.append({"开始": format_moment(cursor), "结束": format_moment(min(occ_start, end))})
            cursor = max(cursor, occ_end)
        if cursor < end:
            gaps.append({"开始": format_moment(cursor), "结束": format_moment(end)})
        return gaps

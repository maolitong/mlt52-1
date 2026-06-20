from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict

from app.domain.infrastructure import RailwayNetwork, RailwayLine, Station, SignalSection
from app.domain.train import TrainTimetable, TimetableGraph, TimetableStop
from app.domain.enums import TrainType

from .models import (
    MaintenanceWindow, MaintenanceConflict, MaintenanceStatus,
    MaintenanceType, MaintenanceScope, RerouteOption
)


class MaintenanceScheduler:
    """施工天窗调度管理器"""

    MIN_WINDOW_MINUTES = 60
    IDEAL_WINDOW_MINUTES = 180
    MAX_CONSECUTIVE_WINDOWS = 3

    def __init__(self, network: RailwayNetwork):
        self.network = network
        self._windows: Dict[str, MaintenanceWindow] = {}
        self._resource_windows: Dict[str, List[str]] = defaultdict(list)

    def add_window(self, window: MaintenanceWindow) -> List[MaintenanceConflict]:
        conflicts: List[MaintenanceConflict] = []

        for res_id in window.resource_ids:
            for existing_id in self._resource_windows.get(res_id, []):
                existing = self._windows.get(existing_id)
                if existing and window.overlaps_with(existing):
                    conflicts.append(MaintenanceConflict(
                        conflict_id=f"mw_conflict_{window.window_id}_{existing_id}",
                        window_id=window.window_id,
                        resource_id=res_id,
                        conflict_type="window_overlap",
                        conflicting_object_id=existing_id,
                        conflicting_object_type="maintenance_window",
                        conflict_start=max(window.effective_start, existing.effective_start),
                        conflict_end=min(window.effective_end, existing.effective_end),
                        severity="critical",
                        description=f"施工天窗与{existing.window_name}在资源{res_id}上重叠"
                    ))

        if not conflicts:
            self._windows[window.window_id] = window
            for res_id in window.resource_ids:
                self._resource_windows[res_id].append(window.window_id)

        return conflicts

    def remove_window(self, window_id: str) -> bool:
        window = self._windows.pop(window_id, None)
        if window:
            for res_id in window.resource_ids:
                if res_id in self._resource_windows:
                    self._resource_windows[res_id] = [
                        wid for wid in self._resource_windows[res_id] if wid != window_id
                    ]
            return True
        return False

    def update_window_status(self, window_id: str, status: MaintenanceStatus) -> bool:
        if window_id in self._windows:
            self._windows[window_id].status = status
            return True
        return False

    def get_windows(
        self,
        line_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        status: Optional[MaintenanceStatus] = None,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None
    ) -> List[MaintenanceWindow]:
        result = list(self._windows.values())

        if line_id:
            result = [w for w in result if w.line_id == line_id]
        if resource_id:
            result = [w for w in result if resource_id in w.resource_ids]
        if status:
            result = [w for w in result if w.status == status]
        if start:
            result = [w for w in result if w.effective_end >= start]
        if end:
            result = [w for w in result if w.effective_start <= end]

        return sorted(result, key=lambda w: w.start_time)

    def get_window(self, window_id: str) -> Optional[MaintenanceWindow]:
        return self._windows.get(window_id)

    def get_active_windows(self, at_time: datetime) -> List[MaintenanceWindow]:
        return [
            w for w in self._windows.values()
            if w.is_time_in_window(at_time) and w.status in [
                MaintenanceStatus.APPROVED, MaintenanceStatus.IN_PROGRESS
            ]
        ]

    def check_train_conflicts(
        self, timetable: TrainTimetable
    ) -> List[MaintenanceConflict]:
        conflicts: List[MaintenanceConflict] = []

        for stop in timetable.stops:
            if stop.is_pass:
                continue
            for track_id in [stop.planned_track_id, stop.assigned_track_id]:
                if not track_id:
                    continue
                active_windows = [
                    w for w in self._windows.values()
                    if track_id in w.resource_ids
                    and w.status in [MaintenanceStatus.APPROVED, MaintenanceStatus.IN_PROGRESS, MaintenanceStatus.PLANNED]
                ]
                for w in active_windows:
                    t_start = stop.scheduled_arrival or stop.scheduled_departure
                    t_end = stop.scheduled_departure or stop.scheduled_arrival
                    if not t_start or not t_end:
                        continue
                    if t_start <= w.effective_end and t_end >= w.effective_start:
                        conflicts.append(MaintenanceConflict(
                            conflict_id=f"train_mw_{timetable.timetable_id}_{w.window_id}",
                            window_id=w.window_id,
                            resource_id=track_id,
                            conflict_type="train",
                            conflicting_object_id=timetable.timetable_id,
                            conflicting_object_type="train_timetable",
                            conflict_start=max(t_start, w.effective_start),
                            conflict_end=min(t_end, w.effective_end),
                            severity="critical" if w.is_full_blockade else "medium",
                            description=(
                                f"列车{timetable.train.train_number}在{stop.station_name}"
                                f"与施工天窗{w.window_name}冲突"
                            )
                        ))

        return conflicts

    def find_available_windows(
        self,
        line_id: str,
        resource_id: str,
        graph: TimetableGraph,
        search_start: datetime,
        search_end: datetime,
        min_duration_minutes: int = MIN_WINDOW_MINUTES
    ) -> List[Tuple[datetime, datetime]]:
        occupied: List[Tuple[datetime, datetime]] = []

        for w in self._windows.values():
            if resource_id in w.resource_ids:
                occupied.append((w.effective_start, w.effective_end))

        for tt in graph.timetables.values():
            if tt.is_cancelled or tt.line_id != line_id:
                continue
            for stop in tt.stops:
                if stop.is_pass:
                    continue
                t_start = stop.scheduled_arrival or stop.scheduled_departure
                t_end = stop.scheduled_departure or stop.scheduled_arrival
                if t_start and t_end:
                    occupied.append((
                        t_start - timedelta(minutes=5),
                        t_end + timedelta(minutes=5)
                    ))

        occupied.sort(key=lambda x: x[0])

        available: List[Tuple[datetime, datetime]] = []
        cursor = search_start
        min_dur = timedelta(minutes=min_duration_minutes)

        for start, end in occupied:
            if end < search_start or start > search_end:
                continue
            if start > cursor:
                gap_start = max(cursor, search_start)
                gap_end = min(start, search_end)
                if gap_end - gap_start >= min_dur:
                    available.append((gap_start, gap_end))
            cursor = max(cursor, end)

        if cursor < search_end:
            gap_end = min(search_end, search_end)
            if gap_end - cursor >= min_dur:
                available.append((cursor, gap_end))

        return available

    def suggest_window_schedule(
        self,
        line_id: str,
        resource_id: str,
        graph: TimetableGraph,
        search_start: datetime,
        search_end: datetime,
        preferred_duration_minutes: int = IDEAL_WINDOW_MINUTES
    ) -> List[MaintenanceWindow]:
        suggestions: List[MaintenanceWindow] = []
        available = self.find_available_windows(
            line_id, resource_id, graph, search_start, search_end, preferred_duration_minutes
        )

        for i, (start, end) in enumerate(available):
            actual_end = min(end, start + timedelta(minutes=preferred_duration_minutes))
            suggestions.append(MaintenanceWindow(
                window_id=f"suggested_{resource_id}_{i}",
                window_name=f"建议天窗-{resource_id}-{i+1}",
                maintenance_type=MaintenanceType.TRACK_INSPECTION,
                scope=MaintenanceScope.SINGLE_SECTION,
                line_id=line_id,
                resource_type="section" if resource_id.startswith("sec") else "track",
                resource_ids=[resource_id],
                start_time=start + timedelta(minutes=30),
                end_time=actual_end - timedelta(minutes=30),
                status=MaintenanceStatus.PLANNED,
                description=f"自动推荐天窗时段，时长{int((actual_end - start).total_seconds() / 60)}分钟"
            ))

        return suggestions

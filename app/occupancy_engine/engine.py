from __future__ import annotations
from typing import List, Dict, Tuple, Optional
from datetime import datetime, timedelta
from dataclasses import dataclass
from collections import defaultdict

from app.domain.infrastructure import RailwayNetwork
from app.domain.train import TrainTimetable, TimetableGraph
from app.domain.rules import SectionOccupancy, ScheduleConflict

from .store import OccupancyStore
from .block_checker import BlockChecker, BlockCheckResult
from .route_checker import RouteChecker, RouteCheckResult


@dataclass
class OccupancyCheckResult:
    """综合占线检查结果"""
    is_safe: bool
    block_conflicts: List[ScheduleConflict]
    route_conflicts: List[ScheduleConflict]
    maintenance_conflicts: List[ScheduleConflict]
    all_occupancies: List[SectionOccupancy]

    @property
    def all_conflicts(self) -> List[ScheduleConflict]:
        return self.block_conflicts + self.route_conflicts + self.maintenance_conflicts


class OccupancyEngine:
    """占线检查引擎 - 整合闭塞、进路、施工封锁检查"""

    def __init__(self, network: RailwayNetwork):
        self.network = network
        self.store = OccupancyStore()
        self.block_checker = BlockChecker(network)
        self.route_checker = RouteChecker(network)

    def reset(self) -> None:
        self.store.clear()

    def load_graph(self, graph: TimetableGraph) -> OccupancyCheckResult:
        self.reset()
        all_conflicts: List[ScheduleConflict] = []
        all_occs: List[SectionOccupancy] = []

        existing_for_check: Dict[str, List[SectionOccupancy]] = defaultdict(list)

        for tt in graph.timetables.values():
            if tt.is_cancelled:
                continue

            block_result = self.block_checker.check_section_conflicts(tt, existing_for_check)
            route_result = self.route_checker.check_track_conflicts(tt, existing_for_check)

            all_conflicts.extend(block_result.conflicts)
            all_conflicts.extend(route_result.conflicts)

            new_occs = self._register_timetable(tt, existing_for_check)
            all_occs.extend(new_occs)

        return OccupancyCheckResult(
            is_safe=len(all_conflicts) == 0,
            block_conflicts=[c for c in all_conflicts if c.conflict_type == "section_block_conflict"],
            route_conflicts=[c for c in all_conflicts if c.conflict_type == "route_occupancy_conflict"],
            maintenance_conflicts=[c for c in all_conflicts if c.conflict_type == "maintenance_conflict"],
            all_occupancies=all_occs
        )

    def _register_timetable(
        self,
        tt: TrainTimetable,
        existing_index: Dict[str, List[SectionOccupancy]]
    ) -> List[SectionOccupancy]:
        new_occs: List[SectionOccupancy] = []

        block_occs = self.block_checker.generate_section_occupancies(tt)
        track_occs = self.route_checker.generate_track_occupancies(tt)
        shunt_occs = self.route_checker.generate_shunting_occupancies(tt)

        for occ in block_occs + track_occs + shunt_occs:
            self.store.add_occupancy(occ)
            key = f"{occ.resource_type}:{occ.resource_id}"
            existing_index[key].append(occ)
            new_occs.append(occ)

        return new_occs

    def check_single_timetable(self, tt: TrainTimetable) -> OccupancyCheckResult:
        existing_index: Dict[str, List[SectionOccupancy]] = defaultdict(list)
        for occ in self.store.get_all_occupancies():
            key = f"{occ.resource_type}:{occ.resource_id}"
            existing_index[key].append(occ)

        block_result = self.block_checker.check_section_conflicts(tt, existing_index)
        route_result = self.route_checker.check_track_conflicts(tt, existing_index)

        return OccupancyCheckResult(
            is_safe=block_result.is_safe and route_result.is_safe,
            block_conflicts=block_result.conflicts,
            route_conflicts=route_result.conflicts,
            maintenance_conflicts=[],
            all_occupancies=self.store.get_all_occupancies()
        )

    def add_maintenance_block(
        self,
        resource_type: str,
        resource_id: str,
        start_time: datetime,
        end_time: datetime,
        description: str = ""
    ) -> SectionOccupancy:
        occ = SectionOccupancy(
            occupancy_id=f"maint_{resource_id}_{start_time.strftime('%Y%m%d%H%M')}",
            resource_type=resource_type,
            resource_id=resource_id,
            timetable_id="maintenance",
            train_number="施工封锁",
            start_time=start_time,
            end_time=end_time,
            occupancy_type="maintenance",
            attributes={"description": description}
        )
        self.store.add_occupancy(occ)
        return occ

    def get_resource_schedule(
        self,
        resource_type: str,
        resource_id: str,
        start: datetime,
        end: datetime
    ) -> List[SectionOccupancy]:
        return self.store.get_occupancies(resource_type, resource_id, start, end)

    def find_available_windows(
        self,
        resource_type: str,
        resource_id: str,
        start: datetime,
        end: datetime,
        min_duration_seconds: int
    ) -> List[Tuple[datetime, datetime]]:
        occs = sorted(
            self.store.get_occupancies(resource_type, resource_id, start, end),
            key=lambda o: o.start_time
        )

        windows: List[Tuple[datetime, datetime]] = []
        cursor = start

        for occ in occs:
            if occ.start_time > cursor:
                gap = int((occ.start_time - cursor).total_seconds())
                if gap >= min_duration_seconds:
                    windows.append((cursor, occ.start_time))
            cursor = max(cursor, occ.end_time)

        if cursor < end:
            gap = int((end - cursor).total_seconds())
            if gap >= min_duration_seconds:
                windows.append((cursor, end))

        return windows

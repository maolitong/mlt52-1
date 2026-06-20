from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass

from app.domain.enums import SignalSectionType
from app.domain.infrastructure import RailwayNetwork, SignalSection
from app.domain.train import TrainTimetable, TimetableStop
from app.domain.rules import SectionOccupancy, ScheduleConflict


@dataclass
class BlockCheckResult:
    """闭塞检查结果"""
    is_safe: bool
    conflicts: List[ScheduleConflict]
    occupied_sections: List[str]
    headway_violations: List[str]


class BlockChecker:
    """闭塞区间检查器 - 检查区间占用冲突与追踪间隔"""

    MIN_HEADWAY_AUTOMATIC = 180
    MIN_HEADWAY_SEMI_AUTO = 360
    BUFFER_SAFETY = 30

    def __init__(self, network: RailwayNetwork):
        self.network = network

    def _get_section_for_station_pair(
        self, line_id: str, from_station_id: str, to_station_id: str
    ) -> List[SignalSection]:
        line = self.network.get_line(line_id)
        if not line:
            return []

        from_st = line.get_station(from_station_id)
        to_st = line.get_station(to_station_id)
        if not from_st or not to_st:
            return []

        start_m = min(from_st.mileage, to_st.mileage)
        end_m = max(from_st.mileage, to_st.mileage)

        sections = []
        for sec in line.signal_sections:
            if sec.end_mileage >= start_m and sec.start_mileage <= end_m:
                sections.append(sec)
        return sorted(sections, key=lambda s: s.start_mileage)

    def _calculate_min_headway(self, section: SignalSection) -> int:
        if section.section_type == SignalSectionType.AUTOMATIC_BLOCK:
            return self.MIN_HEADWAY_AUTOMATIC
        elif section.section_type == SignalSectionType.SEMI_AUTOMATIC_BLOCK:
            return self.MIN_HEADWAY_SEMI_AUTO
        else:
            return 600

    def generate_section_occupancies(
        self, timetable: TrainTimetable
    ) -> List[SectionOccupancy]:
        occs: List[SectionOccupancy] = []
        stops = sorted(timetable.stops, key=lambda s: s.sequence)

        for i in range(len(stops) - 1):
            curr, nxt = stops[i], stops[i + 1]
            if not curr.scheduled_departure or not nxt.scheduled_arrival:
                continue

            sections = self._get_section_for_station_pair(
                timetable.line_id, curr.station_id, nxt.station_id
            )
            total_distance = sum(s.length_km for s in sections) or 1
            total_time = (nxt.scheduled_arrival - curr.scheduled_departure).total_seconds()

            running_time = 0.0
            for j, sec in enumerate(sections):
                seg_ratio = sec.length_km / total_distance
                seg_time = total_time * seg_ratio

                sec_start = curr.scheduled_departure + timedelta(seconds=running_time)
                running_time += seg_time
                sec_end = curr.scheduled_departure + timedelta(seconds=running_time)

                if j == 0:
                    sec_start = curr.scheduled_departure
                if j == len(sections) - 1:
                    sec_end = nxt.scheduled_arrival

                occs.append(SectionOccupancy(
                    occupancy_id=f"sec_{timetable.timetable_id}_{sec.section_id}_{i}",
                    resource_type="section",
                    resource_id=sec.section_id,
                    timetable_id=timetable.timetable_id,
                    train_number=timetable.train.train_number,
                    start_time=sec_start,
                    end_time=sec_end + timedelta(seconds=self.BUFFER_SAFETY),
                    occupancy_type="train"
                ))

        return occs

    def check_section_conflicts(
        self,
        timetable: TrainTimetable,
        existing_occupancies: Dict[str, List[SectionOccupancy]]
    ) -> BlockCheckResult:
        conflicts: List[ScheduleConflict] = []
        occupied: List[str] = []
        headway_violations: List[str] = []

        new_occs = self.generate_section_occupancies(timetable)

        for new_occ in new_occs:
            occupied.append(new_occ.resource_id)
            key = f"{new_occ.resource_type}:{new_occ.resource_id}"
            existing = existing_occupancies.get(key, [])

            section = None
            for line in self.network.lines.values():
                for sec in line.signal_sections:
                    if sec.section_id == new_occ.resource_id:
                        section = sec
                        break
                if section:
                    break

            min_headway = self._calculate_min_headway(section) if section else 300

            for ex_occ in existing:
                if ex_occ.timetable_id == timetable.timetable_id:
                    continue

                if new_occ.overlaps_with(ex_occ, buffer_seconds=min_headway):
                    conflicts.append(ScheduleConflict(
                        conflict_id=f"block_conflict_{new_occ.occupancy_id}_{ex_occ.occupancy_id}",
                        conflict_type="section_block_conflict",
                        severity="critical",
                        timetable_id_1=timetable.timetable_id,
                        timetable_id_2=ex_occ.timetable_id,
                        section_id=new_occ.resource_id,
                        conflict_start=max(new_occ.start_time, ex_occ.start_time),
                        conflict_end=min(new_occ.end_time, ex_occ.end_time),
                        description=(
                            f"区段{new_occ.resource_id}冲突: "
                            f"列车{timetable.train.train_number}与{ex_occ.train_number} "
                            f"占用时间重叠，需最小间隔{min_headway}秒"
                        )
                    ))

        return BlockCheckResult(
            is_safe=len(conflicts) == 0,
            conflicts=conflicts,
            occupied_sections=occupied,
            headway_violations=headway_violations
        )

from __future__ import annotations
from typing import List, Optional, Dict
from datetime import datetime, timedelta
from dataclasses import dataclass

from app.domain.infrastructure import RailwayNetwork, Station, Track, SignalSection
from app.domain.train import TrainTimetable, TimetableStop
from app.domain.rules import SectionOccupancy, ScheduleConflict


@dataclass
class RouteCheckResult:
    is_safe: bool
    conflicts: List[ScheduleConflict]
    occupied_resources: List[str]


class RouteChecker:
    """进路检查器 - 检查车站进路、股道占用冲突"""

    ROUTE_PREPARE_SECONDS = 60
    ROUTE_RELEASE_SECONDS = 30
    TRACK_BUFFER = 60

    def __init__(self, network: RailwayNetwork):
        self.network = network

    def generate_track_occupancies(
        self, timetable: TrainTimetable
    ) -> List[SectionOccupancy]:
        occs: List[SectionOccupancy] = []

        for stop in timetable.stops:
            if stop.is_pass or not stop.planned_track_id:
                continue
            if not stop.scheduled_arrival and not stop.scheduled_departure:
                continue

            start = (stop.scheduled_arrival or stop.scheduled_departure) - timedelta(seconds=self.ROUTE_PREPARE_SECONDS)
            end = (stop.scheduled_departure or stop.scheduled_arrival) + timedelta(seconds=self.ROUTE_RELEASE_SECONDS)

            occs.append(SectionOccupancy(
                occupancy_id=f"track_{timetable.timetable_id}_{stop.station_id}",
                resource_type="track",
                resource_id=stop.planned_track_id,
                timetable_id=timetable.timetable_id,
                train_number=timetable.train.train_number,
                start_time=start,
                end_time=end,
                occupancy_type="train"
            ))

        return occs

    def generate_station_occupancies(
        self, timetable: TrainTimetable
    ) -> List[SectionOccupancy]:
        occs: List[SectionOccupancy] = []
        stops = sorted(timetable.stops, key=lambda s: s.sequence)

        for i in range(len(stops) - 1):
            curr, nxt = stops[i], stops[i + 1]
            station = self.network.get_station(curr.station_id)
            if not station:
                continue

            if curr.scheduled_departure:
                start = curr.scheduled_departure - timedelta(seconds=self.ROUTE_PREPARE_SECONDS)
            elif curr.scheduled_arrival:
                start = curr.scheduled_arrival

            if nxt.scheduled_arrival:
                end = nxt.scheduled_arrival + timedelta(seconds=self.ROUTE_RELEASE_SECONDS)
            elif nxt.scheduled_departure:
                end = nxt.scheduled_departure

            if not start or not end:
                continue

            occs.append(SectionOccupancy(
                occupancy_id=f"station_{timetable.timetable_id}_{curr.station_id}_{i}",
                resource_type="station",
                resource_id=curr.station_id,
                timetable_id=timetable.timetable_id,
                train_number=timetable.train.train_number,
                start_time=start,
                end_time=end,
                occupancy_type="train"
            ))

        return occs

    def generate_shunting_occupancies(
        self, timetable: TrainTimetable
    ) -> List[SectionOccupancy]:
        occs: List[SectionOccupancy] = []

        for stop in timetable.stops:
            if not stop.has_shunting or stop.shunting_seconds <= 0:
                continue
            if not stop.scheduled_arrival or not stop.scheduled_departure:
                continue

            shunt_start = stop.scheduled_arrival + timedelta(seconds=60)
            shunt_end = shunt_start + timedelta(seconds=stop.shunting_seconds)

            station = self.network.get_station(stop.station_id)
            if not station:
                continue

            for track in station.tracks:
                if track.track_type.value == "marshalling":
                    occs.append(SectionOccupancy(
                        occupancy_id=f"shunt_{timetable.timetable_id}_{stop.station_id}_{track.track_id}",
                        resource_type="track",
                        resource_id=track.track_id,
                        timetable_id=timetable.timetable_id,
                        train_number=timetable.train.train_number,
                        start_time=shunt_start,
                        end_time=shunt_end,
                        occupancy_type="shunting"
                    ))
                    break

        return occs

    def check_track_conflicts(
        self,
        timetable: TrainTimetable,
        existing_occupancies: Dict[str, List[SectionOccupancy]]
    ) -> RouteCheckResult:
        conflicts: List[ScheduleConflict] = []
        resources: List[str] = []

        new_occs = self.generate_track_occupancies(timetable)
        new_occs.extend(self.generate_shunting_occupancies(timetable))

        for new_occ in new_occs:
            resources.append(f"{new_occ.resource_type}:{new_occ.resource_id}")
            key = f"{new_occ.resource_type}:{new_occ.resource_id}"
            existing = existing_occupancies.get(key, [])

            for ex_occ in existing:
                if ex_occ.timetable_id == timetable.timetable_id:
                    continue

                if new_occ.overlaps_with(ex_occ, buffer_seconds=self.TRACK_BUFFER):
                    resource_type_label = "股道" if new_occ.resource_type == "track" else "车站"
                    conflicts.append(ScheduleConflict(
                        conflict_id=f"route_conflict_{new_occ.occupancy_id}_{ex_occ.occupancy_id}",
                        conflict_type="route_occupancy_conflict",
                        severity="high",
                        timetable_id_1=timetable.timetable_id,
                        timetable_id_2=ex_occ.timetable_id,
                        station_id=new_occ.resource_id if new_occ.resource_type == "station" else None,
                        conflict_start=max(new_occ.start_time, ex_occ.start_time),
                        conflict_end=min(new_occ.end_time, ex_occ.end_time),
                        description=(
                            f"{resource_type_label}{new_occ.resource_id}占用冲突: "
                            f"列车{timetable.train.train_number}与{ex_occ.train_number} "
                            f"在{new_occ.occupancy_type}作业中时间重叠"
                        )
                    ))

        return RouteCheckResult(
            is_safe=len(conflicts) == 0,
            conflicts=conflicts,
            occupied_resources=resources
        )

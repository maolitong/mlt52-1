from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict

from app.domain.enums import TrackType, TrainType
from app.domain.infrastructure import RailwayNetwork, Station, Track
from app.domain.train import Train, TrainTimetable, TimetableStop, TimetableGraph
from app.domain.rules import ScheduleConflict

from .constraints import TrackConstraintChecker, ConstraintCheckResult, TrackConstraint
from .emu_connection import EMUConnectionManager, EMUConnection


@dataclass
class TrackAssignment:
    """股道分配结果"""
    timetable_id: str
    train_number: str
    station_id: str
    station_name: str
    track_id: str
    track_name: str
    start_time: datetime
    end_time: datetime
    score: int = 0
    reasons: List[str] = field(default_factory=list)
    is_emergency: bool = False


@dataclass
class AllocationResult:
    """分配求解结果"""
    is_success: bool
    assignments: List[TrackAssignment] = field(default_factory=list)
    unresolved: List[Tuple[str, str, str]] = field(default_factory=list)
    conflicts: List[ScheduleConflict] = field(default_factory=list)


class TrackAllocator:
    """股道分配求解器 - 基于约束满足与评分的贪心分配算法"""

    TRACK_BUFFER_SECONDS = 120
    PREPARE_SECONDS = 60
    RELEASE_SECONDS = 30

    def __init__(self, network: RailwayNetwork):
        self.network = network
        self.constraint_checker = TrackConstraintChecker()
        self.emu_manager = EMUConnectionManager()
        self._assignments: Dict[str, Dict[str, TrackAssignment]] = defaultdict(dict)

    def reset(self) -> None:
        self.constraint_checker.clear()
        self._assignments.clear()

    def _score_track(
        self,
        track: Track,
        train: Train,
        stop: TimetableStop,
        start: datetime,
        end: datetime,
        direction: str
    ) -> Tuple[int, List[str]]:
        score = 0
        reasons: List[str] = []

        type_result = self.constraint_checker.check_track_type(track, train)
        if not type_result.is_feasible:
            return -99999, [v.reason for v in type_result.violated]

        occ_result = self.constraint_checker.check_occupancy(
            track, start, end, self.TRACK_BUFFER_SECONDS
        )
        if not occ_result.is_feasible:
            return -99999, [v.reason for v in occ_result.violated]

        dir_result = self.constraint_checker.check_direction(track, direction)
        score -= dir_result.total_penalty
        for s in dir_result.satisfied:
            reasons.append(s.reason)

        pref_result = self.constraint_checker.check_preferred_type(track, train, stop)
        score -= pref_result.total_penalty
        for v in pref_result.violated:
            reasons.append(v.reason)
        for s in pref_result.satisfied:
            reasons.append(s.reason)
            score += abs(s.penalty)

        if track.track_type == TrackType.ARRIVAL_DEPARTURE:
            score += 30
            reasons.append("到发线优先")
        elif track.track_type == TrackType.PASSING:
            score += 10
        elif track.track_type == TrackType.MARSHALLING and stop.has_shunting:
            score += 50
            reasons.append("编组线适合调车作业")

        if train.is_emu and track.can_emu_connect:
            score += 40
            reasons.append("支持动车组接续")

        if track.effective_length_m >= train.length_m * 1.5:
            score += 5

        return score, reasons

    def _determine_direction(
        self, timetable: TrainTimetable, stop: TimetableStop
    ) -> str:
        stops_sorted = sorted(timetable.stops, key=lambda s: s.sequence)
        idx = next(i for i, s in enumerate(stops_sorted) if s.station_id == stop.station_id)

        if idx == 0:
            next_stop = stops_sorted[idx + 1]
            station = self.network.get_station(stop.station_id)
            next_station = self.network.get_station(next_stop.station_id)
            if station and next_station:
                return "up" if next_station.mileage > station.mileage else "down"
        elif idx == len(stops_sorted) - 1:
            prev_stop = stops_sorted[idx - 1]
            station = self.network.get_station(stop.station_id)
            prev_station = self.network.get_station(prev_stop.station_id)
            if station and prev_station:
                return "up" if station.mileage > prev_station.mileage else "down"
        else:
            prev_stop = stops_sorted[idx - 1]
            station = self.network.get_station(stop.station_id)
            prev_station = self.network.get_station(prev_stop.station_id)
            if station and prev_station:
                return "up" if station.mileage > prev_station.mileage else "down"

        return "bidirectional"

    def allocate_station(
        self,
        timetable: TrainTimetable,
        stop: TimetableStop
    ) -> Optional[TrackAssignment]:
        if stop.is_pass:
            return None

        station = self.network.get_station(stop.station_id)
        if not station:
            return None

        start = (stop.scheduled_arrival or stop.scheduled_departure) - timedelta(seconds=self.PREPARE_SECONDS)
        end = (stop.scheduled_departure or stop.scheduled_arrival) + timedelta(seconds=self.RELEASE_SECONDS)

        if not start or not end:
            return None

        direction = self._determine_direction(timetable, stop)

        candidates: List[Tuple[int, Track, List[str]]] = []
        for track in station.tracks:
            if not track.is_active:
                continue
            score, reasons = self._score_track(track, timetable.train, stop, start, end, direction)
            if score > -99999:
                candidates.append((score, track, reasons))

        if not candidates:
            return None

        candidates.sort(key=lambda x: x[0], reverse=True)
        best_score, best_track, reasons = candidates[0]

        assignment = TrackAssignment(
            timetable_id=timetable.timetable_id,
            train_number=timetable.train.train_number,
            station_id=stop.station_id,
            station_name=stop.station_name,
            track_id=best_track.track_id,
            track_name=best_track.track_name,
            start_time=start,
            end_time=end,
            score=best_score,
            reasons=reasons
        )

        if timetable.train.is_emu and timetable.train.emu_id:
            if stop.is_destination:
                self.emu_manager.add_connection(EMUConnection(
                    emu_id=timetable.train.emu_id,
                    arrival_timetable_id=timetable.timetable_id,
                    departure_timetable_id="",
                    station_id=stop.station_id,
                    arrival_time=stop.scheduled_arrival or stop.scheduled_departure or datetime.now(),
                    departure_time=datetime.max,
                    arrival_track_id=best_track.track_id,
                    departure_track_id=""
                ))
            elif stop.is_origin:
                self.emu_manager.add_connection(EMUConnection(
                    emu_id=timetable.train.emu_id,
                    arrival_timetable_id="",
                    departure_timetable_id=timetable.timetable_id,
                    station_id=stop.station_id,
                    arrival_time=datetime.min,
                    departure_time=stop.scheduled_departure or stop.scheduled_arrival or datetime.now(),
                    arrival_track_id="",
                    departure_track_id=best_track.track_id
                ))

        self.constraint_checker.register_occupancy(
            best_track.track_id, start, end, timetable.timetable_id
        )
        self._assignments[timetable.timetable_id][stop.station_id] = assignment

        return assignment

    def allocate_timetable(self, timetable: TrainTimetable) -> AllocationResult:
        result = AllocationResult(is_success=True)
        stops_sorted = sorted(timetable.stops, key=lambda s: s.sequence)

        for stop in stops_sorted:
            if stop.is_pass:
                continue
            assignment = self.allocate_station(timetable, stop)
            if assignment:
                result.assignments.append(assignment)
                stop.assigned_track_id = assignment.track_id
            else:
                result.is_success = False
                result.unresolved.append((timetable.timetable_id, stop.station_id, stop.station_name))
                result.conflicts.append(ScheduleConflict(
                    conflict_id=f"alloc_fail_{timetable.timetable_id}_{stop.station_id}",
                    conflict_type="track_allocation_failure",
                    severity="high",
                    timetable_id_1=timetable.timetable_id,
                    station_id=stop.station_id,
                    conflict_start=stop.scheduled_arrival or stop.scheduled_departure or datetime.now(),
                    conflict_end=stop.scheduled_departure or stop.scheduled_arrival or datetime.now(),
                    description=f"车站{stop.station_name}无可用股道分配给列车{timetable.train.train_number}"
                ))

        return result

    def allocate_graph(self, graph: TimetableGraph) -> AllocationResult:
        self.reset()
        final = AllocationResult(is_success=True)

        sorted_timetables = sorted(
            [tt for tt in graph.timetables.values() if not tt.is_cancelled],
            key=lambda tt: (
                -tt.train.is_passenger,
                tt.train.train_type.value,
                min((s.scheduled_departure or s.scheduled_arrival or datetime.max) for s in tt.stops)
            )
        )

        for tt in sorted_timetables:
            result = self.allocate_timetable(tt)
            final.assignments.extend(result.assignments)
            final.unresolved.extend(result.unresolved)
            final.conflicts.extend(result.conflicts)
            if not result.is_success:
                final.is_success = False

        return final

    def get_assignment(self, timetable_id: str, station_id: str) -> Optional[TrackAssignment]:
        return self._assignments.get(timetable_id, {}).get(station_id)

    def get_track_assignments(self, track_id: str) -> List[TrackAssignment]:
        result = []
        for tt_map in self._assignments.values():
            for assignment in tt_map.values():
                if assignment.track_id == track_id:
                    result.append(assignment)
        return sorted(result, key=lambda a: a.start_time)

from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field

from app.domain.enums import TrackType, TrainType
from app.domain.infrastructure import Station, Track
from app.domain.train import Train, TrainTimetable, TimetableStop


@dataclass
class TrackConstraint:
    """股道分配约束"""
    track_id: str
    is_hard: bool = True
    reason: str = ""
    penalty: int = 0


@dataclass
class ConstraintCheckResult:
    is_feasible: bool
    satisfied: List[TrackConstraint] = field(default_factory=list)
    violated: List[TrackConstraint] = field(default_factory=list)

    @property
    def total_penalty(self) -> int:
        return sum(c.penalty for c in self.violated)


class TrackConstraintChecker:
    """股道约束检查器"""

    def __init__(self):
        self._track_occupancy: Dict[str, List[Tuple[datetime, datetime, str]]] = {}

    def register_occupancy(self, track_id: str, start: datetime, end: datetime, timetable_id: str) -> None:
        if track_id not in self._track_occupancy:
            self._track_occupancy[track_id] = []
        self._track_occupancy[track_id].append((start, end, timetable_id))
        self._track_occupancy[track_id].sort(key=lambda x: x[0])

    def clear(self) -> None:
        self._track_occupancy.clear()

    def check_track_type(self, track: Track, train: Train) -> ConstraintCheckResult:
        result = ConstraintCheckResult(is_feasible=True)

        if not track.can_accept_train(train.train_type.value, train.length_m):
            result.violated.append(TrackConstraint(
                track_id=track.track_id,
                is_hard=True,
                reason=f"股道{track.track_name}类型或长度不满足列车{train.train_number}要求",
                penalty=10000
            ))
            result.is_feasible = False
        else:
            result.satisfied.append(TrackConstraint(
                track_id=track.track_id,
                reason=f"股道{track.track_name}类型与长度兼容",
                penalty=0
            ))

        if train.is_passenger and track.track_type == TrackType.FREIGHT_LOADING:
            result.violated.append(TrackConstraint(
                track_id=track.track_id,
                is_hard=True,
                reason="客运列车不得占用货运装卸线",
                penalty=10000
            ))
            result.is_feasible = False

        if train.is_oversize and track.track_type != TrackType.PASSING:
            if "oversize_allowed" not in track.attributes or not track.attributes["oversize_allowed"]:
                result.violated.append(TrackConstraint(
                    track_id=track.track_id,
                    is_hard=True,
                    reason=f"超限列车需占用超限专用股道",
                    penalty=10000
                ))
                result.is_feasible = False

        return result

    def check_occupancy(
        self,
        track: Track,
        start: datetime,
        end: datetime,
        buffer_seconds: int = 120
    ) -> ConstraintCheckResult:
        result = ConstraintCheckResult(is_feasible=True)
        buffer = timedelta(seconds=buffer_seconds)
        occupied = self._track_occupancy.get(track.track_id, [])

        for occ_start, occ_end, tt_id in occupied:
            if start <= occ_end + buffer and end + buffer >= occ_start:
                result.violated.append(TrackConstraint(
                    track_id=track.track_id,
                    is_hard=True,
                    reason=f"股道{track.track_name}在{start}~{end}时段与时刻表{tt_id}冲突",
                    penalty=5000
                ))
                result.is_feasible = False
                break

        if result.is_feasible:
            result.satisfied.append(TrackConstraint(
                track_id=track.track_id,
                reason=f"股道{track.track_name}在时段内空闲",
                penalty=0
            ))

        return result

    def check_direction(self, track: Track, direction: str) -> ConstraintCheckResult:
        result = ConstraintCheckResult(is_feasible=True)

        if track.direction.value != "bidirectional" and track.direction.value != direction:
            result.violated.append(TrackConstraint(
                track_id=track.track_id,
                is_hard=False,
                reason=f"股道{track.track_name}方向与列车运行方向不匹配",
                penalty=100
            ))
        else:
            result.satisfied.append(TrackConstraint(
                track_id=track.track_id,
                reason="方向兼容",
                penalty=0
            ))

        return result

    def check_preferred_type(
        self, track: Track, train: Train, stop: TimetableStop
    ) -> ConstraintCheckResult:
        result = ConstraintCheckResult(is_feasible=True)

        if stop.is_origin or stop.is_destination:
            if track.track_type in [TrackType.ARRIVAL_DEPARTURE, TrackType.PASSING]:
                result.satisfied.append(TrackConstraint(
                    track_id=track.track_id,
                    reason="始发/终到站使用到发线或通过线",
                    penalty=0
                ))
            else:
                result.violated.append(TrackConstraint(
                    track_id=track.track_id,
                    is_hard=False,
                    reason="始发/终到站建议使用到发线",
                    penalty=50
                ))

        if stop.has_shunting:
            if track.track_type == TrackType.MARSHALLING:
                result.satisfied.append(TrackConstraint(
                    track_id=track.track_id,
                    reason="有调车作业使用编组线",
                    penalty=-50
                ))

        return result

"""冲突检测与消解 - 基于优先级的冲突判定算法

冲突检测优先级（从高到低）：
1. passenger_over_freight: 客优货让
2. high_speed_over_normal: 高速优先
3. scheduled_over_extra: 图定优先
4. earlier_over_later: 先到先得
5. emu_connection_protected: 动车组接续保护
"""

from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from enum import Enum

from app.domain.enums import TrainType
from app.domain.train import TrainTimetable, TimetableStop, TimetableGraph, Train
from app.domain.rules import ScheduleConflict
from app.domain.services import TrainPriorityEvaluator


class ConflictType(str, Enum):
    SECTION_OCCUPANCY = "section_occupancy"
    TRACK_OCCUPANCY = "track_occupancy"
    HEADWAY_VIOLATION = "headway_violation"
    MEET_POINT = "meet_point"
    OVERTAKE_POINT = "overtake_point"
    EMU_TURNAROUND = "emu_turnaround"
    MAINTENANCE = "maintenance"


class ResolutionStrategy(str, Enum):
    DELAY_LOW_PRIORITY = "delay_low_priority"
    REROUTE = "reroute"
    CHANGE_TRACK = "change_track"
    CANCEL_LOW_PRIORITY = "cancel_low_priority"
    ADD_OVERTAKE_STATION = "add_overtake_station"
    SPEED_ADJUSTMENT = "speed_adjustment"


@dataclass
class ConflictPair:
    """冲突列车对"""
    timetable_1: TrainTimetable
    timetable_2: TrainTimetable
    conflict_type: ConflictType
    station_id: Optional[str]
    section_id: Optional[str]
    conflict_start: datetime
    conflict_end: datetime
    overlap_seconds: int

    @property
    def priority_score(self) -> int:
        score, _ = TrainPriorityEvaluator.evaluate(self.timetable_1, self.timetable_2)
        return score

    @property
    def winner(self) -> TrainTimetable:
        return self.timetable_1 if self.priority_score >= 0 else self.timetable_2

    @property
    def loser(self) -> TrainTimetable:
        return self.timetable_2 if self.priority_score >= 0 else self.timetable_1


@dataclass
class ResolutionAction:
    """消解动作"""
    strategy: ResolutionStrategy
    target_timetable_id: str
    target_train_number: str
    description: str
    delay_seconds: int = 0
    new_track_id: Optional[str] = None
    new_station_id: Optional[str] = None
    priority_order: List[str] = field(default_factory=list)


@dataclass
class ConflictResolutionResult:
    """冲突消解结果"""
    is_resolved: bool
    conflicts: List[ConflictPair]
    actions: List[ResolutionAction]
    total_delay_added: int = 0
    unresolved_count: int = 0


class ConflictDetector:
    """冲突检测器"""

    HEADWAY_BUFFER = 180
    TRACK_BUFFER = 120

    def __init__(self):
        self.evaluator = TrainPriorityEvaluator

    def detect_section_conflicts(
        self, graph: TimetableGraph, station_id: Optional[str] = None
    ) -> List[ConflictPair]:
        conflicts: List[ConflictPair] = []
        timetables = list(graph.timetables.values())

        for i in range(len(timetables)):
            for j in range(i + 1, len(timetables)):
                tt1, tt2 = timetables[i], timetables[j]
                if tt1.is_cancelled or tt2.is_cancelled:
                    continue
                if tt1.line_id != tt2.line_id:
                    continue

                pair_conflicts = self._detect_pair_section_conflicts(tt1, tt2, station_id)
                conflicts.extend(pair_conflicts)

        return conflicts

    def _detect_pair_section_conflicts(
        self,
        tt1: TrainTimetable,
        tt2: TrainTimetable,
        filter_station: Optional[str]
    ) -> List[ConflictPair]:
        conflicts: List[ConflictPair] = []
        stops1 = sorted(tt1.stops, key=lambda s: s.sequence)
        stops2 = sorted(tt2.stops, key=lambda s: s.sequence)

        for s1 in stops1:
            for s2 in stops2:
                if s1.station_id != s2.station_id:
                    continue
                if filter_station and s1.station_id != filter_station:
                    continue

                t1_start = s1.scheduled_arrival or s1.scheduled_departure
                t1_end = s1.scheduled_departure or s1.scheduled_arrival
                t2_start = s2.scheduled_arrival or s2.scheduled_departure
                t2_end = s2.scheduled_departure or s2.scheduled_arrival

                if not t1_start or not t1_end or not t2_start or not t2_end:
                    continue

                buffer = timedelta(seconds=self.HEADWAY_BUFFER)
                overlap_start = max(t1_start, t2_start)
                overlap_end = min(t1_end, t2_end)

                if overlap_start <= overlap_end + buffer and (t1_start <= t2_end + buffer and t2_start <= t1_end + buffer):
                    overlap_seconds = int(max(0, (overlap_end - overlap_start).total_seconds()))
                    if overlap_seconds > 0 or (abs((t1_start - t2_start).total_seconds()) < self.HEADWAY_BUFFER):
                        if s1.planned_track_id and s2.planned_track_id and s1.planned_track_id == s2.planned_track_id:
                            ctype = ConflictType.TRACK_OCCUPANCY
                        else:
                            ctype = ConflictType.HEADWAY_VIOLATION

                        conflicts.append(ConflictPair(
                            timetable_1=tt1,
                            timetable_2=tt2,
                            conflict_type=ctype,
                            station_id=s1.station_id,
                            section_id=None,
                            conflict_start=overlap_start,
                            conflict_end=overlap_end,
                            overlap_seconds=max(overlap_seconds, self.HEADWAY_BUFFER)
                        ))

        return conflicts

    def detect_all(self, graph: TimetableGraph) -> List[ConflictPair]:
        conflicts: List[ConflictPair] = []
        conflicts.extend(self.detect_section_conflicts(graph))
        return conflicts


class ConflictResolver:
    """冲突消解器 - 基于优先级的消解策略"""

    def __init__(self):
        self.detector = ConflictDetector()

    def _generate_resolution_actions(
        self, conflict: ConflictPair
    ) -> List[ResolutionAction]:
        actions: List[ResolutionAction] = []
        winner = conflict.winner
        loser = conflict.loser

        priority_explanation = []
        _, reasons = TrainPriorityEvaluator.evaluate(winner, loser)
        priority_explanation.extend(reasons)

        if conflict.conflict_type in [ConflictType.TRACK_OCCUPANCY, ConflictType.HEADWAY_VIOLATION]:
            actions.append(ResolutionAction(
                strategy=ResolutionStrategy.DELAY_LOW_PRIORITY,
                target_timetable_id=loser.timetable_id,
                target_train_number=loser.train.train_number,
                description=(
                    f"因优先级规则({', '.join(priority_explanation) or '先到先得'})，"
                    f"列车{winner.train.train_number}优先通过，"
                    f"列车{loser.train.train_number}需在{conflict.station_id or conflict.section_id}待避"
                ),
                delay_seconds=conflict.overlap_seconds + 60,
                priority_order=priority_explanation
            ))

            actions.append(ResolutionAction(
                strategy=ResolutionStrategy.CHANGE_TRACK,
                target_timetable_id=loser.timetable_id,
                target_train_number=loser.train.train_number,
                description=f"为列车{loser.train.train_number}重新分配股道以避免冲突",
                priority_order=priority_explanation
            ))

        return actions

    def resolve(
        self,
        graph: TimetableGraph,
        max_iterations: int = 10
    ) -> ConflictResolutionResult:
        all_conflicts = self.detector.detect_all(graph)
        all_actions: List[ResolutionAction] = []
        total_delay = 0

        all_conflicts.sort(key=lambda c: abs(c.priority_score), reverse=True)

        for conflict in all_conflicts:
            actions = self._generate_resolution_actions(conflict)
            if actions:
                all_actions.append(actions[0])
                total_delay += actions[0].delay_seconds

        unresolved = len([c for c in all_conflicts if c.overlap_seconds > 600])

        return ConflictResolutionResult(
            is_resolved=unresolved == 0,
            conflicts=all_conflicts,
            actions=all_actions,
            total_delay_added=total_delay,
            unresolved_count=unresolved
        )

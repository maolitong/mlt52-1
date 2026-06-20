from __future__ import annotations
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from pydantic import BaseModel, Field, ConfigDict
from dataclasses import dataclass

from .enums import TrainType
from .infrastructure import RailwayNetwork, Station, SignalSection
from .train import TrainTimetable, TimetableStop, Train
from .rules import ScheduleConflict, RoutingConstraint


class RunningTimeCalculator:
    """区间运行时间计算器"""

    @staticmethod
    def calculate_section_time(
        length_km: float,
        max_speed: int,
        train_speed: int,
        acceleration_constant: float = 0.8
    ) -> int:
        effective_speed = min(max_speed, train_speed) * acceleration_constant
        if effective_speed <= 0:
            return 0
        time_hours = length_km / effective_speed
        return int(time_hours * 3600)

    @staticmethod
    def calculate_station_dwell(
        train_type: TrainType,
        is_major_station: bool,
        has_shunting: bool = False,
        min_stop: int = 120
    ) -> int:
        base = min_stop
        if is_major_station:
            base += 60
        if train_type in [TrainType.HIGH_SPEED_PASSENGER, TrainType.MOTOR_TRAIN_UNIT]:
            base = max(base, 60)
        elif train_type in [TrainType.FAST_PASSENGER, TrainType.NORMAL_PASSENGER]:
            base = max(base, 180)
        else:
            base = max(base, 300)
        if has_shunting:
            base += 300
        return base


class GraphValidator:
    """运行图校验器"""

    def __init__(self, network: RailwayNetwork):
        self.network = network

    def validate_timetable(self, timetable: TrainTimetable) -> List[ScheduleConflict]:
        conflicts: List[ScheduleConflict] = []
        stops = sorted(timetable.stops, key=lambda s: s.sequence)

        for i in range(len(stops) - 1):
            curr, nxt = stops[i], stops[i + 1]
            if curr.scheduled_departure and nxt.scheduled_arrival:
                if nxt.scheduled_arrival <= curr.scheduled_departure:
                    conflicts.append(ScheduleConflict(
                        conflict_id=f"time_order_{timetable.timetable_id}_{i}",
                        conflict_type="time_order_violation",
                        severity="high",
                        timetable_id_1=timetable.timetable_id,
                        station_id=curr.station_id,
                        conflict_start=curr.scheduled_departure,
                        conflict_end=nxt.scheduled_arrival,
                        description=f"列车{timetable.train.train_number}在{curr.station_name}的出发时间晚于下一站到达时间"
                    ))

        for stop in stops:
            if stop.is_pass:
                continue
            station = self.network.get_station(stop.station_id)
            if station and stop.planned_track_id:
                track = station.get_track(stop.planned_track_id)
                if track:
                    if not track.can_accept_train(timetable.train.train_type.value, timetable.train.length_m):
                        conflicts.append(ScheduleConflict(
                            conflict_id=f"track_incompat_{timetable.timetable_id}_{stop.station_id}",
                            conflict_type="track_incompatibility",
                            severity="critical",
                            timetable_id_1=timetable.timetable_id,
                            station_id=stop.station_id,
                            conflict_start=stop.scheduled_arrival or stop.scheduled_departure or datetime.now(),
                            conflict_end=stop.scheduled_departure or stop.scheduled_arrival or datetime.now(),
                            description=f"股道{track.track_name}不满足列车{timetable.train.train_number}类型或长度要求"
                        ))

        return conflicts

    def validate_graph(self, graph, constraints: Optional[List[RoutingConstraint]] = None) -> List[ScheduleConflict]:
        all_conflicts: List[ScheduleConflict] = []
        for tt in graph.timetables.values():
            if not tt.is_cancelled:
                all_conflicts.extend(self.validate_timetable(tt))
        return all_conflicts


class TrainPriorityEvaluator:
    """列车优先级评估器 - 冲突检测优先级算法"""

    PRIORITY_RULES = [
        ("passenger_over_freight", "客运列车优先于货运列车"),
        ("high_speed_over_normal", "高速列车优先于普速列车"),
        ("scheduled_over_extra", "图定列车优先于加开列车"),
        ("earlier_over_later", "先到先得原则"),
        ("emu_keep_connection", "动车组接续优先"),
    ]

    @classmethod
    def evaluate(cls, t1: TrainTimetable, t2: TrainTimetable) -> tuple[int, List[str]]:
        score = 0
        reasons: List[str] = []

        if t1.train.is_passenger and not t2.train.is_passenger:
            score += 100
            reasons.append("客运优先")
        elif t2.train.is_passenger and not t1.train.is_passenger:
            score -= 100

        hs_types = {TrainType.HIGH_SPEED_PASSENGER, TrainType.MOTOR_TRAIN_UNIT}
        if t1.train.train_type in hs_types and t2.train.train_type not in hs_types:
            score += 50
            reasons.append("高速优先")
        elif t2.train.train_type in hs_types and t1.train.train_type not in hs_types:
            score -= 50

        if not t1.is_extra_train and t2.is_extra_train:
            score += 30
            reasons.append("图定优先")
        elif not t2.is_extra_train and t1.is_extra_train:
            score -= 30

        score += (t2.train.priority - t1.train.priority) * 5

        return score, reasons

    @classmethod
    def get_priority_rank(cls, timetable: TrainTimetable) -> int:
        base = timetable.train.priority
        if timetable.train.is_passenger:
            base -= 3
        if timetable.train.train_type in {TrainType.HIGH_SPEED_PASSENGER, TrainType.MOTOR_TRAIN_UNIT}:
            base -= 2
        if timetable.is_extra_train:
            base += 2
        return max(1, min(10, base))

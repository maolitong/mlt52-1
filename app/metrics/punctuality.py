from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict, Counter

from app.domain.enums import TrainType, DelaySeverity, TrackType
from app.domain.train import TrainTimetable, TimetableGraph, TimetableStop
from app.domain.infrastructure import RailwayNetwork, Station, Track


@dataclass
class PunctualityStats:
    """正点率统计"""
    total_trains: int = 0
    on_time_trains: int = 0
    delayed_trains: int = 0
    cancelled_trains: int = 0
    total_stops: int = 0
    on_time_stops: int = 0
    delayed_stops: int = 0
    average_delay_seconds: float = 0.0
    max_delay_seconds: int = 0
    delay_distribution: Dict[str, int] = field(default_factory=dict)
    train_type_breakdown: Dict[str, "PunctualityStats"] = field(default_factory=dict)
    station_breakdown: Dict[str, "PunctualityStats"] = field(default_factory=dict)

    @property
    def train_on_time_rate(self) -> float:
        if self.total_trains == 0:
            return 0.0
        return self.on_time_trains / self.total_trains

    @property
    def stop_on_time_rate(self) -> float:
        if self.total_stops == 0:
            return 0.0
        return self.on_time_stops / self.total_stops


@dataclass
class TrackUtilization:
    """股道利用率统计"""
    track_id: str
    track_name: str
    station_id: str
    station_name: str
    track_type: str
    total_occupied_seconds: int = 0
    total_available_seconds: int = 0
    utilization_rate: float = 0.0
    occupancy_count: int = 0
    peak_utilization_rate: float = 0.0
    train_types: List[str] = field(default_factory=list)

    @property
    def is_high_utilization(self) -> bool:
        return self.utilization_rate >= 0.85


@dataclass
class BottleneckSection:
    """瓶颈区段"""
    section_id: str
    section_name: str
    line_id: str
    utilization_rate: float
    average_delay_seconds: float
    conflict_count: int
    train_count: int
    severity: str
    suggestion: str


@dataclass
class MetricsReport:
    """综合指标报表"""
    period_start: datetime
    period_end: datetime
    period_minutes: int
    punctuality: PunctualityStats = field(default_factory=PunctualityStats)
    track_utilizations: List[TrackUtilization] = field(default_factory=list)
    bottlenecks: List[BottleneckSection] = field(default_factory=list)
    summary: Dict[str, any] = field(default_factory=dict)


class PunctualityCalculator:
    """正点率计算器"""

    ON_TIME_THRESHOLD_SECONDS = 300

    def calculate(
        self,
        graph: TimetableGraph,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        by_type: bool = True,
        by_station: bool = True
    ) -> PunctualityStats:
        stats = PunctualityStats()
        delays_by_type: Dict[str, List[int]] = defaultdict(list)
        stops_by_station: Dict[str, List[TimetableStop]] = defaultdict(list)

        for tt in graph.timetables.values():
            in_range = True
            if start or end:
                for stop in tt.stops:
                    t = stop.scheduled_departure or stop.scheduled_arrival
                    if t:
                        if start and t < start:
                            in_range = False
                        if end and t > end:
                            in_range = False
                        break

            if not in_range:
                continue

            stats.total_trains += 1

            if tt.is_cancelled:
                stats.cancelled_trains += 1
                continue

            train_on_time = True
            train_max_delay = 0

            for stop in tt.stops:
                if stop.is_pass:
                    continue
                if not stop.scheduled_arrival and not stop.scheduled_departure:
                    continue

                stats.total_stops += 1
                delay = stop.departure_delay_seconds or stop.arrival_delay_seconds or 0

                if delay <= self.ON_TIME_THRESHOLD_SECONDS:
                    stats.on_time_stops += 1
                else:
                    stats.delayed_stops += 1
                    train_on_time = False

                if delay > 0:
                    stats.average_delay_seconds += delay
                    stats.max_delay_seconds = max(stats.max_delay_seconds, delay)
                    train_max_delay = max(train_max_delay, delay)
                    severity = DelaySeverity.NONE
                    if delay <= 300:
                        severity = DelaySeverity.MINOR
                    elif delay <= 600:
                        severity = DelaySeverity.MODERATE
                    elif delay <= 1800:
                        severity = DelaySeverity.SEVERE
                    else:
                        severity = DelaySeverity.EXTREME
                    stats.delay_distribution[severity.value] = stats.delay_distribution.get(severity.value, 0) + 1

                if by_station:
                    stops_by_station[stop.station_id].append(stop)

            if train_on_time:
                stats.on_time_trains += 1
            else:
                stats.delayed_trains += 1

            if by_type:
                delays_by_type[tt.train.train_type.value].append(train_max_delay)

        evaluated = stats.on_time_stops + stats.delayed_stops
        if evaluated > 0:
            stats.average_delay_seconds /= evaluated

        if by_type:
            for ttype, delays in delays_by_type.items():
                sub = PunctualityStats()
                sub.total_trains = len(delays)
                sub.on_time_trains = sum(1 for d in delays if d <= self.ON_TIME_THRESHOLD_SECONDS)
                sub.delayed_trains = sub.total_trains - sub.on_time_trains
                if delays:
                    sub.average_delay_seconds = sum(delays) / len(delays)
                    sub.max_delay_seconds = max(delays)
                stats.train_type_breakdown[ttype] = sub

        if by_station:
            for sid, sstops in stops_by_station.items():
                sub = PunctualityStats()
                sub.total_stops = len(sstops)
                sub.on_time_stops = sum(
                    1 for s in sstops
                    if (s.departure_delay_seconds or s.arrival_delay_seconds or 0) <= self.ON_TIME_THRESHOLD_SECONDS
                )
                sub.delayed_stops = sub.total_stops - sub.on_time_stops
                delays = [(s.departure_delay_seconds or s.arrival_delay_seconds or 0) for s in sstops]
                if delays:
                    sub.average_delay_seconds = sum(delays) / len(delays)
                    sub.max_delay_seconds = max(delays)
                stats.station_breakdown[sid] = sub

        return stats

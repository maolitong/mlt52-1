from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict

from app.domain.enums import TrackType, TrainType
from app.domain.train import TrainTimetable, TimetableGraph, TimetableStop
from app.domain.infrastructure import RailwayNetwork, Station, Track
from app.occupancy_engine.store import OccupancyStore
from app.occupancy_engine.engine import OccupancyEngine
from app.track_allocation.solver import TrackAllocator, TrackAssignment

from .punctuality import TrackUtilization, BottleneckSection


class TrackUtilizationCalculator:
    """股道利用率计算器"""

    def calculate(
        self,
        network: RailwayNetwork,
        graph: TimetableGraph,
        allocator: Optional[TrackAllocator] = None,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None
    ) -> List[TrackUtilization]:
        results: List[TrackUtilization] = []

        if not period_start or not period_end:
            all_times: List[datetime] = []
            for tt in graph.timetables.values():
                for stop in tt.stops:
                    if stop.scheduled_arrival:
                        all_times.append(stop.scheduled_arrival)
                    if stop.scheduled_departure:
                        all_times.append(stop.scheduled_departure)
            if all_times:
                period_start = period_start or min(all_times)
                period_end = period_end or max(all_times)
            else:
                period_start = period_start or datetime.now()
                period_end = period_end or (period_start + timedelta(hours=24))

        period_seconds = int((period_end - period_start).total_seconds())
        if period_seconds <= 0:
            return results

        for line in network.lines.values():
            for station in line.stations:
                for track in station.tracks:
                    util = TrackUtilization(
                        track_id=track.track_id,
                        track_name=track.track_name,
                        station_id=station.station_id,
                        station_name=station.station_name,
                        track_type=track.track_type.value
                    )

                    occupied_seconds = 0
                    occupancy_count = 0
                    train_types_set = set()

                    if allocator:
                        assignments = allocator.get_track_assignments(track.track_id)
                        for a in assignments:
                            overlap_start = max(a.start_time, period_start)
                            overlap_end = min(a.end_time, period_end)
                            if overlap_end > overlap_start:
                                occupied_seconds += int((overlap_end - overlap_start).total_seconds())
                                occupancy_count += 1
                    else:
                        for tt in graph.timetables.values():
                            if tt.is_cancelled:
                                continue
                            for stop in tt.stops:
                                if stop.is_pass:
                                    continue
                                if stop.station_id != station.station_id:
                                    continue
                                assigned = stop.assigned_track_id or stop.planned_track_id
                                if assigned != track.track_id:
                                    continue

                                t_start = stop.scheduled_arrival or stop.scheduled_departure
                                t_end = stop.scheduled_departure or stop.scheduled_arrival
                                if not t_start or not t_end:
                                    continue

                                overlap_start = max(t_start, period_start)
                                overlap_end = min(t_end, period_end)
                                if overlap_end > overlap_start:
                                    occupied_seconds += int((overlap_end - overlap_start).total_seconds())
                                    occupancy_count += 1
                                    train_types_set.add(tt.train.train_type.value)

                    util.total_occupied_seconds = occupied_seconds
                    util.total_available_seconds = period_seconds
                    util.occupancy_count = occupancy_count
                    util.train_types = list(train_types_set)
                    util.utilization_rate = min(1.0, occupied_seconds / period_seconds) if period_seconds > 0 else 0
                    util.peak_utilization_rate = self._calculate_peak_utilization(
                        track, station, graph, period_start, period_end, allocator
                    )

                    results.append(util)

        return results

    def _calculate_peak_utilization(
        self,
        track: Track,
        station: Station,
        graph: TimetableGraph,
        period_start: datetime,
        period_end: datetime,
        allocator: Optional[TrackAllocator]
    ) -> float:
        hour_windows = []
        cursor = period_start
        while cursor < period_end:
            hour_windows.append((cursor, cursor + timedelta(hours=1)))
            cursor += timedelta(hours=1)

        peak_rate = 0.0
        for w_start, w_end in hour_windows:
            occupied = 0
            if allocator:
                assignments = allocator.get_track_assignments(track.track_id)
                for a in assignments:
                    o_start = max(a.start_time, w_start)
                    o_end = min(a.end_time, w_end)
                    if o_end > o_start:
                        occupied += int((o_end - o_start).total_seconds())
            else:
                for tt in graph.timetables.values():
                    if tt.is_cancelled:
                        continue
                    for stop in tt.stops:
                        if stop.is_pass or stop.station_id != station.station_id:
                            continue
                        assigned = stop.assigned_track_id or stop.planned_track_id
                        if assigned != track.track_id:
                            continue
                        t_start = stop.scheduled_arrival or stop.scheduled_departure
                        t_end = stop.scheduled_departure or stop.scheduled_arrival
                        if not t_start or not t_end:
                            continue
                        o_start = max(t_start, w_start)
                        o_end = min(t_end, w_end)
                        if o_end > o_start:
                            occupied += int((o_end - o_start).total_seconds())

            window_seconds = 3600
            rate = min(1.0, occupied / window_seconds)
            peak_rate = max(peak_rate, rate)

        return peak_rate

    def get_high_utilization_tracks(
        self,
        utilizations: List[TrackUtilization],
        threshold: float = 0.85
    ) -> List[TrackUtilization]:
        return sorted(
            [u for u in utilizations if u.utilization_rate >= threshold],
            key=lambda u: u.utilization_rate,
            reverse=True
        )


class BottleneckDetector:
    """瓶颈区段检测器"""

    def detect(
        self,
        network: RailwayNetwork,
        graph: TimetableGraph,
        punctuality_stats,
        track_utils: List[TrackUtilization],
        occupancy_engine: Optional[OccupancyEngine] = None
    ) -> List[BottleneckSection]:
        bottlenecks: List[BottleneckSection] = []

        station_delays: Dict[str, List[int]] = defaultdict(list)
        station_train_counts: Dict[str, int] = defaultdict(int)

        for tt in graph.timetables.values():
            if tt.is_cancelled:
                continue
            for stop in tt.stops:
                if stop.is_pass:
                    continue
                delay = stop.departure_delay_seconds or stop.arrival_delay_seconds or 0
                if delay > 0:
                    station_delays[stop.station_id].append(delay)
                station_train_counts[stop.station_id] += 1

        for line in network.lines.values():
            for station in line.stations:
                delays = station_delays.get(station.station_id, [])
                avg_delay = sum(delays) / len(delays) if delays else 0
                train_count = station_train_counts.get(station.station_id, 0)

                station_track_utils = [u for u in track_utils if u.station_id == station.station_id]
                max_util = max([u.utilization_rate for u in station_track_utils], default=0)
                conflict_count = len(delays)

                if train_count >= 5 and (max_util >= 0.8 or avg_delay >= 300 or conflict_count >= 3):
                    if avg_delay >= 1800 or max_util >= 0.95:
                        severity = "critical"
                    elif avg_delay >= 600 or max_util >= 0.85:
                        severity = "high"
                    elif avg_delay >= 300 or max_util >= 0.7:
                        severity = "medium"
                    else:
                        severity = "low"

                    suggestions = []
                    if max_util >= 0.85:
                        suggestions.append("增加股道或优化股道分配")
                    if avg_delay >= 600:
                        suggestions.append("优化运行图，疏解列车密度")
                    if conflict_count >= 5:
                        suggestions.append("调整会让/越行方案")
                    if not suggestions:
                        suggestions.append("持续监控")

                    bottlenecks.append(BottleneckSection(
                        section_id=f"bottleneck_{station.station_id}",
                        section_name=station.station_name,
                        line_id=line.line_id,
                        utilization_rate=round(max_util, 3),
                        average_delay_seconds=round(avg_delay, 1),
                        conflict_count=conflict_count,
                        train_count=train_count,
                        severity=severity,
                        suggestion="；".join(suggestions)
                    ))

        bottlenecks.sort(key=lambda b: (
            {"critical": 0, "high": 1, "medium": 2, "low": 3}[b.severity],
            -b.utilization_rate
        ))
        return bottlenecks

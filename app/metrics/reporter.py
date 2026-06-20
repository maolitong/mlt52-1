from __future__ import annotations
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from dataclasses import dataclass, field, asdict
from collections import defaultdict

from app.domain.infrastructure import RailwayNetwork
from app.domain.train import TimetableGraph
from app.occupancy_engine.engine import OccupancyEngine
from app.track_allocation.solver import TrackAllocator

from .punctuality import (
    PunctualityStats, PunctualityCalculator, MetricsReport
)
from .utilization import TrackUtilizationCalculator, BottleneckDetector


class MetricsReporter:
    """综合指标报表生成器"""

    def __init__(self, network: RailwayNetwork):
        self.network = network
        self.punctuality_calc = PunctualityCalculator()
        self.utilization_calc = TrackUtilizationCalculator()
        self.bottleneck_detector = BottleneckDetector()

    def generate_report(
        self,
        graph: TimetableGraph,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
        occupancy_engine: Optional[OccupancyEngine] = None,
        track_allocator: Optional[TrackAllocator] = None
    ) -> MetricsReport:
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

        period_minutes = int((period_end - period_start).total_seconds() / 60)

        punctuality = self.punctuality_calc.calculate(
            graph, period_start, period_end
        )

        track_utils = self.utilization_calc.calculate(
            self.network, graph, track_allocator, period_start, period_end
        )

        bottlenecks = self.bottleneck_detector.detect(
            self.network, graph, punctuality, track_utils, occupancy_engine
        )

        summary = self._build_summary(
            punctuality, track_utils, bottlenecks, period_minutes
        )

        return MetricsReport(
            period_start=period_start,
            period_end=period_end,
            period_minutes=period_minutes,
            punctuality=punctuality,
            track_utilizations=track_utils,
            bottlenecks=bottlenecks,
            summary=summary
        )

    def _build_summary(
        self,
        punctuality: PunctualityStats,
        track_utils,
        bottlenecks,
        period_minutes: int
    ) -> Dict[str, Any]:
        high_util_count = sum(1 for u in track_utils if u.is_high_utilization)
        critical_bottlenecks = [b for b in bottlenecks if b.severity == "critical"]
        high_bottlenecks = [b for b in bottlenecks if b.severity == "high"]

        overall_score = 100
        overall_score -= min(30, (1 - punctuality.train_on_time_rate) * 100 * 0.5)
        overall_score -= min(30, high_util_count * 2)
        overall_score -= min(40, len(critical_bottlenecks) * 10 + len(high_bottlenecks) * 5)
        overall_score = max(0, min(100, int(overall_score)))

        grade = "S" if overall_score >= 90 else \
                "A" if overall_score >= 80 else \
                "B" if overall_score >= 70 else \
                "C" if overall_score >= 60 else "D"

        return {
            "overall_score": overall_score,
            "overall_grade": grade,
            "total_trains": punctuality.total_trains,
            "total_stops": punctuality.total_stops,
            "cancelled_trains": punctuality.cancelled_trains,
            "train_on_time_rate": round(punctuality.train_on_time_rate * 100, 2),
            "stop_on_time_rate": round(punctuality.stop_on_time_rate * 100, 2),
            "average_delay_minutes": round(punctuality.average_delay_seconds / 60, 1),
            "max_delay_minutes": round(punctuality.max_delay_seconds / 60, 1),
            "tracks_analyzed": len(track_utils),
            "high_utilization_tracks": high_util_count,
            "total_bottlenecks": len(bottlenecks),
            "critical_bottlenecks": len(critical_bottlenecks),
            "high_bottlenecks": len(high_bottlenecks),
            "period_minutes": period_minutes,
            "recommendations": self._generate_recommendations(
                punctuality, high_util_count, bottlenecks
            )
        }

    def _generate_recommendations(
        self,
        punctuality: PunctualityStats,
        high_util_count: int,
        bottlenecks
    ) -> List[str]:
        recs: List[str] = []

        if punctuality.train_on_time_rate < 0.9:
            recs.append("正点率低于90%，建议优化运行图减少冲突点")

        if punctuality.average_delay_seconds > 300:
            recs.append("平均晚点超过5分钟，需排查系统性晚点原因")

        if high_util_count >= 3:
            recs.append(f"有{high_util_count}条股道利用率超过85%，建议增加通过能力")

        critical = [b for b in bottlenecks if b.severity == "critical"]
        if critical:
            recs.append(f"存在{len(critical)}个严重瓶颈区段，需立即采取疏解措施")

        if punctuality.cancelled_trains > punctuality.total_trains * 0.05:
            recs.append("停运率超过5%，建议评估运力需求与设备可靠性")

        if not recs:
            recs.append("运行指标良好，建议持续监控保持")

        return recs

    def export_report_dict(self, report: MetricsReport) -> Dict[str, Any]:
        def track_to_dict(u):
            return {
                "track_id": u.track_id,
                "track_name": u.track_name,
                "station_id": u.station_id,
                "station_name": u.station_name,
                "track_type": u.track_type,
                "utilization_rate": round(u.utilization_rate, 3),
                "peak_utilization_rate": round(u.peak_utilization_rate, 3),
                "occupancy_count": u.occupancy_count,
                "occupied_minutes": round(u.total_occupied_seconds / 60, 1),
                "train_types": u.train_types
            }

        def bottleneck_to_dict(b):
            return {
                "section_id": b.section_id,
                "section_name": b.section_name,
                "line_id": b.line_id,
                "utilization_rate": b.utilization_rate,
                "average_delay_minutes": round(b.average_delay_seconds / 60, 1),
                "conflict_count": b.conflict_count,
                "train_count": b.train_count,
                "severity": b.severity,
                "suggestion": b.suggestion
            }

        return {
            "period": {
                "start": report.period_start.isoformat(),
                "end": report.period_end.isoformat(),
                "minutes": report.period_minutes
            },
            "summary": report.summary,
            "punctuality": {
                "total_trains": report.punctuality.total_trains,
                "on_time_trains": report.punctuality.on_time_trains,
                "delayed_trains": report.punctuality.delayed_trains,
                "cancelled_trains": report.punctuality.cancelled_trains,
                "train_on_time_rate": round(report.punctuality.train_on_time_rate * 100, 2),
                "stop_on_time_rate": round(report.punctuality.stop_on_time_rate * 100, 2),
                "average_delay_minutes": round(report.punctuality.average_delay_seconds / 60, 1),
                "max_delay_minutes": round(report.punctuality.max_delay_seconds / 60, 1),
                "delay_distribution": report.punctuality.delay_distribution
            },
            "track_utilizations": [track_to_dict(u) for u in report.track_utilizations],
            "bottlenecks": [bottleneck_to_dict(b) for b in report.bottlenecks]
        }

from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Depends, Query

from .demo_routes import get_network, get_metrics_reporter, get_occupancy_engine, get_track_allocator
from .graph_routes import get_graph

router = APIRouter(prefix="/api/metrics", tags=["指标报表"])


@router.get("/report")
def generate_metrics_report(
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None
):
    """生成综合指标报表"""
    reporter = get_metrics_reporter()
    graph = get_graph()
    occ_engine = get_occupancy_engine()
    allocator = get_track_allocator()

    report = reporter.generate_report(
        graph, start_time, end_time, occ_engine, allocator
    )

    return reporter.export_report_dict(report)


@router.get("/punctuality")
def get_punctuality_stats(
    by_type: bool = True,
    by_station: bool = True
):
    """获取正点率统计"""
    reporter = get_metrics_reporter()
    graph = get_graph()

    from app.metrics.punctuality import PunctualityCalculator
    calc = PunctualityCalculator()
    stats = calc.calculate(graph, by_type=by_type, by_station=by_station)

    return {
        "overview": {
            "total_trains": stats.total_trains,
            "on_time_trains": stats.on_time_trains,
            "delayed_trains": stats.delayed_trains,
            "cancelled_trains": stats.cancelled_trains,
            "train_on_time_rate": round(stats.train_on_time_rate * 100, 2),
            "total_stops": stats.total_stops,
            "on_time_stops": stats.on_time_stops,
            "delayed_stops": stats.delayed_stops,
            "stop_on_time_rate": round(stats.stop_on_time_rate * 100, 2),
            "average_delay_minutes": round(stats.average_delay_seconds / 60, 1),
            "max_delay_minutes": round(stats.max_delay_seconds / 60, 1),
            "delay_distribution": stats.delay_distribution
        },
        "by_train_type": {
            ttype: {
                "total_trains": sub.total_trains,
                "on_time_rate": round(sub.train_on_time_rate * 100, 2),
                "average_delay_minutes": round(sub.average_delay_seconds / 60, 1),
                "max_delay_minutes": round(sub.max_delay_seconds / 60, 1)
            }
            for ttype, sub in stats.train_type_breakdown.items()
        },
        "by_station": {
            sid: {
                "total_stops": sub.total_stops,
                "on_time_rate": round(sub.stop_on_time_rate * 100, 2),
                "average_delay_minutes": round(sub.average_delay_seconds / 60, 1),
                "max_delay_minutes": round(sub.max_delay_seconds / 60, 1)
            }
            for sid, sub in stats.station_breakdown.items()
        }
    }


@router.get("/track-utilization")
def get_track_utilization(
    station_id: Optional[str] = None,
    min_utilization: float = 0.0
):
    """获取股道利用率"""
    network = get_network()
    graph = get_graph()
    allocator = get_track_allocator()

    from app.metrics.utilization import TrackUtilizationCalculator
    calc = TrackUtilizationCalculator()
    utils = calc.calculate(network, graph, allocator)

    if station_id:
        utils = [u for u in utils if u.station_id == station_id]
    utils = [u for u in utils if u.utilization_rate >= min_utilization]

    utils.sort(key=lambda u: u.utilization_rate, reverse=True)

    return {
        "total_tracks": len(utils),
        "high_utilization_count": sum(1 for u in utils if u.is_high_utilization),
        "average_utilization": round(sum(u.utilization_rate for u in utils) / max(1, len(utils)) * 100, 2),
        "tracks": [
            {
                "track_id": u.track_id,
                "track_name": u.track_name,
                "station_id": u.station_id,
                "station_name": u.station_name,
                "track_type": u.track_type,
                "utilization_rate": round(u.utilization_rate * 100, 2),
                "peak_utilization_rate": round(u.peak_utilization_rate * 100, 2),
                "occupied_minutes": round(u.total_occupied_seconds / 60, 1),
                "occupancy_count": u.occupancy_count,
                "is_high_utilization": u.is_high_utilization,
                "train_types": u.train_types
            }
            for u in utils
        ]
    }


@router.get("/bottlenecks")
def get_bottlenecks(
    min_severity: Optional[str] = None
):
    """获取瓶颈区段分析"""
    network = get_network()
    graph = get_graph()
    reporter = get_metrics_reporter()
    occ_engine = get_occupancy_engine()
    allocator = get_track_allocator()

    report = reporter.generate_report(graph, None, None, occ_engine, allocator)

    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    bottlenecks = report.bottlenecks
    if min_severity and min_severity in severity_order:
        min_level = severity_order[min_severity]
        bottlenecks = [b for b in bottlenecks if severity_order.get(b.severity, 3) <= min_level]

    return {
        "total_bottlenecks": len(bottlenecks),
        "by_severity": {
            "critical": sum(1 for b in bottlenecks if b.severity == "critical"),
            "high": sum(1 for b in bottlenecks if b.severity == "high"),
            "medium": sum(1 for b in bottlenecks if b.severity == "medium"),
            "low": sum(1 for b in bottlenecks if b.severity == "low")
        },
        "bottlenecks": [
            {
                "section_id": b.section_id,
                "section_name": b.section_name,
                "line_id": b.line_id,
                "utilization_rate": round(b.utilization_rate * 100, 2),
                "average_delay_minutes": round(b.average_delay_seconds / 60, 1),
                "conflict_count": b.conflict_count,
                "train_count": b.train_count,
                "severity": b.severity,
                "suggestion": b.suggestion
            }
            for b in bottlenecks
        ]
    }


@router.get("/summary")
def get_summary_dashboard():
    """获取运行指标总览"""
    reporter = get_metrics_reporter()
    graph = get_graph()
    occ_engine = get_occupancy_engine()
    allocator = get_track_allocator()

    report = reporter.generate_report(graph, None, None, occ_engine, allocator)
    s = report.summary

    return {
        "overall": {
            "score": s["overall_score"],
            "grade": s["overall_grade"],
            "period_hours": round(s["period_minutes"] / 60, 1)
        },
        "punctuality": {
            "total_trains": s["total_trains"],
            "cancelled_trains": s["cancelled_trains"],
            "train_on_time_rate": s["train_on_time_rate"],
            "stop_on_time_rate": s["stop_on_time_rate"],
            "average_delay_minutes": s["average_delay_minutes"],
            "max_delay_minutes": s["max_delay_minutes"]
        },
        "capacity": {
            "tracks_analyzed": s["tracks_analyzed"],
            "high_utilization_tracks": s["high_utilization_tracks"],
            "total_bottlenecks": s["total_bottlenecks"],
            "critical_bottlenecks": s["critical_bottlenecks"]
        },
        "recommendations": s["recommendations"]
    }

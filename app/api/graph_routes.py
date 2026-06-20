from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Depends, Query, Body
from pydantic import BaseModel, Field

from app.domain.train import TimetableGraph, TrainTimetable
from app.domain.rules import ScheduleConflict
from app.occupancy_engine.engine import OccupancyEngine, OccupancyCheckResult
from app.track_allocation.solver import TrackAllocator, AllocationResult

from .demo_routes import (
    get_network, get_occupancy_engine, get_track_allocator
)

router = APIRouter(prefix="/api/graph", tags=["运行图管理"])

_graph: Optional[TimetableGraph] = None


def get_graph() -> TimetableGraph:
    global _graph
    if not _graph:
        from app.sample_data import create_demo_trains, create_demo_timetable
        network = get_network()
        trains = create_demo_trains()
        base_time = datetime(2024, 6, 20, 6, 0, 0)
        _graph = create_demo_timetable(base_time, trains, network)
    return _graph


@router.get("")
def list_timetables():
    """列出所有运行图时刻表"""
    graph = get_graph()
    result = []
    for tt_id, tt in graph.timetables.items():
        stops_summary = [
            {
                "station_id": s.station_id,
                "station_name": s.station_name,
                "sequence": s.sequence,
                "scheduled_arrival": s.scheduled_arrival.isoformat() if s.scheduled_arrival else None,
                "scheduled_departure": s.scheduled_departure.isoformat() if s.scheduled_departure else None,
                "assigned_track_id": s.assigned_track_id,
                "is_pass": s.is_pass,
                "delay_minutes": round((s.departure_delay_seconds or s.arrival_delay_seconds or 0) / 60, 1)
            }
            for s in sorted(tt.stops, key=lambda x: x.sequence)
        ]
        result.append({
            "timetable_id": tt.timetable_id,
            "train_number": tt.train.train_number,
            "train_type": tt.train.train_type.value,
            "line_id": tt.line_id,
            "is_cancelled": tt.is_cancelled,
            "is_extra": tt.is_extra_train,
            "priority": tt.train.priority,
            "total_delay_minutes": round(tt.total_delay_seconds / 60, 1),
            "on_time_rate": round((tt.on_time_rate or 0) * 100, 2),
            "stops": stops_summary
        })
    return {"graph_id": graph.graph_id, "timetables": result}


@router.get("/{timetable_id}")
def get_timetable_detail(timetable_id: str):
    """获取单个时刻表详情"""
    graph = get_graph()
    tt = graph.timetables.get(timetable_id)
    if not tt:
        raise HTTPException(status_code=404, detail=f"时刻表{timetable_id}不存在")

    return {
        "timetable_id": tt.timetable_id,
        "train": {
            "train_id": tt.train.train_id,
            "train_number": tt.train.train_number,
            "train_type": tt.train.train_type.value,
            "is_emu": tt.train.is_emu,
            "emu_id": tt.train.emu_id,
            "max_speed": tt.train.max_speed,
            "length_m": tt.train.length_m
        },
        "line_id": tt.line_id,
        "original_routes": tt.original_route_line_ids,
        "diverted_routes": tt.diverted_route_line_ids,
        "stops": [
            {
                "station_id": s.station_id,
                "station_name": s.station_name,
                "sequence": s.sequence,
                "scheduled_arrival": s.scheduled_arrival.isoformat() if s.scheduled_arrival else None,
                "scheduled_departure": s.scheduled_departure.isoformat() if s.scheduled_departure else None,
                "actual_arrival": s.actual_arrival.isoformat() if s.actual_arrival else None,
                "actual_departure": s.actual_departure.isoformat() if s.actual_departure else None,
                "planned_track_id": s.planned_track_id,
                "assigned_track_id": s.assigned_track_id,
                "is_origin": s.is_origin,
                "is_destination": s.is_destination,
                "is_pass": s.is_pass,
                "delay_severity": s.delay_severity.value,
                "is_on_time": s.is_on_time,
                "has_shunting": s.has_shunting
            }
            for s in sorted(tt.stops, key=lambda x: x.sequence)
        ],
        "is_valid": tt.is_valid,
        "is_cancelled": tt.is_cancelled
    }


@router.post("/validate")
def validate_graph():
    """校验运行图完整性"""
    graph = get_graph()
    from app.domain.services import GraphValidator
    network = get_network()
    validator = GraphValidator(network)
    conflicts = validator.validate_graph(graph)

    return {
        "total_timetables": len(graph.timetables),
        "valid_timetables": sum(1 for tt in graph.timetables.values() if tt.is_valid and not tt.is_cancelled),
        "conflicts_count": len(conflicts),
        "conflicts": [
            {
                "conflict_id": c.conflict_id,
                "type": c.conflict_type,
                "severity": c.severity,
                "timetable_1": c.timetable_id_1,
                "timetable_2": c.timetable_id_2,
                "station": c.station_id,
                "description": c.description,
                "is_resolved": c.is_resolved
            }
            for c in conflicts
        ]
    }


@router.post("/occupancy/check")
def check_occupancy():
    """执行占线检查"""
    graph = get_graph()
    engine = get_occupancy_engine()
    result = engine.load_graph(graph)

    return {
        "is_safe": result.is_safe,
        "block_conflicts_count": len(result.block_conflicts),
        "route_conflicts_count": len(result.route_conflicts),
        "maintenance_conflicts_count": len(result.maintenance_conflicts),
        "total_occupancies": len(result.all_occupancies),
        "block_conflicts": [
            {"conflict_id": c.conflict_id, "section": c.section_id,
             "trains": [c.timetable_id_1, c.timetable_id_2], "description": c.description}
            for c in result.block_conflicts[:10]
        ],
        "route_conflicts": [
            {"conflict_id": c.conflict_id, "station": c.station_id,
             "trains": [c.timetable_id_1, c.timetable_id_2], "description": c.description}
            for c in result.route_conflicts[:10]
        ]
    }


@router.post("/track/allocate")
def allocate_tracks():
    """执行股道分配"""
    graph = get_graph()
    allocator = get_track_allocator()
    result = allocator.allocate_graph(graph)

    return {
        "is_success": result.is_success,
        "total_assignments": len(result.assignments),
        "unresolved_count": len(result.unresolved),
        "conflicts_count": len(result.conflicts),
        "assignments": [
            {
                "train_number": a.train_number,
                "station": a.station_name,
                "track": a.track_name,
                "start": a.start_time.isoformat(),
                "end": a.end_time.isoformat(),
                "score": a.score,
                "reasons": a.reasons
            }
            for a in result.assignments[:20]
        ],
        "unresolved": [
            {"timetable_id": u[0], "station_id": u[1], "station_name": u[2]}
            for u in result.unresolved
        ]
    }


@router.get("/station/{station_id}/schedule")
def get_station_schedule(
    station_id: str,
    start_time: Optional[str] = Query(None),
    end_time: Optional[str] = Query(None)
):
    """获取车站到发时刻表"""
    graph = get_graph()
    events = []

    for tt_id, tt in graph.timetables.items():
        if tt.is_cancelled:
            continue
        stop = tt.get_stop(station_id)
        if not stop:
            continue

        if stop.scheduled_arrival:
            events.append({
                "time": stop.scheduled_arrival.isoformat(),
                "type": "arrival",
                "train_number": tt.train.train_number,
                "delay_seconds": stop.arrival_delay_seconds or 0,
                "track_id": stop.assigned_track_id or stop.planned_track_id
            })
        if stop.scheduled_departure:
            events.append({
                "time": stop.scheduled_departure.isoformat(),
                "type": "departure",
                "train_number": tt.train.train_number,
                "delay_seconds": stop.departure_delay_seconds or 0,
                "track_id": stop.assigned_track_id or stop.planned_track_id
            })

    events.sort(key=lambda x: x["time"])
    return {"station_id": station_id, "events_count": len(events), "events": events}

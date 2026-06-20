from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel

from app.domain.infrastructure import RailwayNetwork, RailwayLine, Station
from app.occupancy_engine.engine import OccupancyEngine
from app.track_allocation.solver import TrackAllocator
from app.adjustment.handler import EventProcessor
from app.maintenance.scheduler import MaintenanceScheduler
from app.maintenance.reroute import ReroutePlanner
from app.metrics.reporter import MetricsReporter
from app.sample_data import create_demo_network, create_demo_trains, create_demo_timetable

router = APIRouter(prefix="/api/demo", tags=["演示数据"])


class DemoDataResponse(BaseModel):
    network: Dict[str, Any]
    trains: List[Dict[str, Any]]
    graph: Dict[str, Any]


_network: Optional[RailwayNetwork] = None
_occupancy_engine: Optional[OccupancyEngine] = None
_track_allocator: Optional[TrackAllocator] = None
_event_processor: Optional[EventProcessor] = None
_maintenance_scheduler: Optional[MaintenanceScheduler] = None
_reroute_planner: Optional[ReroutePlanner] = None
_metrics_reporter: Optional[MetricsReporter] = None


def get_network() -> RailwayNetwork:
    global _network
    if not _network:
        _network = create_demo_network()
    return _network


def get_occupancy_engine() -> OccupancyEngine:
    global _occupancy_engine
    if not _occupancy_engine:
        _occupancy_engine = OccupancyEngine(get_network())
    return _occupancy_engine


def get_track_allocator() -> TrackAllocator:
    global _track_allocator
    if not _track_allocator:
        _track_allocator = TrackAllocator(get_network())
    return _track_allocator


def get_event_processor() -> EventProcessor:
    global _event_processor
    if not _event_processor:
        _event_processor = EventProcessor(get_network(), get_occupancy_engine(), get_track_allocator())
    return _event_processor


def get_maintenance_scheduler() -> MaintenanceScheduler:
    global _maintenance_scheduler
    if not _maintenance_scheduler:
        _maintenance_scheduler = MaintenanceScheduler(get_network())
    return _maintenance_scheduler


def get_reroute_planner() -> ReroutePlanner:
    global _reroute_planner
    if not _reroute_planner:
        _reroute_planner = ReroutePlanner(get_network())
    return _reroute_planner


def get_metrics_reporter() -> MetricsReporter:
    global _metrics_reporter
    if not _metrics_reporter:
        _metrics_reporter = MetricsReporter(get_network())
    return _metrics_reporter


@router.post("/init", response_model=Dict[str, Any])
def init_demo_data():
    """初始化演示数据"""
    global _network, _occupancy_engine, _track_allocator, _event_processor
    global _maintenance_scheduler, _reroute_planner, _metrics_reporter

    _network = create_demo_network()
    trains = create_demo_trains()
    base_time = datetime(2024, 6, 20, 6, 0, 0)
    graph = create_demo_timetable(base_time, trains, _network)

    _occupancy_engine = OccupancyEngine(_network)
    occ_result = _occupancy_engine.load_graph(graph)

    _track_allocator = TrackAllocator(_network)
    alloc_result = _track_allocator.allocate_graph(graph)

    _event_processor = EventProcessor(_network, _occupancy_engine, _track_allocator)
    _maintenance_scheduler = MaintenanceScheduler(_network)
    _reroute_planner = ReroutePlanner(_network)
    _metrics_reporter = MetricsReporter(_network)

    return {
        "status": "success",
        "message": "演示数据初始化完成",
        "network": {
            "lines": len(_network.lines),
            "stations": len(_network.all_stations()),
            "tracks": sum(len(s.tracks) for s in _network.all_stations())
        },
        "graph": {
            "timetables": len(graph.timetables),
            "total_trains": len(trains)
        },
        "occupancy_check": {
            "is_safe": occ_result.is_safe,
            "block_conflicts": len(occ_result.block_conflicts),
            "route_conflicts": len(occ_result.route_conflicts)
        },
        "track_allocation": {
            "is_success": alloc_result.is_success,
            "assignments": len(alloc_result.assignments),
            "unresolved": len(alloc_result.unresolved)
        }
    }


@router.get("/network/summary")
def get_network_summary():
    """获取路网概览"""
    network = get_network()
    return {
        "network_id": network.network_id,
        "lines": [
            {
                "line_id": line.line_id,
                "line_name": line.line_name,
                "stations": [
                    {"station_id": s.station_id, "station_name": s.station_name, "mileage": s.mileage}
                    for s in line.get_stations_sorted()
                ],
                "total_length_km": line.total_length_km,
                "max_speed": line.max_speed,
                "tracks_count": sum(len(s.tracks) for s in line.stations)
            }
            for line in network.lines.values()
        ]
    }


@router.get("/stations/{station_id}")
def get_station_detail(station_id: str):
    """获取车站详情"""
    network = get_network()
    station = network.get_station(station_id)
    if not station:
        raise HTTPException(status_code=404, detail=f"车站{station_id}不存在")

    return {
        "station_id": station.station_id,
        "station_name": station.station_name,
        "mileage": station.mileage,
        "is_major": station.is_major_station,
        "is_junction": station.is_junction,
        "tracks": [
            {
                "track_id": t.track_id,
                "track_name": t.track_name,
                "track_type": t.track_type.value,
                "direction": t.direction.value,
                "effective_length_m": t.effective_length_m,
                "can_emu_connect": t.can_emu_connect,
                "is_active": t.is_active
            }
            for t in station.tracks
        ],
        "signal_sections_count": len(station.signal_sections)
    }

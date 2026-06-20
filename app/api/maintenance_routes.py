from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Depends, Query, Body
from pydantic import BaseModel, Field

from app.maintenance.models import (
    MaintenanceWindow, MaintenanceConflict, RerouteOption,
    MaintenanceType, MaintenanceScope, MaintenanceStatus
)
from .demo_routes import get_network, get_maintenance_scheduler, get_reroute_planner
from .graph_routes import get_graph

router = APIRouter(prefix="/api/maintenance", tags=["施工天窗"])


class CreateWindowRequest(BaseModel):
    window_name: str
    maintenance_type: MaintenanceType
    scope: MaintenanceScope
    line_id: str
    resource_type: str
    resource_ids: List[str]
    start_time: datetime
    end_time: datetime
    buffer_before_minutes: int = 30
    buffer_after_minutes: int = 30
    speed_restriction: Optional[int] = None
    work_content: str = ""


@router.post("/windows")
def create_maintenance_window(req: CreateWindowRequest):
    """创建施工天窗"""
    scheduler = get_maintenance_scheduler()

    window = MaintenanceWindow(
        window_id=f"mw_{datetime.now().strftime('%Y%m%d%H%M%S')}",
        window_name=req.window_name,
        maintenance_type=req.maintenance_type,
        scope=req.scope,
        line_id=req.line_id,
        resource_type=req.resource_type,
        resource_ids=req.resource_ids,
        start_time=req.start_time,
        end_time=req.end_time,
        buffer_before_minutes=req.buffer_before_minutes,
        buffer_after_minutes=req.buffer_after_minutes,
        status=MaintenanceStatus.PLANNED,
        speed_restriction=req.speed_restriction,
        work_content=req.work_content
    )

    conflicts = scheduler.add_window(window)

    return {
        "window_id": window.window_id,
        "status": "created" if not conflicts else "conflict",
        "duration_minutes": window.duration_minutes,
        "effective_start": window.effective_start.isoformat(),
        "effective_end": window.effective_end.isoformat(),
        "conflicts_count": len(conflicts),
        "conflicts": [
            {"conflict_id": c.conflict_id, "resource_id": c.resource_id,
             "conflicting_with": c.conflicting_object_id, "description": c.description}
            for c in conflicts
        ]
    }


@router.get("/windows")
def list_maintenance_windows(
    line_id: Optional[str] = None,
    status: Optional[MaintenanceStatus] = None,
    include_past: bool = False
):
    """查询施工天窗列表"""
    scheduler = get_maintenance_scheduler()

    start = None if include_past else datetime.now() - timedelta(days=1)
    windows = scheduler.get_windows(line_id=line_id, status=status, start=start)

    return {
        "total": len(windows),
        "windows": [
            {
                "window_id": w.window_id,
                "window_name": w.window_name,
                "maintenance_type": w.maintenance_type.value,
                "scope": w.scope.value,
                "line_id": w.line_id,
                "resource_type": w.resource_type,
                "resource_ids": w.resource_ids,
                "start_time": w.start_time.isoformat(),
                "end_time": w.end_time.isoformat(),
                "duration_minutes": w.duration_minutes,
                "effective_start": w.effective_start.isoformat(),
                "effective_end": w.effective_end.isoformat(),
                "status": w.status.value,
                "is_full_blockade": w.is_full_blockade,
                "speed_restriction": w.speed_restriction
            }
            for w in windows
        ]
    }


@router.get("/windows/{window_id}")
def get_window_detail(window_id: str):
    """获取天窗详情"""
    scheduler = get_maintenance_scheduler()
    window = scheduler.get_window(window_id)
    if not window:
        raise HTTPException(status_code=404, detail=f"天窗{window_id}不存在")

    return {
        "window_id": window.window_id,
        "window_name": window.window_name,
        "maintenance_type": window.maintenance_type.value,
        "scope": window.scope.value,
        "line_id": window.line_id,
        "resource_type": window.resource_type,
        "resource_ids": window.resource_ids,
        "start_time": window.start_time.isoformat(),
        "end_time": window.end_time.isoformat(),
        "buffer_before_minutes": window.buffer_before_minutes,
        "buffer_after_minutes": window.buffer_after_minutes,
        "effective_duration_minutes": window.effective_duration_minutes,
        "status": window.status.value,
        "is_full_blockade": window.is_full_blockade,
        "speed_restriction": window.speed_restriction,
        "work_content": window.work_content,
        "notes": window.notes
    }


@router.patch("/windows/{window_id}/status")
def update_window_status(window_id: str, status: MaintenanceStatus):
    """更新天窗状态"""
    scheduler = get_maintenance_scheduler()
    success = scheduler.update_window_status(window_id, status)
    if not success:
        raise HTTPException(status_code=404, detail=f"天窗{window_id}不存在")
    return {"window_id": window_id, "status": status.value}


@router.delete("/windows/{window_id}")
def delete_window(window_id: str):
    """删除施工天窗"""
    scheduler = get_maintenance_scheduler()
    success = scheduler.remove_window(window_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"天窗{window_id}不存在")
    return {"window_id": window_id, "status": "deleted"}


@router.get("/available-windows")
def find_available_windows(
    line_id: str,
    resource_id: str,
    search_start: datetime = Query(..., description="搜索开始时间"),
    search_end: datetime = Query(..., description="搜索结束时间"),
    min_duration_minutes: int = 60
):
    """查找可用施工天窗时段"""
    scheduler = get_maintenance_scheduler()
    graph = get_graph()

    available = scheduler.find_available_windows(
        line_id, resource_id, graph, search_start, search_end, min_duration_minutes
    )

    return {
        "line_id": line_id,
        "resource_id": resource_id,
        "search_period": {
            "start": search_start.isoformat(),
            "end": search_end.isoformat()
        },
        "min_duration_minutes": min_duration_minutes,
        "available_windows": [
            {
                "start": s.isoformat(),
                "end": e.isoformat(),
                "duration_minutes": int((e - s).total_seconds() / 60)
            }
            for s, e in available
        ]
    }


@router.get("/conflicts/{timetable_id}")
def check_maintenance_conflicts(timetable_id: str):
    """检查指定列车与施工天窗的冲突"""
    scheduler = get_maintenance_scheduler()
    graph = get_graph()

    tt = graph.timetables.get(timetable_id)
    if not tt:
        raise HTTPException(status_code=404, detail=f"时刻表{timetable_id}不存在")

    conflicts = scheduler.check_train_conflicts(tt)

    return {
        "timetable_id": timetable_id,
        "train_number": tt.train.train_number,
        "conflicts_count": len(conflicts),
        "conflicts": [
            {
                "conflict_id": c.conflict_id,
                "window_id": c.window_id,
                "resource_id": c.resource_id,
                "severity": c.severity,
                "conflict_start": c.conflict_start.isoformat(),
                "conflict_end": c.conflict_end.isoformat(),
                "description": c.description
            }
            for c in conflicts
        ]
    }


@router.get("/reroute-options/{timetable_id}")
def get_reroute_options(timetable_id: str):
    """获取列车绕行方案"""
    graph = get_graph()
    planner = get_reroute_planner()
    scheduler = get_maintenance_scheduler()

    tt = graph.timetables.get(timetable_id)
    if not tt:
        raise HTTPException(status_code=404, detail=f"时刻表{timetable_id}不存在")

    all_windows = scheduler.get_windows(line_id=tt.line_id)
    options = planner.generate_reroute_options(tt, all_windows)

    return {
        "timetable_id": timetable_id,
        "train_number": tt.train.train_number,
        "original_line": tt.line_id,
        "options_count": len(options),
        "options": [
            {
                "option_id": o.option_id,
                "reroute_lines": o.reroute_line_ids,
                "diversion_station": o.diversion_station_id,
                "return_station": o.return_station_id,
                "extra_distance_km": o.extra_distance_km,
                "extra_time_minutes": o.extra_time_minutes,
                "additional_stops": o.additional_stops,
                "removed_stops": o.removed_stops,
                "is_available": o.is_available,
                "description": o.description,
                "impact_evaluation": planner.evaluate_reroute_impact(o, graph)
            }
            for o in options
        ]
    }

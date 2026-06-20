from __future__ import annotations
from typing import List, Dict, Any, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, Depends, Query, Body
from pydantic import BaseModel, Field

from app.adjustment.events import (
    DelayReportEvent, AddTrainEvent, CancelTrainEvent, RerouteEvent,
    AdjustmentEventType
)

from .demo_routes import get_network, get_event_processor, get_occupancy_engine, get_track_allocator
from .graph_routes import get_graph

router = APIRouter(prefix="/api/adjustment", tags=["运行调整"])


class DelayReportRequest(BaseModel):
    timetable_id: str
    station_id: str
    delay_seconds: int = Field(..., gt=0, description="晚点秒数")
    delay_reason: str = ""
    is_arrival_delay: bool = True


class AddTrainRequest(BaseModel):
    train_number: str
    origin_station_id: str
    destination_station_id: str
    line_id: str
    start_time: datetime


class CancelTrainRequest(BaseModel):
    timetable_id: str
    cancel_reason: str = ""
    partial_station_ids: List[str] = Field(default_factory=list)


class RerouteRequest(BaseModel):
    timetable_id: str
    from_station_id: str
    new_line_ids: List[str]
    new_station_sequence: List[str] = Field(default_factory=list)


@router.post("/delay")
def report_delay(req: DelayReportRequest):
    """上报晚点事件，触发晚点传播计算"""
    graph = get_graph()
    processor = get_event_processor()

    if req.timetable_id not in graph.timetables:
        raise HTTPException(status_code=404, detail=f"时刻表{req.timetable_id}不存在")

    event = DelayReportEvent(
        event_id=f"delay_{datetime.now().strftime('%Y%m%d%H%M%S')}",
        event_type=AdjustmentEventType.DELAY_REPORT,
        timetable_id=req.timetable_id,
        station_id=req.station_id,
        delay_seconds=req.delay_seconds,
        delay_reason=req.delay_reason,
        is_arrival_delay=req.is_arrival_delay,
        description=f"晚点{req.delay_seconds}秒: {req.delay_reason}"
    )

    result = processor.process_delay_report(event, graph)

    prop_result = result.propagation_result
    propagation_data = {}
    if prop_result:
        affected_trains = []
        for tt_id in prop_result.affected_timetable_ids:
            tt = graph.timetables.get(tt_id)
            delays = []
            for node_key, node in prop_result.nodes.items():
                if node.timetable_id == tt_id:
                    delays.append({
                        "station": node.station_name,
                        "arrival_delay_minutes": round(node.arrival_delay / 60, 1),
                        "departure_delay_minutes": round(node.departure_delay / 60, 1)
                    })
            affected_trains.append({
                "timetable_id": tt_id,
                "train_number": tt.train.train_number if tt else tt_id,
                "delays": delays
            })

        sample_explanations = {}
        for tt_id in list(prop_result.affected_timetable_ids)[:3]:
            for st_id in list(prop_result.affected_station_ids)[:2]:
                key = f"{tt_id}:{st_id}"
                if key in prop_result.nodes:
                    explanations = prop_result.explain_delay(tt_id, st_id)
                    if explanations:
                        sample_explanations[key] = explanations

        propagation_data = {
            "total_affected_trains": len(prop_result.affected_timetable_ids),
            "total_affected_stations": len(prop_result.affected_station_ids),
            "total_propagated_delay_minutes": round(prop_result.total_propagated_delay / 60, 1),
            "max_propagation_depth": prop_result.max_depth,
            "affected_trains": affected_trains,
            "delay_explanations": sample_explanations
        }

    return {
        "event_id": event.event_id,
        "status": event.status.value,
        "notes": result.notes,
        "timetable_updates_count": len(result.timetable_updates),
        "propagation": propagation_data,
        "new_conflicts": [
            {"conflict_id": c.conflict_id, "description": c.description}
            for c in result.new_conflicts
        ]
    }


@router.post("/delay/{timetable_id}/{station_id}/explain")
def explain_delay_propagation(timetable_id: str, station_id: str):
    """获取指定晚点的传播解释链"""
    graph = get_graph()

    from app.adjustment.delay_propagation import DelayPropagationEngine
    from app.sample_data import create_demo_trains, create_demo_timetable
    network = get_network()

    engine = DelayPropagationEngine(network)
    result = engine.propagate(graph, timetable_id, station_id, 600, "测试晚点")

    explanations = result.explain_delay(timetable_id, station_id)
    chain = result.get_propagation_chain(timetable_id, station_id)

    return {
        "timetable_id": timetable_id,
        "station_id": station_id,
        "explanations": explanations,
        "propagation_chain": [
            {
                "from": f"{edge.from_timetable_id}@{edge.from_station_id}",
                "to": f"{edge.to_timetable_id}@{edge.to_station_id}",
                "type": edge.propagation_type.value,
                "delay_seconds": edge.propagated_delay_seconds,
                "explanation": edge.explanation,
                "is_recoverable": edge.is_recoverable
            }
            for edge in chain
        ],
        "affected_nodes": [
            {
                "timetable_id": node.timetable_id,
                "station": node.station_name,
                "train": node.train_number,
                "arrival_delay_minutes": round(node.arrival_delay / 60, 1),
                "departure_delay_minutes": round(node.departure_delay / 60, 1),
                "is_source": node.is_source,
                "source_reason": node.source_reason
            }
            for node in result.nodes.values()
        ]
    }


@router.post("/add-train")
def add_train(req: AddTrainRequest):
    """加开列车"""
    graph = get_graph()
    processor = get_event_processor()

    event = AddTrainEvent(
        event_id=f"add_{datetime.now().strftime('%Y%m%d%H%M%S')}",
        event_type=AdjustmentEventType.ADD_TRAIN,
        new_timetable_id=f"tt_extra_{req.train_number}",
        train_number=req.train_number,
        origin_station_id=req.origin_station_id,
        destination_station_id=req.destination_station_id,
        line_id=req.line_id,
        start_time=req.start_time
    )

    result = processor.process_add_train(event, graph)

    return {
        "event_id": event.event_id,
        "status": event.status.value,
        "notes": result.notes,
        "new_timetable_id": event.new_timetable_id,
        "new_conflicts": [
            {"conflict_id": c.conflict_id, "description": c.description}
            for c in result.new_conflicts
        ]
    }


@router.post("/cancel-train")
def cancel_train(req: CancelTrainRequest):
    """停运列车"""
    graph = get_graph()
    processor = get_event_processor()

    if req.timetable_id not in graph.timetables:
        raise HTTPException(status_code=404, detail=f"时刻表{req.timetable_id}不存在")

    event = CancelTrainEvent(
        event_id=f"cancel_{datetime.now().strftime('%Y%m%d%H%M%S')}",
        event_type=AdjustmentEventType.CANCEL_TRAIN,
        timetable_id=req.timetable_id,
        cancel_reason=req.cancel_reason,
        partial_station_ids=req.partial_station_ids
    )

    result = processor.process_cancel_train(event, graph)

    return {
        "event_id": event.event_id,
        "status": event.status.value,
        "notes": result.notes,
        "timetable_updates": result.timetable_updates
    }


@router.post("/reroute")
def reroute_train(req: RerouteRequest):
    """变更径路"""
    graph = get_graph()
    processor = get_event_processor()

    if req.timetable_id not in graph.timetables:
        raise HTTPException(status_code=404, detail=f"时刻表{req.timetable_id}不存在")

    event = RerouteEvent(
        event_id=f"reroute_{datetime.now().strftime('%Y%m%d%H%M%S')}",
        event_type=AdjustmentEventType.REROUTE,
        timetable_id=req.timetable_id,
        from_station_id=req.from_station_id,
        new_line_ids=req.new_line_ids,
        new_station_sequence=req.new_station_sequence
    )

    result = processor.process_reroute(event, graph)

    return {
        "event_id": event.event_id,
        "status": event.status.value,
        "notes": result.notes,
        "timetable_updates": result.timetable_updates
    }


@router.get("/conflicts/resolve")
def resolve_conflicts():
    """执行冲突检测与消解"""
    graph = get_graph()
    from app.adjustment.conflict import ConflictResolver

    resolver = ConflictResolver()
    result = resolver.resolve(graph)

    return {
        "is_resolved": result.is_resolved,
        "total_conflicts": len(result.conflicts),
        "unresolved_count": result.unresolved_count,
        "total_delay_added_minutes": round(result.total_delay_added / 60, 1),
        "conflicts": [
            {
                "train_1": c.timetable_1.train.train_number,
                "train_2": c.timetable_2.train.train_number,
                "type": c.conflict_type.value,
                "station": c.station_id,
                "priority_score": c.priority_score,
                "winner": c.winner.train.train_number,
                "loser": c.loser.train.train_number
            }
            for c in result.conflicts[:15]
        ],
        "resolution_actions": [
            {
                "strategy": a.strategy.value,
                "target_train": a.target_train_number,
                "delay_minutes": round(a.delay_seconds / 60, 1),
                "priority_order": a.priority_order,
                "description": a.description
            }
            for a in result.actions[:15]
        ]
    }

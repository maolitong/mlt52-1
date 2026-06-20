"""调整事件处理器 - 事件队列与调度编排"""

from __future__ import annotations
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict
from queue import PriorityQueue
import uuid

from app.domain.train import TrainTimetable, TimetableGraph, TimetableStop, Train
from app.domain.infrastructure import RailwayNetwork
from app.domain.rules import ScheduleConflict
from app.occupancy_engine.engine import OccupancyEngine
from app.track_allocation.solver import TrackAllocator

from .events import (
    AdjustmentEvent, AdjustmentStatus, AdjustmentEventType,
    DelayReportEvent, AddTrainEvent, CancelTrainEvent, RerouteEvent
)
from .delay_propagation import DelayPropagationEngine, PropagationResult
from .conflict import ConflictResolver, ConflictResolutionResult


@dataclass
class ProcessedEvent:
    event: AdjustmentEvent
    propagation_result: Optional[PropagationResult] = None
    resolution_result: Optional[ConflictResolutionResult] = None
    new_conflicts: List[ScheduleConflict] = field(default_factory=list)
    timetable_updates: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


class EventProcessor:
    """调整事件处理器"""

    def __init__(
        self,
        network: RailwayNetwork,
        occupancy_engine: Optional[OccupancyEngine] = None,
        track_allocator: Optional[TrackAllocator] = None
    ):
        self.network = network
        self.delay_engine = DelayPropagationEngine(network)
        self.conflict_resolver = ConflictResolver()
        self.occupancy_engine = occupancy_engine or OccupancyEngine(network)
        self.track_allocator = track_allocator or TrackAllocator(network)
        self._event_history: List[ProcessedEvent] = []
        self._pending_events: PriorityQueue = PriorityQueue()

    def process_delay_report(
        self,
        event: DelayReportEvent,
        graph: TimetableGraph
    ) -> ProcessedEvent:
        processed = ProcessedEvent(event=event)

        tt = graph.timetables.get(event.timetable_id)
        if not tt:
            processed.notes.append(f"未找到时刻表{event.timetable_id}")
            event.status = AdjustmentStatus.REJECTED
            return processed

        stop = tt.get_stop(event.station_id)
        if not stop:
            processed.notes.append(f"列车{tt.train.train_number}在车站{event.station_id}无停站记录")
            event.status = AdjustmentStatus.REJECTED
            return processed

        prop_result = self.delay_engine.propagate(
            graph=graph,
            source_timetable_id=event.timetable_id,
            source_station_id=event.station_id,
            initial_delay_seconds=event.delay_seconds,
            delay_reason=event.delay_reason
        )
        processed.propagation_result = prop_result

        for node_key, node in prop_result.nodes.items():
            tt_id, st_id = node_key.split(":", 1)
            affected_tt = graph.timetables.get(tt_id)
            if not affected_tt:
                continue
            affected_stop = affected_tt.get_stop(st_id)
            if not affected_stop:
                continue

            if node.actual_arrival:
                affected_stop.actual_arrival = node.actual_arrival
            if node.actual_departure:
                affected_stop.actual_departure = node.actual_departure

            processed.timetable_updates.append(f"{tt_id}:{st_id}")

        if prop_result.affected_timetable_ids:
            res_result = self.conflict_resolver.resolve(graph)
            processed.resolution_result = res_result
            processed.new_conflicts.extend([
                ScheduleConflict(
                    conflict_id=f"post_delay_{uuid.uuid4().hex[:8]}",
                    conflict_type="delay_cascade",
                    severity="medium",
                    timetable_id_1=event.timetable_id,
                    station_id=event.station_id,
                    conflict_start=datetime.now(),
                    conflict_end=datetime.now(),
                    description=f"晚点传播影响{len(prop_result.affected_timetable_ids)}列列车，"
                                f"共传播{prop_result.total_propagated_delay}秒晚点"
                )
            ])

        event.status = AdjustmentStatus.COMPLETED
        self._event_history.append(processed)
        return processed

    def process_add_train(
        self,
        event: AddTrainEvent,
        graph: TimetableGraph
    ) -> ProcessedEvent:
        processed = ProcessedEvent(event=event)

        if event.new_timetable_id in graph.timetables:
            processed.notes.append(f"时刻表ID{event.new_timetable_id}已存在")
            event.status = AdjustmentStatus.REJECTED
            return processed

        line = self.network.get_line(event.line_id)
        if not line:
            processed.notes.append(f"线路{event.line_id}不存在")
            event.status = AdjustmentStatus.REJECTED
            return processed

        origin = self.network.get_station(event.origin_station_id)
        dest = self.network.get_station(event.destination_station_id)
        if not origin or not dest:
            processed.notes.append("始发站或终到站不存在")
            event.status = AdjustmentStatus.REJECTED
            return processed

        train = Train(
            train_id=f"train_{event.new_timetable_id}",
            train_number=event.train_number,
            train_type="normal_passenger",
            max_speed=120,
            origin_station_id=event.origin_station_id,
            destination_station_id=event.destination_station_id,
            priority=7
        )

        stops: List[TimetableStop] = []
        stations_sorted = line.get_stations_sorted()
        start_idx = next(i for i, s in enumerate(stations_sorted) if s.station_id == event.origin_station_id)
        end_idx = next(i for i, s in enumerate(stations_sorted) if s.station_id == event.destination_station_id)
        route_stations = stations_sorted[min(start_idx, end_idx):max(start_idx, end_idx) + 1]
        if start_idx > end_idx:
            route_stations = list(reversed(route_stations))

        current_time = event.start_time
        for i, st in enumerate(route_stations):
            is_origin = i == 0
            is_dest = i == len(route_stations) - 1

            arr = current_time if not is_origin else None
            if i > 0:
                prev_st = route_stations[i - 1]
                distance = abs(st.mileage - prev_st.mileage)
                run_seconds = int(distance / train.max_speed * 3600) + 120
                current_time = current_time + timedelta(seconds=run_seconds)
                arr = current_time

            dep = None
            if not is_dest:
                dwell = 180 if st.is_major_station else 120
                dep = current_time + timedelta(seconds=dwell)

            stop = TimetableStop(
                station_id=st.station_id,
                station_name=st.station_name,
                sequence=i + 1,
                scheduled_arrival=arr,
                scheduled_departure=dep,
                is_origin=is_origin,
                is_destination=is_dest,
                min_stop_seconds=120
            )
            stops.append(stop)
            if dep:
                current_time = dep

        new_tt = TrainTimetable(
            timetable_id=event.new_timetable_id,
            train=train,
            line_id=event.line_id,
            stops=stops,
            is_extra_train=True
        )

        check_result = self.occupancy_engine.check_single_timetable(new_tt)
        if not check_result.is_safe:
            processed.new_conflicts.extend(check_result.all_conflicts)
            processed.notes.append(f"加开列车存在{len(check_result.all_conflicts)}处冲突")
            event.status = AdjustmentStatus.PENDING
        else:
            graph.add_timetable(new_tt)
            alloc_result = self.track_allocator.allocate_timetable(new_tt)
            processed.new_conflicts.extend(alloc_result.conflicts)
            processed.timetable_updates.append(event.new_timetable_id)
            event.status = AdjustmentStatus.COMPLETED
            processed.notes.append(f"加开列车{event.train_number}成功")

        self._event_history.append(processed)
        return processed

    def process_cancel_train(
        self,
        event: CancelTrainEvent,
        graph: TimetableGraph
    ) -> ProcessedEvent:
        processed = ProcessedEvent(event=event)

        tt = graph.timetables.get(event.timetable_id)
        if not tt:
            processed.notes.append(f"时刻表{event.timetable_id}不存在")
            event.status = AdjustmentStatus.REJECTED
            return processed

        if not event.partial_station_ids:
            tt.is_cancelled = True
            processed.timetable_updates.append(event.timetable_id)
            processed.notes.append(f"列车{tt.train.train_number}全程停运")
        else:
            for stop in tt.stops:
                if stop.station_id in event.partial_station_ids:
                    stop.is_pass = True
                    processed.timetable_updates.append(f"{event.timetable_id}:{stop.station_id}")
            processed.notes.append(f"列车{tt.train.train_number}部分停运: {event.partial_station_ids}")

        event.status = AdjustmentStatus.COMPLETED
        self._event_history.append(processed)
        return processed

    def process_reroute(
        self,
        event: RerouteEvent,
        graph: TimetableGraph
    ) -> ProcessedEvent:
        processed = ProcessedEvent(event=event)

        tt = graph.timetables.get(event.timetable_id)
        if not tt:
            processed.notes.append(f"时刻表{event.timetable_id}不存在")
            event.status = AdjustmentStatus.REJECTED
            return processed

        if not event.new_line_ids:
            processed.notes.append("未指定新径路")
            event.status = AdjustmentStatus.REJECTED
            return processed

        tt.diverted_route_line_ids = event.new_line_ids.copy()
        tt.original_route_line_ids = tt.original_route_line_ids or [tt.line_id]

        if event.new_station_sequence:
            old_stops = {s.station_id: s for s in tt.stops}
            new_stops: List[TimetableStop] = []
            for i, st_id in enumerate(event.new_station_sequence):
                if st_id in old_stops:
                    stop = old_stops[st_id]
                    stop.sequence = i + 1
                    new_stops.append(stop)
                else:
                    station = self.network.get_station(st_id)
                    if station:
                        new_stops.append(TimetableStop(
                            station_id=st_id,
                            station_name=station.station_name,
                            sequence=i + 1,
                            min_stop_seconds=station.min_stop_time_seconds
                        ))
            tt.stops = new_stops

        if event.new_line_ids:
            tt.line_id = event.new_line_ids[0]

        processed.timetable_updates.append(event.timetable_id)
        processed.notes.append(f"列车{tt.train.train_number}变更径路: {'→'.join(event.new_line_ids)}")
        event.status = AdjustmentStatus.COMPLETED
        self._event_history.append(processed)
        return processed

    def process_event(
        self,
        event: AdjustmentEvent,
        graph: TimetableGraph
    ) -> ProcessedEvent:
        if event.event_type == AdjustmentEventType.DELAY_REPORT:
            return self.process_delay_report(event, graph)
        elif event.event_type == AdjustmentEventType.ADD_TRAIN:
            return self.process_add_train(event, graph)
        elif event.event_type == AdjustmentEventType.CANCEL_TRAIN:
            return self.process_cancel_train(event, graph)
        elif event.event_type == AdjustmentEventType.REROUTE:
            return self.process_reroute(event, graph)
        else:
            processed = ProcessedEvent(event=event, notes=[f"暂不支持事件类型: {event.event_type}"])
            event.status = AdjustmentStatus.REJECTED
            return processed

    def get_history(self) -> List[ProcessedEvent]:
        return list(self._event_history)

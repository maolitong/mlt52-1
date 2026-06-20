from __future__ import annotations
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from pydantic import BaseModel, Field, ConfigDict

from .enums import TrainType, DelaySeverity


class Train(BaseModel):
    """列车模型"""
    model_config = ConfigDict(frozen=False)

    train_id: str = Field(..., description="列车唯一标识")
    train_number: str = Field(..., description="列车车次号")
    train_type: TrainType = Field(..., description="列车类型")
    length_m: int = Field(0, description="列车长度(米)")
    max_speed: int = Field(..., description="列车最高运行速度(km/h)")
    is_emu: bool = Field(False, description="是否为动车组")
    emu_id: Optional[str] = Field(None, description="动车组编号")
    is_oversize: bool = Field(False, description="是否超限")
    origin_station_id: str = Field(..., description="始发站ID")
    destination_station_id: str = Field(..., description="终到站ID")
    priority: int = Field(5, description="优先级(1-10, 1最高)")
    crew_id: Optional[str] = Field(None, description="乘务组ID")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    @property
    def is_passenger(self) -> bool:
        return self.train_type in [
            TrainType.HIGH_SPEED_PASSENGER,
            TrainType.NORMAL_PASSENGER,
            TrainType.FAST_PASSENGER,
            TrainType.MOTOR_TRAIN_UNIT
        ]

    @property
    def is_freight(self) -> bool:
        return self.train_type in [
            TrainType.FREIGHT,
            TrainType.HEAVY_FREIGHT,
            TrainType.OVERSIZE_FREIGHT
        ]


class TimetableStop(BaseModel):
    """列车时刻表停站点"""
    model_config = ConfigDict(frozen=False)

    station_id: str = Field(..., description="车站ID")
    station_name: str = Field(..., description="车站名称")
    sequence: int = Field(..., description="停靠顺序")
    scheduled_arrival: Optional[datetime] = Field(None, description="图定到达时间")
    scheduled_departure: Optional[datetime] = Field(None, description="图定出发时间")
    planned_track_id: Optional[str] = Field(None, description="计划股道ID")
    actual_arrival: Optional[datetime] = Field(None, description="实际到达时间")
    actual_departure: Optional[datetime] = Field(None, description="实际出发时间")
    assigned_track_id: Optional[str] = Field(None, description="实际分配股道ID")
    min_stop_seconds: int = Field(120, description="最小停站时间(秒)")
    is_origin: bool = Field(False, description="是否始发站")
    is_destination: bool = Field(False, description="是否终到站")
    is_pass: bool = Field(False, description="是否通过(不停车)")
    has_shunting: bool = Field(False, description="是否有调车作业")
    shunting_seconds: int = Field(0, description="调车作业时间(秒)")

    @property
    def dwell_time_seconds(self) -> Optional[int]:
        if self.scheduled_arrival and self.scheduled_departure:
            return int((self.scheduled_departure - self.scheduled_arrival).total_seconds())
        return None

    @property
    def arrival_delay_seconds(self) -> Optional[int]:
        if self.scheduled_arrival and self.actual_arrival:
            return int((self.actual_arrival - self.scheduled_arrival).total_seconds())
        return None

    @property
    def departure_delay_seconds(self) -> Optional[int]:
        if self.scheduled_departure and self.actual_departure:
            return int((self.actual_departure - self.scheduled_departure).total_seconds())
        return None

    @property
    def is_on_time(self) -> Optional[bool]:
        delay = self.departure_delay_seconds or self.arrival_delay_seconds
        if delay is None:
            return None
        return delay <= 300

    @property
    def delay_severity(self) -> DelaySeverity:
        delay = self.departure_delay_seconds or self.arrival_delay_seconds or 0
        if delay <= 0:
            return DelaySeverity.NONE
        elif delay <= 300:
            return DelaySeverity.MINOR
        elif delay <= 600:
            return DelaySeverity.MODERATE
        elif delay <= 1800:
            return DelaySeverity.SEVERE
        else:
            return DelaySeverity.EXTREME


class TrainTimetable(BaseModel):
    """列车运行时刻表"""
    model_config = ConfigDict(frozen=False)

    timetable_id: str = Field(..., description="时刻表ID")
    train: Train = Field(..., description="列车信息")
    line_id: str = Field(..., description="运行线路ID")
    stops: List[TimetableStop] = Field(..., description="停站列表")
    is_valid: bool = Field(True, description="时刻表是否有效")
    is_extra_train: bool = Field(False, description="是否为加开列车")
    is_cancelled: bool = Field(False, description="是否停运")
    original_route_line_ids: List[str] = Field(default_factory=list, description="原始径路")
    diverted_route_line_ids: List[str] = Field(default_factory=list, description="变更后径路")
    notes: str = Field("", description="备注")

    def get_stop(self, station_id: str) -> Optional[TimetableStop]:
        for stop in self.stops:
            if stop.station_id == station_id:
                return stop
        return None

    def get_stop_by_sequence(self, sequence: int) -> Optional[TimetableStop]:
        for stop in self.stops:
            if stop.sequence == sequence:
                return stop
        return None

    @property
    def total_delay_seconds(self) -> int:
        delays = [s.departure_delay_seconds or s.arrival_delay_seconds or 0
                  for s in self.stops if s.actual_departure or s.actual_arrival]
        return max(delays) if delays else 0

    @property
    def is_fully_executed(self) -> bool:
        return all(
            (s.actual_arrival and s.actual_departure) or s.is_pass
            for s in self.stops
        )

    @property
    def on_time_rate(self) -> Optional[float]:
        evaluated = [s for s in self.stops if s.is_on_time is not None]
        if not evaluated:
            return None
        on_time = sum(1 for s in evaluated if s.is_on_time)
        return on_time / len(evaluated)


class TimetableGraph(BaseModel):
    """运行图 - 多列车时刻表集合"""
    model_config = ConfigDict(frozen=False)

    graph_id: str = Field(..., description="运行图ID")
    graph_name: str = Field(..., description="运行图名称")
    start_time: datetime = Field(..., description="运行图开始时间")
    end_time: datetime = Field(..., description="运行图结束时间")
    timetables: Dict[str, TrainTimetable] = Field(default_factory=dict, description="时刻表字典")
    line_ids: List[str] = Field(default_factory=list, description="涉及线路ID")

    def add_timetable(self, tt: TrainTimetable) -> None:
        self.timetables[tt.timetable_id] = tt
        if tt.line_id not in self.line_ids:
            self.line_ids.append(tt.line_id)

    def remove_timetable(self, timetable_id: str) -> None:
        self.timetables.pop(timetable_id, None)

    def get_trains_at_station(self, station_id: str) -> List[TrainTimetable]:
        result = []
        for tt in self.timetables.values():
            if tt.get_stop(station_id):
                result.append(tt)
        return result

    def get_trains_in_interval(self, start: datetime, end: datetime) -> List[TrainTimetable]:
        result = []
        for tt in self.timetables.values():
            for stop in tt.stops:
                sa = stop.scheduled_arrival
                sd = stop.scheduled_departure
                if sa and sa <= end and (sd or sa) >= start:
                    result.append(tt)
                    break
        return result

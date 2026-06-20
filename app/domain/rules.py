from __future__ import annotations
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from pydantic import BaseModel, Field, ConfigDict

from .enums import TrainType, OperationType
from .train import TrainTimetable, TimetableStop


class MeetOverTakeRule(BaseModel):
    """会让/越行规则"""
    model_config = ConfigDict(frozen=False)

    rule_id: str = Field(..., description="规则ID")
    station_id: str = Field(..., description="实施车站ID")
    operation_type: OperationType = Field(..., description="操作类型:会让/越行")
    priority_train_number: str = Field(..., description="优先级高的车次")
    subordinate_train_number: str = Field(..., description="优先级低的车次")
    earliest_time: Optional[datetime] = Field(None, description="最早实施时间")
    latest_time: Optional[datetime] = Field(None, description="最晚实施时间")
    min_wait_seconds: int = Field(600, description="最小区待时间(秒)")
    is_active: bool = Field(True, description="规则是否生效")
    reason: str = Field("", description="实施原因")


class RoutingConstraint(BaseModel):
    """径路约束"""
    model_config = ConfigDict(frozen=False)

    constraint_id: str = Field(..., description="约束ID")
    train_type: Optional[TrainType] = Field(None, description="适用列车类型(None表示所有)")
    forbidden_line_ids: List[str] = Field(default_factory=list, description="禁止通行线路")
    forbidden_station_ids: List[str] = Field(default_factory=list, description="禁止停靠车站")
    allowed_track_types: List[str] = Field(default_factory=list, description="允许股道类型")
    min_headway_seconds: int = Field(300, description="最小追踪间隔(秒)")
    is_oversize: bool = Field(False, description="是否超限列车专用")
    description: str = Field("", description="约束说明")


class ScheduleConflict(BaseModel):
    """运行图冲突"""
    model_config = ConfigDict(frozen=False)

    conflict_id: str = Field(..., description="冲突ID")
    conflict_type: str = Field(..., description="冲突类型")
    severity: str = Field("medium", description="严重程度")
    timetable_id_1: str = Field(..., description="冲突时刻表1")
    timetable_id_2: Optional[str] = Field(None, description="冲突时刻表2(如适用)")
    station_id: Optional[str] = Field(None, description="冲突车站")
    section_id: Optional[str] = Field(None, description="冲突区段")
    conflict_start: datetime = Field(..., description="冲突开始时间")
    conflict_end: datetime = Field(..., description="冲突结束时间")
    description: str = Field(..., description="冲突描述")
    resolution_options: List[str] = Field(default_factory=list, description="消解选项")
    is_resolved: bool = Field(False, description="是否已消解")
    resolution: str = Field("", description="消解方案说明")


class SectionOccupancy(BaseModel):
    """区间/区段占用记录"""
    model_config = ConfigDict(frozen=False)

    occupancy_id: str = Field(..., description="占用ID")
    resource_type: str = Field(..., description="资源类型:section/track/station")
    resource_id: str = Field(..., description="资源ID")
    timetable_id: str = Field(..., description="占用列车时刻表ID")
    train_number: str = Field(..., description="车次号")
    start_time: datetime = Field(..., description="占用开始时间")
    end_time: datetime = Field(..., description="占用结束时间")
    direction: str = Field("", description="运行方向")
    occupancy_type: str = Field("train", description="占用类型:train/maintenance/shunting")
    is_conflicting: bool = Field(False, description="是否冲突")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    @property
    def duration_seconds(self) -> int:
        return int((self.end_time - self.start_time).total_seconds())

    def overlaps_with(self, other: "SectionOccupancy", buffer_seconds: int = 0) -> bool:
        buffer = timedelta(seconds=buffer_seconds)
        return (self.start_time <= other.end_time + buffer and
                self.end_time + buffer >= other.start_time)

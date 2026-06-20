from __future__ import annotations
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict


class AdjustmentEventType(str, Enum):
    DELAY_REPORT = "delay_report"
    ADD_TRAIN = "add_train"
    CANCEL_TRAIN = "cancel_train"
    REROUTE = "reroute"
    SPEED_RESTRICTION = "speed_restriction"
    SIGNAL_FAULT = "signal_fault"
    PASSENGER_DELAY = "passenger_delay"
    SHUNTING_DELAY = "shunting_delay"


class AdjustmentStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    EXECUTING = "executing"
    COMPLETED = "completed"
    REJECTED = "rejected"


class AdjustmentEvent(BaseModel):
    """调整事件基础模型"""
    model_config = ConfigDict(frozen=False)

    event_id: str = Field(..., description="事件ID")
    event_type: AdjustmentEventType = Field(..., description="事件类型")
    source: str = Field("system", description="事件来源:system/dispatch/auto")
    created_at: datetime = Field(default_factory=datetime.now, description="创建时间")
    status: AdjustmentStatus = Field(AdjustmentStatus.PENDING, description="处理状态")
    priority: int = Field(5, description="事件优先级(1-10, 1最高)")
    description: str = Field("", description="事件描述")
    operator: Optional[str] = Field(None, description="操作人")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="扩展元数据")


class DelayReportEvent(AdjustmentEvent):
    """晚点上报事件"""
    timetable_id: str = Field(..., description="晚点列车时刻表ID")
    station_id: str = Field(..., description="晚点发生车站")
    delay_seconds: int = Field(..., description="晚点秒数")
    delay_reason: str = Field("", description="晚点原因")
    is_arrival_delay: bool = Field(True, description="是否到达晚点")
    affected_component: Optional[str] = Field(None, description="受影响部件:station/section/track")


class AddTrainEvent(AdjustmentEvent):
    """加开列车事件"""
    new_timetable_id: str = Field(..., description="新时刻表ID")
    train_number: str = Field(..., description="车次号")
    origin_station_id: str = Field(..., description="始发站")
    destination_station_id: str = Field(..., description="终到站")
    line_id: str = Field(..., description="运行线路")
    start_time: datetime = Field(..., description="始发时间")


class CancelTrainEvent(AdjustmentEvent):
    """停运列车事件"""
    timetable_id: str = Field(..., description="停运时刻表ID")
    cancel_reason: str = Field("", description="停运原因")
    partial_station_ids: List[str] = Field(default_factory=list, description="部分停运车站(空=全程停运)")


class RerouteEvent(AdjustmentEvent):
    """变更径路事件"""
    timetable_id: str = Field(..., description="变更列车时刻表ID")
    from_station_id: str = Field(..., description="变更起始站")
    original_line_ids: List[str] = Field(default_factory=list, description="原径路")
    new_line_ids: List[str] = Field(default_factory=list, description="新径路")
    new_station_sequence: List[str] = Field(default_factory=list, description="新停站序列")


class SpeedRestrictionEvent(AdjustmentEvent):
    """限速事件"""
    section_id: str = Field(..., description="限速区段")
    restricted_speed: int = Field(..., description="限制速度(km/h)")
    effective_from: datetime = Field(..., description="生效时间")
    effective_to: datetime = Field(..., description="失效时间")
    reason: str = Field("", description="限速原因")

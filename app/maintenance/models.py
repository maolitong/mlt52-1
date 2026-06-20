from __future__ import annotations
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict


class MaintenanceType(str, Enum):
    TRACK_INSPECTION = "track_inspection"
    TRACK_REPLACEMENT = "track_replacement"
    SIGNAL_MAINTENANCE = "signal_maintenance"
    OVERHEAD_LINE = "overhead_line"
    BRIDGE_TUNNEL = "bridge_tunnel"
    STATION_RENOVATION = "station_renovation"
    EMERGENCY_REPAIR = "emergency_repair"


class MaintenanceScope(str, Enum):
    SINGLE_TRACK = "single_track"
    DOUBLE_TRACK = "double_track"
    FULL_STATION = "full_station"
    SINGLE_SECTION = "single_section"
    MULTI_SECTION = "multi_section"


class MaintenanceStatus(str, Enum):
    PLANNED = "planned"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    DELAYED = "delayed"


class MaintenanceWindow(BaseModel):
    """施工天窗模型"""
    model_config = ConfigDict(frozen=False)

    window_id: str = Field(..., description="天窗ID")
    window_name: str = Field(..., description="天窗名称")
    maintenance_type: MaintenanceType = Field(..., description="施工类型")
    scope: MaintenanceScope = Field(..., description="施工范围类型")
    line_id: str = Field(..., description="施工线路ID")
    resource_type: str = Field(..., description="资源类型:section/track/station")
    resource_ids: List[str] = Field(..., description="施工资源ID列表")
    start_time: datetime = Field(..., description="天窗开始时间")
    end_time: datetime = Field(..., description="天窗结束时间")
    buffer_before_minutes: int = Field(30, description="施工前缓冲时间(分钟)")
    buffer_after_minutes: int = Field(30, description="施工后缓冲时间(分钟)")
    status: MaintenanceStatus = Field(MaintenanceStatus.PLANNED, description="状态")
    affected_direction: Optional[str] = Field(None, description="影响方向:up/down/both")
    speed_restriction: Optional[int] = Field(None, description="限速(km/h, None表示完全封锁)")
    construction_unit: str = Field("", description="施工单位")
    supervisor: str = Field("", description="施工负责人")
    contact_phone: str = Field("", description="联系电话")
    work_content: str = Field("", description="工作内容")
    notes: str = Field("", description="备注")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    @property
    def duration_minutes(self) -> int:
        return int((self.end_time - self.start_time).total_seconds() / 60)

    @property
    def effective_start(self) -> datetime:
        return self.start_time - timedelta(minutes=self.buffer_before_minutes)

    @property
    def effective_end(self) -> datetime:
        return self.end_time + timedelta(minutes=self.buffer_after_minutes)

    @property
    def effective_duration_minutes(self) -> int:
        return int((self.effective_end - self.effective_start).total_seconds() / 60)

    @property
    def is_full_blockade(self) -> bool:
        return self.speed_restriction is None or self.speed_restriction == 0

    def overlaps_with(self, other: "MaintenanceWindow") -> bool:
        return (self.effective_start <= other.effective_end and
                self.effective_end >= other.effective_start and
                set(self.resource_ids) & set(other.resource_ids))

    def is_time_in_window(self, time: datetime, include_buffer: bool = True) -> bool:
        start = self.effective_start if include_buffer else self.start_time
        end = self.effective_end if include_buffer else self.end_time
        return start <= time <= end


class MaintenanceConflict(BaseModel):
    """施工冲突"""
    model_config = ConfigDict(frozen=False)

    conflict_id: str = Field(..., description="冲突ID")
    window_id: str = Field(..., description="天窗ID")
    resource_id: str = Field(..., description="冲突资源ID")
    conflict_type: str = Field(..., description="冲突类型:train/window/overlap")
    conflicting_object_id: str = Field(..., description="冲突对象ID")
    conflicting_object_type: str = Field(..., description="冲突对象类型")
    conflict_start: datetime = Field(..., description="冲突开始时间")
    conflict_end: datetime = Field(..., description="冲突结束时间")
    severity: str = Field("high", description="严重程度")
    description: str = Field(..., description="冲突描述")
    is_resolved: bool = Field(False, description="是否已消解")


class RerouteOption(BaseModel):
    """绕行方案"""
    model_config = ConfigDict(frozen=False)

    option_id: str = Field(..., description="方案ID")
    original_line_ids: List[str] = Field(..., description="原线路ID")
    reroute_line_ids: List[str] = Field(..., description="绕行线路ID")
    diversion_station_id: str = Field(..., description="分流站ID")
    return_station_id: str = Field(..., description="回线站ID")
    extra_distance_km: float = Field(0.0, description="额外距离(km)")
    extra_time_minutes: int = Field(0, description="额外时间(分钟)")
    additional_stops: List[str] = Field(default_factory=list, description="新增停站")
    removed_stops: List[str] = Field(default_factory=list, description="取消停站")
    affected_train_types: List[str] = Field(default_factory=list, description="适用列车类型(空=所有)")
    max_trains_per_hour: int = Field(10, description="通过能力(列/小时)")
    is_available: bool = Field(True, description="是否可用")
    description: str = Field("", description="方案说明")

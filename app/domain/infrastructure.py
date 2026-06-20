from __future__ import annotations
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict

from .enums import TrackType, TrackDirection, SignalSectionType


class SignalSection(BaseModel):
    """信号区段模型 - 最小闭塞/进路单元"""
    model_config = ConfigDict(frozen=False)

    section_id: str = Field(..., description="信号区段唯一标识")
    section_name: str = Field(..., description="区段名称")
    section_type: SignalSectionType = Field(..., description="区段类型")
    station_id: Optional[str] = Field(None, description="所属车站ID")
    start_mileage: float = Field(..., description="起始里程(km)")
    end_mileage: float = Field(..., description="结束里程(km)")
    length_km: float = Field(..., description="区段长度(km)")
    max_speed: int = Field(..., description="允许最高速度(km/h)")
    direction: TrackDirection = Field(TrackDirection.BIDIRECTIONAL, description="行车方向")
    is_active: bool = Field(True, description="是否可用")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    def contains_mileage(self, mileage: float) -> bool:
        return self.start_mileage <= mileage <= self.end_mileage


class Track(BaseModel):
    """股道模型"""
    model_config = ConfigDict(frozen=False)

    track_id: str = Field(..., description="股道唯一标识")
    track_name: str = Field(..., description="股道名称/编号")
    track_type: TrackType = Field(..., description="股道类型")
    station_id: str = Field(..., description="所属车站ID")
    direction: TrackDirection = Field(TrackDirection.BIDIRECTIONAL, description="行车方向")
    effective_length_m: int = Field(..., description="有效长度(米)")
    allowed_train_types: List[str] = Field(default_factory=list, description="允许的列车类型列表")
    signal_sections: List[str] = Field(default_factory=list, description="关联信号区段ID列表")
    is_active: bool = Field(True, description="是否可用")
    can_emu_connect: bool = Field(False, description="是否支持动车组接续")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    def can_accept_train(self, train_type: str, length_m: int = 0) -> bool:
        if not self.is_active:
            return False
        if self.allowed_train_types and train_type not in self.allowed_train_types:
            return False
        if length_m > 0 and length_m > self.effective_length_m:
            return False
        return True


class Station(BaseModel):
    """车站模型"""
    model_config = ConfigDict(frozen=False)

    station_id: str = Field(..., description="车站唯一标识")
    station_name: str = Field(..., description="车站名称")
    station_code: str = Field(..., description="车站代码")
    mileage: float = Field(..., description="车站里程(km)")
    is_major_station: bool = Field(False, description="是否为主要车站")
    is_junction: bool = Field(False, description="是否为枢纽站")
    tracks: List[Track] = Field(default_factory=list, description="股道列表")
    signal_sections: List[SignalSection] = Field(default_factory=list, description="站内信号区段")
    min_stop_time_seconds: int = Field(120, description="最小停站时间(秒)")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    def get_tracks_by_type(self, track_type: TrackType) -> List[Track]:
        return [t for t in self.tracks if t.track_type == track_type and t.is_active]

    def get_track(self, track_id: str) -> Optional[Track]:
        for t in self.tracks:
            if t.track_id == track_id:
                return t
        return None


class RailwayLine(BaseModel):
    """线路模型"""
    model_config = ConfigDict(frozen=False)

    line_id: str = Field(..., description="线路唯一标识")
    line_name: str = Field(..., description="线路名称")
    line_code: str = Field(..., description="线路代码")
    start_mileage: float = Field(0.0, description="起始里程(km)")
    end_mileage: float = Field(..., description="结束里程(km)")
    total_length_km: float = Field(..., description="线路总长度(km)")
    max_speed: int = Field(..., description="设计最高速度(km/h)")
    stations: List[Station] = Field(default_factory=list, description="沿线车站列表")
    signal_sections: List[SignalSection] = Field(default_factory=list, description="区间信号区段")
    line_direction: TrackDirection = Field(TrackDirection.BIDIRECTIONAL, description="线路方向")
    attributes: Dict[str, Any] = Field(default_factory=dict, description="扩展属性")

    def get_station(self, station_id: str) -> Optional[Station]:
        for s in self.stations:
            if s.station_id == station_id:
                return s
        return None

    def get_stations_sorted(self) -> List[Station]:
        return sorted(self.stations, key=lambda s: s.mileage)

    def find_section_by_mileage(self, mileage: float) -> Optional[SignalSection]:
        for sec in self.signal_sections:
            if sec.contains_mileage(mileage):
                return sec
        for station in self.stations:
            for sec in station.signal_sections:
                if sec.contains_mileage(mileage):
                    return sec
        return None


class RailwayNetwork(BaseModel):
    """铁路路网模型 - 顶层容器"""
    model_config = ConfigDict(frozen=False)

    network_id: str = Field("default", description="路网标识")
    lines: Dict[str, RailwayLine] = Field(default_factory=dict, description="线路字典")

    def get_line(self, line_id: str) -> Optional[RailwayLine]:
        return self.lines.get(line_id)

    def get_station(self, station_id: str) -> Optional[Station]:
        for line in self.lines.values():
            station = line.get_station(station_id)
            if station:
                return station
        return None

    def all_stations(self) -> List[Station]:
        stations = []
        for line in self.lines.values():
            stations.extend(line.stations)
        return stations

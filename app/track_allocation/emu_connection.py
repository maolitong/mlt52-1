from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict

from app.domain.enums import TrainType
from app.domain.infrastructure import Station, Track
from app.domain.train import Train, TrainTimetable, TimetableStop


@dataclass
class EMUConnection:
    """动车组接续关系"""
    emu_id: str
    arrival_timetable_id: str
    departure_timetable_id: str
    station_id: str
    arrival_time: datetime
    departure_time: datetime
    arrival_track_id: str
    departure_track_id: str
    min_turnaround_seconds: int = 1200

    @property
    def turnaround_seconds(self) -> int:
        return int((self.departure_time - self.arrival_time).total_seconds())

    @property
    def is_valid(self) -> bool:
        return self.turnaround_seconds >= self.min_turnaround_seconds

    @property
    def needs_same_track(self) -> bool:
        return self.turnaround_seconds < 2400


class EMUConnectionManager:
    """动车组接续管理器"""

    DEFAULT_TURNAROUND = 1200
    MIN_TURNAROUND_SHORT = 600

    def __init__(self):
        self._connections: Dict[str, List[EMUConnection]] = defaultdict(list)
        self._emu_turnaround_config: Dict[str, int] = {}

    def set_emu_turnaround(self, emu_id: str, min_seconds: int) -> None:
        self._emu_turnaround_config[emu_id] = max(self.MIN_TURNAROUND_SHORT, min_seconds)

    def get_min_turnaround(self, emu_id: str) -> int:
        return self._emu_turnaround_config.get(emu_id, self.DEFAULT_TURNAROUND)

    def add_connection(self, conn: EMUConnection) -> None:
        self._connections[conn.emu_id].append(conn)

    def find_previous_arrival(
        self,
        emu_id: str,
        station_id: str,
        before_time: datetime
    ) -> Optional[EMUConnection]:
        candidates = [
            c for c in self._connections.get(emu_id, [])
            if c.departure_timetable_id == ""
            and c.station_id == station_id
            and c.arrival_time <= before_time
        ]
        candidates.sort(key=lambda c: c.arrival_time, reverse=True)
        return candidates[0] if candidates else None

    def find_next_departure(
        self,
        emu_id: str,
        station_id: str,
        after_time: datetime
    ) -> Optional[EMUConnection]:
        candidates = [
            c for c in self._connections.get(emu_id, [])
            if c.arrival_timetable_id == ""
            and c.station_id == station_id
            and c.departure_time >= after_time
        ]
        candidates.sort(key=lambda c: c.departure_time)
        return candidates[0] if candidates else None

    def check_connection_feasibility(
        self,
        emu_id: str,
        station_id: str,
        arrival_time: datetime,
        departure_time: datetime,
        arrival_track_id: str,
        departure_track_id: str
    ) -> Tuple[bool, str]:
        min_turn = self.get_min_turnaround(emu_id)
        actual_turn = int((departure_time - arrival_time).total_seconds())

        if actual_turn < min_turn:
            return False, f"接续时间不足: 需要{min_turn}秒，实际{actual_turn}秒"

        if actual_turn < 2400 and arrival_track_id != departure_track_id:
            return False, f"短接续({actual_turn}秒)必须使用同一股道"

        prev = self.find_previous_arrival(emu_id, station_id, arrival_time)
        if prev:
            gap = int((arrival_time - prev.arrival_time).total_seconds())
            if gap < min_turn:
                return False, f"与前序到达冲突: 间隔仅{gap}秒"

        return True, "接续可行"

    def get_emu_schedule(self, emu_id: str) -> List[EMUConnection]:
        return sorted(self._connections.get(emu_id, []), key=lambda c: c.arrival_time or c.departure_time)

    def list_connections(self) -> List[EMUConnection]:
        result = []
        for conns in self._connections.values():
            result.extend(conns)
        return result

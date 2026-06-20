from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from collections import defaultdict
from pydantic import BaseModel, Field, ConfigDict

from app.domain.rules import SectionOccupancy


class OccupancyStore:
    """占线存储 - 基于时间轴的区间占用索引"""

    def __init__(self):
        self._resource_occupancies: Dict[str, List[SectionOccupancy]] = defaultdict(list)
        self._timetable_index: Dict[str, List[str]] = defaultdict(list)

    def add_occupancy(self, occ: SectionOccupancy) -> None:
        key = f"{occ.resource_type}:{occ.resource_id}"
        self._resource_occupancies[key].append(occ)
        self._timetable_index[occ.timetable_id].append(occ.occupancy_id)
        self._resource_occupancies[key].sort(key=lambda o: o.start_time)

    def remove_occupancy(self, occupancy_id: str) -> None:
        for key, occs in self._resource_occupancies.items():
            for i, occ in enumerate(occs):
                if occ.occupancy_id == occupancy_id:
                    occs.pop(i)
                    self._timetable_index.get(occ.timetable_id, []).remove(occupancy_id)
                    return

    def remove_by_timetable(self, timetable_id: str) -> None:
        occ_ids = self._timetable_index.get(timetable_id, []).copy()
        for oid in occ_ids:
            self.remove_occupancy(oid)

    def get_occupancies(
        self,
        resource_type: str,
        resource_id: str,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None
    ) -> List[SectionOccupancy]:
        key = f"{resource_type}:{resource_id}"
        occs = self._resource_occupancies.get(key, [])
        if start is None and end is None:
            return occs
        result = []
        for occ in occs:
            if start and occ.end_time < start:
                continue
            if end and occ.start_time > end:
                continue
            result.append(occ)
        return result

    def find_conflicts(
        self,
        candidate: SectionOccupancy,
        buffer_seconds: int = 0
    ) -> List[SectionOccupancy]:
        existing = self.get_occupancies(
            candidate.resource_type,
            candidate.resource_id,
            candidate.start_time - timedelta(seconds=buffer_seconds),
            candidate.end_time + timedelta(seconds=buffer_seconds)
        )
        return [o for o in existing if candidate.overlaps_with(o, buffer_seconds)
                and o.occupancy_id != candidate.occupancy_id]

    def get_all_occupancies(self) -> List[SectionOccupancy]:
        result = []
        for occs in self._resource_occupancies.values():
            result.extend(occs)
        return result

    def clear(self) -> None:
        self._resource_occupancies.clear()
        self._timetable_index.clear()

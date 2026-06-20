from __future__ import annotations
from typing import List, Optional, Dict, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
import networkx as nx

from app.domain.infrastructure import RailwayNetwork, RailwayLine, Station
from app.domain.train import TrainTimetable, TimetableGraph, TimetableStop
from app.domain.enums import TrainType

from .models import MaintenanceWindow, RerouteOption


@dataclass
class PathSearchResult:
    path_stations: List[str]
    path_lines: List[str]
    total_distance_km: float
    estimated_time_minutes: int


class ReroutePlanner:
    """绕行方案生成器 - 基于图搜索的径路规划"""

    def __init__(self, network: RailwayNetwork):
        self.network = network
        self._graph = self._build_network_graph()
        self._station_lines: Dict[str, List[str]] = self._build_station_line_index()

    def _build_station_line_index(self) -> Dict[str, List[str]]:
        index: Dict[str, List[str]] = {}
        for line in self.network.lines.values():
            for station in line.stations:
                if station.station_id not in index:
                    index[station.station_id] = []
                index[station.station_id].append(line.line_id)
        return index

    def _build_network_graph(self) -> nx.DiGraph:
        G = nx.DiGraph()

        for line in self.network.lines.values():
            stations_sorted = line.get_stations_sorted()
            for i in range(len(stations_sorted) - 1):
                from_st = stations_sorted[i]
                to_st = stations_sorted[i + 1]
                distance = abs(to_st.mileage - from_st.mileage)
                avg_speed = line.max_speed * 0.7

                G.add_edge(
                    from_st.station_id, to_st.station_id,
                    weight=distance,
                    line_id=line.line_id,
                    time_minutes=int(distance / avg_speed * 60) + 2
                )
                G.add_edge(
                    to_st.station_id, from_st.station_id,
                    weight=distance,
                    line_id=line.line_id,
                    time_minutes=int(distance / avg_speed * 60) + 2
                )

        return G

    def _rebuild_graph_with_blockades(
        self,
        blocked_resources: List[str],
        start_time: Optional[datetime] = None,
        windows: Optional[List[MaintenanceWindow]] = None
    ) -> nx.DiGraph:
        G = self._graph.copy()

        if windows:
            blocked_sections = set()
            blocked_stations = set()
            blocked_tracks = set()

            for w in windows:
                if w.status.value in ["approved", "in_progress"] and w.is_full_blockade:
                    if start_time and not w.is_time_in_window(start_time):
                        continue
                    for rid in w.resource_ids:
                        if w.resource_type == "section":
                            blocked_sections.add(rid)
                        elif w.resource_type == "station":
                            blocked_stations.add(rid)
                        elif w.resource_type == "track":
                            blocked_tracks.add(rid)

            for sid in blocked_stations:
                if sid in G.nodes:
                    G.remove_node(sid)

        return G

    def find_alternative_routes(
        self,
        origin_station_id: str,
        destination_station_id: str,
        original_line_ids: List[str],
        blocked_windows: Optional[List[MaintenanceWindow]] = None,
        start_time: Optional[datetime] = None,
        max_routes: int = 3,
        max_extra_ratio: float = 1.5
    ) -> List[PathSearchResult]:
        results: List[PathSearchResult] = []

        if not self._graph.has_node(origin_station_id) or not self._graph.has_node(destination_station_id):
            return results

        try:
            original_length = nx.shortest_path_length(
                self._graph, origin_station_id, destination_station_id, weight="weight"
            )
        except nx.NetworkXNoPath:
            original_length = 100

        G = self._rebuild_graph_with_blockades([], start_time, blocked_windows)

        if not G.has_node(origin_station_id) or not G.has_node(destination_station_id):
            return results

        try:
            all_paths = list(nx.shortest_simple_paths(
                G, origin_station_id, destination_station_id, weight="weight"
            ))
        except nx.NetworkXNoPath:
            return results

        for path in all_paths[:max_routes * 3]:
            total_dist = 0
            total_time = 0
            lines: List[str] = []

            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                if G.has_edge(u, v):
                    edge = G[u][v]
                    total_dist += edge.get("weight", 0)
                    total_time += edge.get("time_minutes", 5)
                    line_id = edge.get("line_id", "")
                    if line_id and line_id not in lines:
                        lines.append(line_id)

            if total_dist > original_length * max_extra_ratio:
                continue

            if set(lines) == set(original_line_ids):
                continue

            results.append(PathSearchResult(
                path_stations=path,
                path_lines=lines,
                total_distance_km=round(total_dist, 2),
                estimated_time_minutes=total_time
            ))

            if len(results) >= max_routes:
                break

        results.sort(key=lambda r: r.estimated_time_minutes)
        return results

    def generate_reroute_options(
        self,
        timetable: TrainTimetable,
        blocked_windows: Optional[List[MaintenanceWindow]] = None,
        from_station_id: Optional[str] = None,
        max_options: int = 3
    ) -> List[RerouteOption]:
        options: List[RerouteOption] = []

        stops_sorted = sorted(timetable.stops, key=lambda s: s.sequence)
        if not stops_sorted:
            return options

        origin = from_station_id or stops_sorted[0].station_id
        destination = stops_sorted[-1].station_id
        original_lines = [timetable.line_id]

        origin_idx = next(
            (i for i, s in enumerate(stops_sorted) if s.station_id == origin), 0
        )

        first_leg_time = stops_sorted[origin_idx].scheduled_departure or stops_sorted[origin_idx].scheduled_arrival

        alternatives = self.find_alternative_routes(
            origin_station_id=origin,
            destination_station_id=destination,
            original_line_ids=original_lines,
            blocked_windows=blocked_windows,
            start_time=first_leg_time,
            max_routes=max_options
        )

        original_time = 0
        for i in range(origin_idx, len(stops_sorted) - 1):
            curr = stops_sorted[i]
            nxt = stops_sorted[i + 1]
            if curr.scheduled_departure and nxt.scheduled_arrival:
                original_time += int((nxt.scheduled_arrival - curr.scheduled_departure).total_seconds() / 60)

        for i, alt in enumerate(alternatives):
            extra_time = max(0, alt.estimated_time_minutes - original_time)
            extra_dist = alt.total_distance_km

            orig_station_ids = [s.station_id for s in stops_sorted[origin_idx:]]
            added_stops = [s for s in alt.path_stations if s not in orig_station_ids]
            removed_stops = [s for s in orig_station_ids if s not in alt.path_stations]

            options.append(RerouteOption(
                option_id=f"reroute_{timetable.timetable_id}_{i}",
                original_line_ids=original_lines,
                reroute_line_ids=alt.path_lines,
                diversion_station_id=origin,
                return_station_id=destination,
                extra_distance_km=round(extra_dist, 2),
                extra_time_minutes=extra_time,
                additional_stops=added_stops,
                removed_stops=removed_stops,
                affected_train_types=[timetable.train.train_type.value],
                description=(
                    f"经由{'→'.join(alt.path_lines)}绕行，"
                    f"增加{extra_time}分钟，额外{round(extra_dist, 1)}公里"
                )
            ))

        return options

    def evaluate_reroute_impact(
        self,
        option: RerouteOption,
        graph: TimetableGraph
    ) -> Dict[str, any]:
        affected_trains = 0
        potential_conflicts = 0

        for tt in graph.timetables.values():
            if tt.is_cancelled:
                continue
            for line_id in option.reroute_line_ids:
                if tt.line_id == line_id:
                    affected_trains += 1
                    break

        return {
            "option_id": option.option_id,
            "affected_trains_on_new_lines": affected_trains,
            "estimated_conflicts": potential_conflicts,
            "capacity_score": max(0, 10 - affected_trains)
        }

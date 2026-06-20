"""晚点传播可解释算法

核心思想：晚点传播是因果推理过程，每个晚点节点都可追溯其来源和传播路径。
算法基于有向无环图(DAG)建模晚点传播链，支持：
1. 单站晚点向后序车站的传播计算
2. 晚点对后续列车的级联影响分析
3. 晚点原因归因与传播路径可视化
4. 晚点恢复机会点识别
"""

from __future__ import annotations
from typing import List, Optional, Dict, Tuple, Set
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from collections import defaultdict
from enum import Enum

from app.domain.train import TrainTimetable, TimetableStop, TimetableGraph
from app.domain.infrastructure import RailwayNetwork


class DelayPropagationType(str, Enum):
    SELF = "self"
    STATION_DWELL = "station_dwell"
    SECTION_RUNNING = "section_running"
    EMU_CONNECTION = "emu_connection"
    CREW_CONNECTION = "crew_connection"
    TRACK_CONFLICT = "track_conflict"
    SECTION_CONFLICT = "section_conflict"
    MEET_OVERTAKE = "meet_overtake"


@dataclass
class DelayNode:
    """晚点节点 - 表示某列车在某站的晚点状态"""
    timetable_id: str
    station_id: str
    station_name: str
    train_number: str
    scheduled_arrival: Optional[datetime]
    scheduled_departure: Optional[datetime]
    actual_arrival: Optional[datetime]
    actual_departure: Optional[datetime]
    arrival_delay: int
    departure_delay: int
    is_source: bool = False
    source_reason: str = ""

    @property
    def effective_delay(self) -> int:
        return max(self.arrival_delay, self.departure_delay, 0)


@dataclass
class DelayEdge:
    """晚点传播边 - 表示晚点从一个节点传播到另一个节点"""
    from_timetable_id: str
    from_station_id: str
    to_timetable_id: str
    to_station_id: str
    propagation_type: DelayPropagationType
    propagated_delay_seconds: int
    explanation: str
    is_recoverable: bool = False
    recover_time_seconds: int = 0


@dataclass
class PropagationResult:
    """晚点传播计算结果"""
    nodes: Dict[str, DelayNode] = field(default_factory=dict)
    edges: List[DelayEdge] = field(default_factory=list)
    affected_timetable_ids: Set[str] = field(default_factory=set)
    affected_station_ids: Set[str] = field(default_factory=set)
    total_propagated_delay: int = 0
    max_depth: int = 0

    def get_node_key(self, timetable_id: str, station_id: str) -> str:
        return f"{timetable_id}:{station_id}"

    def get_node(self, timetable_id: str, station_id: str) -> Optional[DelayNode]:
        return self.nodes.get(self.get_node_key(timetable_id, station_id))

    def get_propagation_chain(self, timetable_id: str, station_id: str) -> List[DelayEdge]:
        """获取晚点传播链路（逆向追溯到源头）"""
        chain: List[DelayEdge] = []
        visited: Set[str] = set()

        def dfs(tt_id: str, st_id: str, depth: int = 0):
            if depth > 20:
                return
            key = f"{tt_id}:{st_id}"
            if key in visited:
                return
            visited.add(key)

            for edge in self.edges:
                if edge.to_timetable_id == tt_id and edge.to_station_id == st_id:
                    chain.append(edge)
                    dfs(edge.from_timetable_id, edge.from_station_id, depth + 1)

        dfs(timetable_id, station_id)
        return list(reversed(chain))

    def explain_delay(self, timetable_id: str, station_id: str) -> List[str]:
        """生成某列车某站晚点的可解释文本"""
        explanations: List[str] = []
        node = self.get_node(timetable_id, station_id)

        if not node:
            return ["无晚点记录"]

        if node.is_source:
            explanations.append(f"【源头晚点】列车{node.train_number}在{node.station_name}"
                                f"始发晚点{node.effective_delay}秒，原因: {node.source_reason}")
            return explanations

        chain = self.get_propagation_chain(timetable_id, station_id)
        if chain:
            for edge in chain:
                from_node = self.get_node(edge.from_timetable_id, edge.from_station_id)
                to_node = self.get_node(edge.to_timetable_id, edge.to_station_id)
                from_label = f"{from_node.train_number}@{from_node.station_name}" if from_node else edge.from_timetable_id
                to_label = f"{to_node.train_number}@{to_node.station_name}" if to_node else edge.to_timetable_id

                type_labels = {
                    DelayPropagationType.STATION_DWELL: "站停延续",
                    DelayPropagationType.SECTION_RUNNING: "区间运行",
                    DelayPropagationType.EMU_CONNECTION: "动车组接续",
                    DelayPropagationType.CREW_CONNECTION: "乘务组接续",
                    DelayPropagationType.TRACK_CONFLICT: "股道冲突等待",
                    DelayPropagationType.SECTION_CONFLICT: "区间冲突等待",
                    DelayPropagationType.MEET_OVERTAKE: "会让/越行等待",
                }
                type_label = type_labels.get(edge.propagation_type, edge.propagation_type.value)

                explanation = (f"[{type_label}] {from_label}晚点{edge.propagated_delay_seconds}秒"
                               f" → 传播至{to_label}")
                if edge.is_recoverable:
                    explanation += f"（可恢复，预计{edge.recover_time_seconds}秒后回归正点）"
                explanation += f": {edge.explanation}"
                explanations.append(explanation)

        return explanations or ["晚点原因待分析"]


class DelayPropagationEngine:
    """晚点传播引擎 - 可解释晚点传播算法实现"""

    MAX_PROPAGATION_DEPTH = 10
    MIN_DWELL_RECOVERY = 30
    SECTION_RECOVERY_RATIO = 0.3

    def __init__(self, network: RailwayNetwork):
        self.network = network

    def _apply_delay_to_stop(
        self,
        stop: TimetableStop,
        delay_seconds: int,
        apply_to_arrival: bool = True,
        apply_to_departure: bool = True
    ) -> TimetableStop:
        if delay_seconds <= 0:
            return stop

        delta = timedelta(seconds=delay_seconds)
        if stop.scheduled_arrival and apply_to_arrival:
            stop.actual_arrival = stop.scheduled_arrival + delta
        if stop.scheduled_departure and apply_to_departure:
            stop.actual_departure = stop.scheduled_departure + delta
        return stop

    def _calculate_station_self_propagation(
        self,
        timetable: TrainTimetable,
        stop: TimetableStop,
        arrival_delay: int,
        result: PropagationResult
    ) -> int:
        """计算站内晚点的自传播（到达晚点→出发晚点）"""
        if stop.is_pass:
            return arrival_delay

        scheduled_dwell = stop.dwell_time_seconds or 120
        actual_arrival = (stop.scheduled_arrival or stop.scheduled_departure) + timedelta(seconds=arrival_delay)

        min_required_dwell = stop.min_stop_seconds + (stop.shunting_seconds if stop.has_shunting else 0)
        recovery_margin = max(0, scheduled_dwell - min_required_dwell)
        recoverable = min(arrival_delay, recovery_margin)
        propagated = arrival_delay - recoverable

        if propagated > 0:
            node_key = result.get_node_key(timetable.timetable_id, stop.station_id)
            if node_key in result.nodes:
                result.nodes[node_key].departure_delay = propagated

            edge_key = result.get_node_key(timetable.timetable_id, stop.station_id)
            prev_stops = [s for s in timetable.stops if s.sequence < stop.sequence]
            if prev_stops:
                prev = max(prev_stops, key=lambda s: s.sequence)
                result.edges.append(DelayEdge(
                    from_timetable_id=timetable.timetable_id,
                    from_station_id=prev.station_id,
                    to_timetable_id=timetable.timetable_id,
                    to_station_id=stop.station_id,
                    propagation_type=DelayPropagationType.STATION_DWELL,
                    propagated_delay_seconds=propagated,
                    explanation=f"到达晚点{arrival_delay}秒，站停缓冲可消化{recoverable}秒，"
                                f"剩余{propagated}秒传播至出发",
                    is_recoverable=recoverable > 0,
                    recover_time_seconds=recoverable
                ))

        return propagated

    def _calculate_section_propagation(
        self,
        timetable: TrainTimetable,
        from_stop: TimetableStop,
        to_stop: TimetableStop,
        departure_delay: int,
        result: PropagationResult
    ) -> int:
        """计算区间运行中的晚点传播"""
        if not from_stop.scheduled_departure or not to_stop.scheduled_arrival:
            return departure_delay

        scheduled_run = int((to_stop.scheduled_arrival - from_stop.scheduled_departure).total_seconds())
        line = self.network.get_line(timetable.line_id)
        if line:
            from_st = line.get_station(from_stop.station_id)
            to_st = line.get_station(to_stop.station_id)
            if from_st and to_st:
                distance = abs(to_st.mileage - from_st.mileage)
                max_run = int(distance / timetable.train.max_speed * 3600)
                recovery_potential = max(0, scheduled_run - max_run)
                recoverable = min(departure_delay, int(recovery_potential * self.SECTION_RECOVERY_RATIO))
            else:
                recoverable = 0
        else:
            recoverable = 0

        propagated = departure_delay - recoverable

        if propagated > 0 or recoverable > 0:
            result.edges.append(DelayEdge(
                from_timetable_id=timetable.timetable_id,
                from_station_id=from_stop.station_id,
                to_timetable_id=timetable.timetable_id,
                to_station_id=to_stop.station_id,
                propagation_type=DelayPropagationType.SECTION_RUNNING,
                propagated_delay_seconds=propagated,
                explanation=f"出发晚点{departure_delay}秒，区间运行可追回{recoverable}秒，"
                            f"到达晚点{propagated}秒",
                is_recoverable=recoverable > 0,
                recover_time_seconds=recoverable
            ))

            to_node_key = result.get_node_key(timetable.timetable_id, to_stop.station_id)
            if to_node_key in result.nodes:
                result.nodes[to_node_key].arrival_delay = max(
                    result.nodes[to_node_key].arrival_delay, propagated
                )

        return propagated

    def _find_conflict_trains(
        self,
        graph: TimetableGraph,
        timetable: TrainTimetable,
        stop: TimetableStop,
        delay: int
    ) -> List[Tuple[TrainTimetable, TimetableStop, DelayPropagationType]]:
        """识别因冲突受晚点影响的其他列车"""
        affected = []
        if not stop.scheduled_departure:
            return affected

        delayed_departure = stop.scheduled_departure + timedelta(seconds=delay)

        for other_tt in graph.timetables.values():
            if other_tt.timetable_id == timetable.timetable_id:
                continue
            if other_tt.is_cancelled:
                continue

            other_stop = other_tt.get_stop(stop.station_id)
            if not other_stop:
                continue

            if other_stop.scheduled_arrival and stop.scheduled_departure:
                other_arr = other_stop.scheduled_arrival
                if (stop.scheduled_departure <= other_arr <= delayed_departure
                        and other_tt.train.priority >= timetable.train.priority):
                    affected.append((other_tt, other_stop, DelayPropagationType.TRACK_CONFLICT))

        return affected

    def propagate(
        self,
        graph: TimetableGraph,
        source_timetable_id: str,
        source_station_id: str,
        initial_delay_seconds: int,
        delay_reason: str = "",
        max_depth: int = MAX_PROPAGATION_DEPTH
    ) -> PropagationResult:
        """执行晚点传播计算

        算法步骤：
        1. 初始化源头晚点节点
        2. 对源头列车进行站内传播和区间传播（BFS遍历停站序列）
        3. 识别与源头列车冲突的其他列车
        4. 对受影响列车递归执行步骤2-3（深度受限）
        5. 构建传播有向图和解释文本
        """
        result = PropagationResult()
        if initial_delay_seconds <= 0:
            return result

        source_tt = graph.timetables.get(source_timetable_id)
        if not source_tt:
            return result

        source_stop = source_tt.get_stop(source_station_id)
        if not source_stop:
            return result

        def process_train(
            tt: TrainTimetable,
            start_stop: TimetableStop,
            start_delay: int,
            is_source: bool,
            depth: int,
            from_edge: Optional[DelayEdge] = None
        ):
            if depth > max_depth or start_delay <= 0:
                return

            stops_sorted = sorted(tt.stops, key=lambda s: s.sequence)
            start_idx = next(i for i, s in enumerate(stops_sorted) if s.station_id == start_stop.station_id)

            current_delay = start_delay
            for i in range(start_idx, len(stops_sorted)):
                stop = stops_sorted[i]
                node_key = result.get_node_key(tt.timetable_id, stop.station_id)

                actual_arrival = None
                actual_departure = None
                if stop.scheduled_arrival:
                    actual_arrival = stop.scheduled_arrival + timedelta(seconds=current_delay)
                if stop.scheduled_departure:
                    actual_departure = stop.scheduled_departure + timedelta(seconds=current_delay)

                node = DelayNode(
                    timetable_id=tt.timetable_id,
                    station_id=stop.station_id,
                    station_name=stop.station_name,
                    train_number=tt.train.train_number,
                    scheduled_arrival=stop.scheduled_arrival,
                    scheduled_departure=stop.scheduled_departure,
                    actual_arrival=actual_arrival,
                    actual_departure=actual_departure,
                    arrival_delay=current_delay if i > start_idx else (start_delay if is_source else current_delay),
                    departure_delay=current_delay,
                    is_source=is_source and i == start_idx,
                    source_reason=delay_reason if (is_source and i == start_idx) else ""
                )
                result.nodes[node_key] = node
                result.affected_timetable_ids.add(tt.timetable_id)
                result.affected_station_ids.add(stop.station_id)
                result.max_depth = max(result.max_depth, depth)

                if i == start_idx and not is_source and from_edge:
                    result.edges.append(from_edge)

                if not stop.is_pass:
                    current_delay = self._calculate_station_self_propagation(
                        tt, stop, current_delay, result
                    )

                if i < len(stops_sorted) - 1 and current_delay > 0:
                    next_stop = stops_sorted[i + 1]
                    current_delay = self._calculate_section_propagation(
                        tt, stop, next_stop, current_delay, result
                    )

                if current_delay <= 0:
                    break

            if current_delay > 0:
                result.total_propagated_delay += current_delay
                conflicts = self._find_conflict_trains(graph, tt, stops_sorted[-1], current_delay)
                for other_tt, other_stop, ptype in conflicts:
                    other_node_key = result.get_node_key(other_tt.timetable_id, other_stop.station_id)
                    if other_node_key in result.nodes:
                        continue

                    explanation = (
                        f"因列车{tt.train.train_number}晚点{current_delay}秒占用股道/区间，"
                        f"导致列车{other_tt.train.train_number}在{other_stop.station_name}待避"
                    )
                    edge = DelayEdge(
                        from_timetable_id=tt.timetable_id,
                        from_station_id=stops_sorted[-1].station_id,
                        to_timetable_id=other_tt.timetable_id,
                        to_station_id=other_stop.station_id,
                        propagation_type=ptype,
                        propagated_delay_seconds=current_delay,
                        explanation=explanation,
                        is_recoverable=False
                    )
                    process_train(other_tt, other_stop, current_delay, False, depth + 1, edge)

        process_train(source_tt, source_stop, initial_delay_seconds, True, 0)

        return result

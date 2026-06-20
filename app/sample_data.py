"""演示数据生成器 - 创建示例铁路路网与运行图数据"""

from __future__ import annotations
from typing import List
from datetime import datetime, timedelta

from app.domain.enums import (
    TrainType, TrackType, SignalSectionType, TrackDirection
)
from app.domain.infrastructure import (
    RailwayNetwork, RailwayLine, Station, Track, SignalSection
)
from app.domain.train import Train, TrainTimetable, TimetableStop, TimetableGraph


def create_demo_network() -> RailwayNetwork:
    """创建示例铁路路网：京沪高铁沿线简化模型"""
    network = RailwayNetwork(network_id="demo_network")

    line = RailwayLine(
        line_id="jinghu_highspeed",
        line_name="京沪高铁",
        line_code="JHH",
        start_mileage=0.0,
        end_mileage=1318.0,
        total_length_km=1318.0,
        max_speed=350,
        line_direction=TrackDirection.BIDIRECTIONAL
    )

    station_data = [
        ("st_beijing", "北京南", 0.0, True, True),
        ("st_tianjin", "天津南", 122.0, True, False),
        ("st_jinan", "济南西", 406.0, True, True),
        ("st_xuzhou", "徐州东", 688.0, True, False),
        ("st_nanjing", "南京南", 1018.0, True, True),
        ("st_shanghai", "上海虹桥", 1318.0, True, True),
    ]

    for sid, sname, mileage, is_major, is_junc in station_data:
        station = Station(
            station_id=sid,
            station_name=sname,
            station_code=sname,
            mileage=mileage,
            is_major_station=is_major,
            is_junction=is_junc,
            min_stop_time_seconds=120 if is_major else 90
        )

        track_configs = [
            (f"{sid}_t1", "1道", TrackType.ARRIVAL_DEPARTURE, TrackDirection.DOWN, True),
            (f"{sid}_t2", "2道", TrackType.ARRIVAL_DEPARTURE, TrackDirection.UP, True),
            (f"{sid}_t3", "3道", TrackType.ARRIVAL_DEPARTURE, TrackDirection.BIDIRECTIONAL, True),
            (f"{sid}_t4", "4道", TrackType.PASSING, TrackDirection.BIDIRECTIONAL, True),
        ]
        if is_major:
            track_configs.extend([
                (f"{sid}_t5", "5道", TrackType.ARRIVAL_DEPARTURE, TrackDirection.BIDIRECTIONAL, True),
                (f"{sid}_t6", "6道", TrackType.MARSHALLING, TrackDirection.BIDIRECTIONAL, False),
                (f"{sid}_t7", "检修线", TrackType.MAINTENANCE, TrackDirection.BIDIRECTIONAL, False),
            ])

        for tid, tname, ttype, tdir, can_emu in track_configs:
            station.tracks.append(Track(
                track_id=tid,
                track_name=tname,
                track_type=ttype,
                station_id=sid,
                direction=tdir,
                effective_length_m=650 if ttype == TrackType.ARRIVAL_DEPARTURE else
                                  850 if ttype == TrackType.MARSHALLING else 450,
                allowed_train_types=[
                    TrainType.HIGH_SPEED_PASSENGER.value,
                    TrainType.MOTOR_TRAIN_UNIT.value,
                    TrainType.NORMAL_PASSENGER.value
                ],
                is_active=True,
                can_emu_connect=can_emu
            ))

        for i in range(2):
            station.signal_sections.append(SignalSection(
                section_id=f"{sid}_route_in_{i+1}",
                section_name=f"进站信号机{i+1}",
                section_type=SignalSectionType.STATION_ROUTE,
                station_id=sid,
                start_mileage=mileage - 0.5,
                end_mileage=mileage,
                length_km=0.5,
                max_speed=80,
                direction=TrackDirection.BIDIRECTIONAL
            ))

        line.stations.append(station)

    for i in range(len(station_data) - 1):
        from_sid, from_name, from_m, _, _ = station_data[i]
        to_sid, to_name, to_m, _, _ = station_data[i + 1]
        dist = to_m - from_m

        num_segments = max(2, int(dist / 20))
        seg_length = dist / num_segments
        for j in range(num_segments):
            seg_start = from_m + j * seg_length
            seg_end = from_m + (j + 1) * seg_length
            line.signal_sections.append(SignalSection(
                section_id=f"sec_jinghu_{i}_{j}",
                section_name=f"{from_name}-{to_name}区间{j+1}",
                section_type=SignalSectionType.AUTOMATIC_BLOCK,
                start_mileage=seg_start,
                end_mileage=seg_end,
                length_km=round(seg_length, 2),
                max_speed=350,
                direction=TrackDirection.BIDIRECTIONAL
            ))

    line2 = RailwayLine(
        line_id="jinghu_ordinary",
        line_name="京沪普速",
        line_code="JHP",
        start_mileage=0.0,
        end_mileage=1463.0,
        total_length_km=1463.0,
        max_speed=160,
        line_direction=TrackDirection.BIDIRECTIONAL
    )
    ordinary_stations = [
        ("st_beijing_orig", "北京", 0.0, True),
        ("st_jinan_orig", "济南", 495.0, True),
        ("st_nanjing_orig", "南京", 1161.0, True),
        ("st_shanghai_orig", "上海", 1463.0, True),
    ]
    for sid, sname, mileage, is_major in ordinary_stations:
        station = Station(
            station_id=sid, station_name=sname, station_code=sname,
            mileage=mileage, is_major_station=is_major,
            min_stop_time_seconds=180
        )
        for t in range(1, 6):
            station.tracks.append(Track(
                track_id=f"{sid}_t{t}", track_name=f"{t}道",
                track_type=TrackType.ARRIVAL_DEPARTURE, station_id=sid,
                direction=TrackDirection.BIDIRECTIONAL,
                effective_length_m=850,
                allowed_train_types=[
                    TrainType.NORMAL_PASSENGER.value,
                    TrainType.FAST_PASSENGER.value,
                    TrainType.FREIGHT.value
                ],
                is_active=True
            ))
        line2.stations.append(station)

    network.lines["jinghu_highspeed"] = line
    network.lines["jinghu_ordinary"] = line2
    return network


def create_demo_trains() -> List[Train]:
    """创建示例列车数据"""
    trains = []

    emu_trains = [
        ("G101", TrainType.MOTOR_TRAIN_UNIT, 350, "CRH380A-001"),
        ("G102", TrainType.MOTOR_TRAIN_UNIT, 350, "CRH380A-002"),
        ("G103", TrainType.HIGH_SPEED_PASSENGER, 350, "CR400AF-001"),
        ("G104", TrainType.HIGH_SPEED_PASSENGER, 350, "CR400BF-001"),
    ]
    for num, ttype, speed, emu_id in emu_trains:
        trains.append(Train(
            train_id=f"train_{num}", train_number=num,
            train_type=ttype, length_m=420, max_speed=speed,
            is_emu=True, emu_id=emu_id, priority=2,
            origin_station_id="st_beijing", destination_station_id="st_shanghai"
        ))

    normal_trains = [
        ("D301", TrainType.NORMAL_PASSENGER, 200),
        ("K101", TrainType.FAST_PASSENGER, 120),
        ("1461", TrainType.NORMAL_PASSENGER, 100),
    ]
    for num, ttype, speed in normal_trains:
        trains.append(Train(
            train_id=f"train_{num}", train_number=num,
            train_type=ttype, length_m=550, max_speed=speed,
            is_emu=False, priority=5,
            origin_station_id="st_beijing_orig", destination_station_id="st_shanghai_orig"
        ))

    freight_trains = [
        ("HXD1001", TrainType.FREIGHT, 80),
        ("HXD2001", TrainType.HEAVY_FREIGHT, 60),
    ]
    for num, ttype, speed in freight_trains:
        trains.append(Train(
            train_id=f"train_{num}", train_number=num,
            train_type=ttype, length_m=1200, max_speed=speed,
            is_emu=False, priority=8,
            origin_station_id="st_beijing_orig", destination_station_id="st_shanghai_orig"
        ))

    return trains


def create_demo_timetable(
    base_time: datetime,
    trains: List[Train],
    network: RailwayNetwork
) -> TimetableGraph:
    """创建示例运行图"""
    graph = TimetableGraph(
        graph_id="demo_graph",
        graph_name="京沪线日间运行图",
        start_time=base_time,
        end_time=base_time + timedelta(hours=12)
    )

    hs_line = network.get_line("jinghu_highspeed")
    hs_stations = hs_line.get_stations_sorted() if hs_line else []

    for idx, train in enumerate(trains[:4]):
        stops: List[TimetableStop] = []
        current_time = base_time + timedelta(minutes=idx * 30)

        for seq, station in enumerate(hs_stations):
            is_origin = seq == 0
            is_dest = seq == len(hs_stations) - 1

            arr_time = current_time if not is_origin else None
            if seq > 0:
                prev_st = hs_stations[seq - 1]
                distance = station.mileage - prev_st.mileage
                run_minutes = max(15, int(distance / train.max_speed * 60) + 5)
                current_time = current_time + timedelta(minutes=run_minutes)
                arr_time = current_time

            dep_time = None
            if not is_dest:
                dwell = 5 if station.is_major_station else 2
                dep_time = current_time + timedelta(minutes=dwell)

            stop = TimetableStop(
                station_id=station.station_id,
                station_name=station.station_name,
                sequence=seq + 1,
                scheduled_arrival=arr_time,
                scheduled_departure=dep_time,
                planned_track_id=f"{station.station_id}_t1" if train.train_number.endswith("1") else f"{station.station_id}_t2",
                is_origin=is_origin,
                is_destination=is_dest,
                min_stop_seconds=station.min_stop_time_seconds,
                has_shunting=is_dest and idx == 0,
                shunting_seconds=600 if (is_dest and idx == 0) else 0
            )
            stops.append(stop)

            if dep_time:
                current_time = dep_time

        tt = TrainTimetable(
            timetable_id=f"tt_{train.train_number}",
            train=train,
            line_id="jinghu_highspeed",
            stops=stops,
            original_route_line_ids=["jinghu_highspeed"]
        )
        graph.add_timetable(tt)

    ord_line = network.get_line("jinghu_ordinary")
    ord_stations = ord_line.get_stations_sorted() if ord_line else []

    for idx, train in enumerate(trains[4:7]):
        stops: List[TimetableStop] = []
        current_time = base_time + timedelta(minutes=idx * 60 + 15)

        for seq, station in enumerate(ord_stations):
            is_origin = seq == 0
            is_dest = seq == len(ord_stations) - 1

            arr_time = current_time if not is_origin else None
            if seq > 0:
                prev_st = ord_stations[seq - 1]
                distance = station.mileage - prev_st.mileage
                run_minutes = max(60, int(distance / train.max_speed * 60) + 10)
                current_time = current_time + timedelta(minutes=run_minutes)
                arr_time = current_time

            dep_time = None
            if not is_dest:
                dwell = 15 if station.is_major_station else 8
                dep_time = current_time + timedelta(minutes=dwell)

            stop = TimetableStop(
                station_id=station.station_id,
                station_name=station.station_name,
                sequence=seq + 1,
                scheduled_arrival=arr_time,
                scheduled_departure=dep_time,
                planned_track_id=f"{station.station_id}_t1",
                is_origin=is_origin,
                is_destination=is_dest,
                min_stop_seconds=station.min_stop_time_seconds
            )
            stops.append(stop)

            if dep_time:
                current_time = dep_time

        tt = TrainTimetable(
            timetable_id=f"tt_{train.train_number}",
            train=train,
            line_id="jinghu_ordinary",
            stops=stops,
            original_route_line_ids=["jinghu_ordinary"]
        )
        graph.add_timetable(tt)

    return graph

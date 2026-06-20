from enum import Enum


class TrainType(str, Enum):
    HIGH_SPEED_PASSENGER = "high_speed_passenger"
    NORMAL_PASSENGER = "normal_passenger"
    FAST_PASSENGER = "fast_passenger"
    FREIGHT = "freight"
    HEAVY_FREIGHT = "heavy_freight"
    OVERSIZE_FREIGHT = "oversize_freight"
    MOTOR_TRAIN_UNIT = "motor_train_unit"
    SHUNTING = "shunting"


class TrackType(str, Enum):
    ARRIVAL_DEPARTURE = "arrival_departure"
    MARSHALLING = "marshalling"
    MAINTENANCE = "maintenance"
    PASSING = "passing"
    LOCOMOTIVE = "locomotive"
    FREIGHT_LOADING = "freight_loading"


class SignalSectionType(str, Enum):
    AUTOMATIC_BLOCK = "automatic_block"
    SEMI_AUTOMATIC_BLOCK = "semi_automatic_block"
    STATION_ROUTE = "station_route"
    SHUNTING_ROUTE = "shunting_route"


class OperationType(str, Enum):
    ARRIVAL = "arrival"
    DEPARTURE = "departure"
    PASS = "pass"
    MEET = "meet"
    OVERTAKE = "overtake"
    SHUNTING = "shunting"
    MAINTENANCE = "maintenance"


class TrackDirection(str, Enum):
    UP = "up"
    DOWN = "down"
    BIDIRECTIONAL = "bidirectional"


class ConflictPriority(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DelaySeverity(str, Enum):
    NONE = "none"
    MINOR = "minor"
    MODERATE = "moderate"
    SEVERE = "severe"
    EXTREME = "extreme"

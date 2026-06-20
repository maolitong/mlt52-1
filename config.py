from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    app_name: str = "铁路列车运行图与股道占用调度系统"
    debug: bool = True
    default_timezone: str = "Asia/Shanghai"
    max_delay_propagation_depth: int = 10
    conflict_detection_priority: list[str] = [
        "passenger_over_freight",
        "high_speed_over_normal",
        "scheduled_over_extra",
        "earlier_over_later"
    ]

    class Config:
        env_file = ".env"


settings = Settings()

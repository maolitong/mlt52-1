"""铁路列车运行图与股道占用调度系统 - FastAPI主入口"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime

from config import settings

from app.api.demo_routes import router as demo_router
from app.api.graph_routes import router as graph_router
from app.api.adjustment_routes import router as adjustment_router
from app.api.maintenance_routes import router as maintenance_router
from app.api.metrics_routes import router as metrics_router

app = FastAPI(
    title=settings.app_name,
    description="""
## 铁路列车运行图与股道占用调度演示后端系统

### 模块架构
- **运行图域 (domain)**: 线路/车站/股道/信号区段/列车/时刻表模型
- **占线检查引擎 (occupancy_engine)**: 闭塞区间/进路/施工封锁占位检查
- **股道分配求解 (track_allocation)**: 能力约束/动车组接续/调车作业分配算法
- **调整事件处理 (adjustment)**: 晚点传播可解释算法/加开停运变更径路/冲突检测优先级
- **施工天窗 (maintenance)**: 时段封锁管理/绕行方案生成
- **指标报表 (metrics)**: 正点率/股道利用率/瓶颈区段统计

### 核心算法说明
1. **晚点传播**: 基于有向无环图(DAG)建模传播链，支持站停缓冲消化、区间运行追回、动车组接续冲突等传播类型，每个晚点节点均可追溯传播路径
2. **冲突检测优先级**: 客优货让 → 高速优先 → 图定优先 → 先到先得 → 动车组接续保护
3. **股道分配**: 多目标贪心评分算法，综合类型匹配、时间空闲、方向兼容、类型偏好等约束
    """,
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(demo_router)
app.include_router(graph_router)
app.include_router(adjustment_router)
app.include_router(maintenance_router)
app.include_router(metrics_router)


@app.get("/", tags=["系统"])
def root():
    """系统健康检查"""
    return {
        "name": settings.app_name,
        "version": "1.0.0",
        "status": "running",
        "timestamp": datetime.now().isoformat(),
        "modules": [
            "domain - 运行图域模型",
            "occupancy_engine - 占线检查引擎",
            "track_allocation - 股道分配求解",
            "adjustment - 调整事件处理",
            "maintenance - 施工天窗",
            "metrics - 指标报表"
        ],
        "docs": {
            "swagger": "/docs",
            "redoc": "/redoc"
        }
    }


@app.get("/health", tags=["系统"])
def health_check():
    """健康检查"""
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


@app.get("/api/algorithm-explanation", tags=["系统"])
def get_algorithm_explanation():
    """获取核心算法说明"""
    return {
        "delay_propagation": {
            "name": "可解释晚点传播算法",
            "description": "基于有向无环图(DAG)建模晚点传播因果链",
            "steps": [
                "1. 初始化源头晚点节点（列车+车站）",
                "2. 站内传播：到达晚点经站停缓冲消化后传播至出发",
                "3. 区间传播：出发晚点在区间运行中可部分追回",
                "4. 跨列车传播：识别股道/区间冲突导致的待避晚点",
                "5. 递归传播至受影响列车（深度受限）",
                "6. 构建传播DAG与解释文本"
            ],
            "propagation_types": {
                "station_dwell": "站停延续晚点 - 到达晚点经站停时间缓冲后传播至出发",
                "section_running": "区间运行晚点 - 出发晚点在区间运行中可部分加速追回",
                "emu_connection": "动车组接续晚点 - 同车底接续导致的出发晚点",
                "track_conflict": "股道冲突等待 - 高优先级列车占用导致低优先级列车待避",
                "section_conflict": "区间冲突等待 - 闭塞区间追踪间隔不足导致的等待",
                "meet_overtake": "会让/越行等待 - 图定会让或越行导致的等待"
            },
            "recovery_mechanisms": [
                "站停缓冲消化：实际停站时间大于最小停站时间的部分可抵消到达晚点",
                "区间运行追回：实际运行时间小于图定运行时间的部分可追回出发晚点",
                "冲突优先级消解：按客优货让等规则确定待避方"
            ]
        },
        "conflict_detection_priority": {
            "name": "冲突检测与消解优先级",
            "priority_order": [
                {"rule": "passenger_over_freight", "name": "客优货让", "description": "客运列车优先级高于货运列车"},
                {"rule": "high_speed_over_normal", "name": "高速优先", "description": "高速/动车组优先级高于普速列车"},
                {"rule": "scheduled_over_extra", "name": "图定优先", "description": "图定列车优先级高于加开临客"},
                {"rule": "earlier_over_later", "name": "先到先得", "description": "同优先级下列车按到达顺序确定优先权"},
                {"rule": "emu_connection_protected", "name": "接续保护", "description": "有动车组接续任务的列车优先通行"}
            ],
            "resolution_strategies": [
                "delay_low_priority: 低优先级列车延迟待避",
                "change_track: 重新分配股道",
                "reroute: 变更运行径路",
                "cancel_low_priority: 停运低优先级列车",
                "speed_adjustment: 运行速度调整"
            ]
        },
        "track_allocation": {
            "name": "股道分配多目标评分算法",
            "constraints": {
                "hard": [
                    "股道类型与列车类型兼容",
                    "股道有效长度满足列车长度",
                    "时间窗口无占用冲突",
                    "超限列车必须使用超限专用股道"
                ],
                "soft": [
                    "运行方向匹配",
                    "到发线优先于通过线",
                    "有调车作业优先使用编组线",
                    "动车组优先使用支持接续的股道",
                    "股道有效长度有充足余量"
                ]
            },
            "algorithm": "对候选股道按硬约束筛选后进行软约束评分，选择综合评分最高的股道"
        },
        "passenger_freight_difference": {
            "客运优先规则": [
                "正点率考核权重更高（5分钟判定晚点vs货运30分钟）",
                "冲突时客运列车优先通过",
                "固定使用到发线，不得占用货运装卸线",
                "动车组接续计划严格保护"
            ],
            "货运特殊规则": [
                "超限列车需使用超限专用股道和指定径路",
                "重载列车对股道有效长度要求更高",
                "允许占用编组线进行调车作业",
                "正点率标准相对宽松"
            ]
        }
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

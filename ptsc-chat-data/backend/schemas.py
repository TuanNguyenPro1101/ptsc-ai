from pydantic import BaseModel, Field
from typing import Literal, Optional, Any

class EntityResolution(BaseModel):
    raw_input: str
    canonical: str
    entity_type: Literal["project", "contract", "customer", "asset"]
    confidence: float
    resolution_method: Literal["alias", "fuzzy", "exact"]

class ActionItem(BaseModel):
    title: str
    type: Literal["task", "alert", "report"]
    priority: Literal["high", "medium", "low"]
    target_id: Optional[str] = None

class InsightResponse(BaseModel):
    summary: str
    trends: list[str]
    anomalies: list[str]
    causes: list[str]
    actions: list[ActionItem]
    confidence: float
    data_sources: list[str]

class ChartConfig(BaseModel):
    type: Literal["line", "bar", "pie", "combo", "area"]
    x_key: str
    y_keys: list[str]
    title: str
    description: str
    colors: list[str]

class QueryResponse(BaseModel):
    question: str
    sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    charts: list[ChartConfig]
    chart_config: Optional[ChartConfig] = None
    insight: InsightResponse
    entity_resolutions: list[EntityResolution]
    cached: bool
    latency_ms: int

class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    session_id: str = Field(..., min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")

class TaskRequest(BaseModel):
    action: ActionItem

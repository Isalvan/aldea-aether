"""Contratos Pydantic v2 compartidos para el mundo, habitantes, inferencia y API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

# Tipos literales compartidos
TileType = Literal[
    "grass",
    "path",
    "water",
    "tree",
    "rock",
    "house",
    "work_zone",
    "plaza",
    "farm",
    "forest_resource",
    "tavern",
    "granary",
    "town_hall",
    "watchtower",
    "construction",
]

ZoneType = Literal[
    "house",
    "work_zone",
    "plaza",
    "food_source",
    "resource_source",
    "tavern",
    "granary",
    "town_hall",
    "watchtower",
]

BuildingType = Literal[
    "tavern",
    "granary",
    "town_hall",
    "watchtower",
    "house",
    "work_zone",
]

ResourceType = Literal[
    "food",
    "wood",
    "stone",
    "herbs",
    "craft",
    "bread",
    "remedy",
    "tools",
    "weapons",
]

ActionType = Literal[
    "walk",
    "eat",
    "sleep",
    "work",
    "gather",
    "talk",
    "trade",
    "wait",
    "build",
    "run_for_mayor",
    "vote",
    "propose_law",
    "decree",
]

RegimeType = Literal["democracy", "oligarchy", "dictatorship", "anarchy"]

LawKind = Literal[
    "tax",
    "rationing",
    "construction",
    "regime_change",
    "welfare",
    "security",
    "custom",
]

ActionStatus = Literal["idle", "in_progress", "completed", "cancelled", "failed"]

DecisionSource = Literal["ollama", "rules_demo", "engine_fallback"]

EventType = Literal[
    "action",
    "conversation",
    "trade",
    "decision",
    "system",
    "social",
    "world",
]

DayPhase = Literal["dawn", "morning", "afternoon", "evening", "night"]

WeatherType = Literal["sunny", "cloudy", "rain", "storm", "heatwave"]

SeasonType = Literal["spring", "summer", "autumn", "winter"]

ScarcityLevel = Literal["normal", "low", "scarce"]

ConversationType = Literal["one_on_one", "group"]

AdminInterventionKind = Literal[
    "festival",
    "merchant_visit",
    "storm",
    "bountiful_harvest",
    "whisper",
    "announcement",
    "trigger_election",
]

InferenceStatus = Literal["connected", "unavailable", "demo_mode"]

InferenceMode = Literal["ollama", "demo"]

ControlAction = Literal[
    "pause",
    "resume",
    "set_speed",
    "reset_world",
    "set_inference_mode",
]

WSMessageType = Literal[
    "world_snapshot",
    "tick_update",
    "event",
    "metrics",
    "control_ack",
    "daily_summary",
    "error",
]


class Position(BaseModel):
    x: int
    y: int

    def distance_to(self, other: Position) -> int:
        return abs(self.x - other.x) + abs(self.y - other.y)


class MapZone(BaseModel):
    id: str
    name: str
    zone_type: ZoneType
    x: int
    y: int
    width: int
    height: int
    owner_id: str | None = None

    @property
    def center(self) -> Position:
        return Position(x=self.x + self.width // 2, y=self.y + self.height // 2)


class ResourceNode(BaseModel):
    id: str
    name: str
    resource_type: ResourceType
    position: Position
    amount: int = Field(ge=0)
    max_amount: int = Field(ge=1)
    regen_rate: float = Field(default=0.2, ge=0.0)


class WorldMap(BaseModel):
    width: int
    height: int
    seed: int
    tiles: list[list[TileType]]
    zones: list[MapZone]
    resource_nodes: list[ResourceNode]


class VillagerAppearance(BaseModel):
    skin_tone: str
    hair_color: str
    shirt_color: str
    pants_color: str
    accessory: str | None = None


class VillagerNeeds(BaseModel):
    """Necesidades de 0 (crítico) a 100 (plenamente satisfecho)."""

    hunger: float = Field(default=80.0, ge=0.0, le=100.0)
    energy: float = Field(default=85.0, ge=0.0, le=100.0)
    social: float = Field(default=70.0, ge=0.0, le=100.0)


class ActiveAction(BaseModel):
    action: ActionType
    status: ActionStatus = "in_progress"
    target_id: str | None = None
    target_position: Position | None = None
    path: list[Position] = Field(default_factory=list)
    started_tick: int = 0
    duration_ticks: int = Field(default=1, ge=1)
    remaining_ticks: int = Field(default=1, ge=0)
    speech: str | None = None
    intention: str | None = None
    trade_give_resource: ResourceType | None = None
    trade_give_amount: int = Field(default=0, ge=0)
    trade_receive_resource: ResourceType | None = None
    trade_receive_amount: int = Field(default=0, ge=0)
    trade_coins: int = Field(default=0, ge=0)
    building_type: BuildingType | None = None
    law_title: str | None = None
    law_kind: LawKind | None = None
    source: DecisionSource = "rules_demo"


class Relationship(BaseModel):
    villager_id: str
    target_id: str
    affinity: float = Field(default=0.0, ge=-100.0, le=100.0)
    trust: float = Field(default=0.0, ge=-100.0, le=100.0)
    interactions_count: int = Field(default=0, ge=0)
    last_interaction_tick: int = Field(default=0, ge=0)
    summary: str = ""


class Memory(BaseModel):
    id: str
    owner_id: str
    tick: int
    day: int
    time_str: str
    participants: list[str] = Field(default_factory=list)
    importance: int = Field(default=5, ge=1, le=10)
    description: str
    is_private: bool = False


class Villager(BaseModel):
    id: str
    name: str
    role: str
    personality: list[str]
    backstory: str
    appearance: VillagerAppearance
    position: Position
    home_id: str
    home_position: Position
    needs: VillagerNeeds
    inventory: dict[ResourceType, int]
    coins: int = Field(default=10, ge=0)
    mood: float = Field(default=70.0, ge=0.0, le=100.0)
    mood_label: str = "sereno"
    dynamic_traits: list[str] = Field(default_factory=list)
    goals: list[str]
    preferences: list[str]
    current_activity: str = "Observando la aldea"
    current_action: ActiveAction | None = None
    last_decision_tick: int = 0
    next_decision_tick: int = 0
    last_intention: str = ""
    last_speech: str = ""
    decision_source: DecisionSource = "rules_demo"
    pending_decision: bool = False
    active_conversation_with: str | None = None
    conversation_type: ConversationType | None = None
    conversation_participants: list[str] = Field(default_factory=list)
    conversation_turns_left: int = 0
    last_heard_speech: str | None = None


class LLMDecision(BaseModel):
    """Respuesta estructurada esperada del modelo local o del motor de reglas."""

    action: ActionType
    target_id: str | None = None
    target_position: Position | None = None
    speech: str | None = None
    intention: str = ""
    trade_give_resource: ResourceType | None = None
    trade_give_amount: int = Field(default=0, ge=0)
    trade_receive_resource: ResourceType | None = None
    trade_receive_amount: int = Field(default=0, ge=0)
    trade_coins: int = Field(default=0, ge=0)
    building_type: BuildingType | None = None
    law_title: str | None = None
    law_kind: LawKind | None = None


class ConstructionProject(BaseModel):
    id: str
    building_type: BuildingType
    name: str
    x: int
    y: int
    width: int = 3
    height: int = 2
    wood_needed: int = Field(default=4, ge=1)
    wood_have: int = Field(default=0, ge=0)
    stone_needed: int = Field(default=3, ge=0)
    stone_have: int = Field(default=0, ge=0)
    completed: bool = False
    started_by: str | None = None


class Law(BaseModel):
    id: str
    title: str
    description: str
    kind: LawKind = "custom"
    enacted_day: int
    enacted_by: str | None = None
    active: bool = True


class Proposal(BaseModel):
    id: str
    title: str
    description: str
    kind: LawKind = "custom"
    author_id: str
    author_name: str
    created_day: int
    votes_for: list[str] = Field(default_factory=list)
    votes_against: list[str] = Field(default_factory=list)
    status: Literal["open", "passed", "rejected"] = "open"


class PoliticsState(BaseModel):
    regime: RegimeType = "democracy"
    mayor_id: str | None = None
    mayor_name: str | None = None
    next_election_day: int | None = 14
    election_active: bool = False
    candidates: list[str] = Field(default_factory=list)
    votes: dict[str, str] = Field(default_factory=dict)
    laws: list[Law] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    active_construction: ConstructionProject | None = None
    tax_rate: int = Field(default=0, ge=0, le=5)
    rationing_active: bool = False


class EnvironmentState(BaseModel):
    weather: WeatherType = "sunny"
    season: SeasonType = "spring"
    temperature_c: int = 20
    scarcity_level: ScarcityLevel = "normal"
    active_banner: str | None = None


class AdminInterventionRequest(BaseModel):
    kind: AdminInterventionKind
    target_villager_id: str | None = None
    message: str | None = None


class DecisionRequestContext(BaseModel):
    """Contexto acotado que el motor entrega al servicio de inferencia."""

    villager_id: str
    tick: int
    day: int
    time_str: str
    day_phase: DayPhase
    environment: EnvironmentState = Field(default_factory=EnvironmentState)
    politics: PoliticsState = Field(default_factory=PoliticsState)
    market_prices: dict[str, int] = Field(default_factory=dict)
    active_conversation: dict[str, Any] | None = None
    identity: dict[str, Any]
    status: dict[str, Any]
    surroundings: dict[str, Any]
    memories: list[Memory]
    relationships: list[Relationship]
    available_actions: list[dict[str, Any]]


class WorldClock(BaseModel):
    tick: int = 0
    day: int = 1
    hour: int = 7
    minute: int = 0
    time_str: str = "07:00"
    day_phase: DayPhase = "morning"
    paused: bool = False
    speed: float = Field(default=1.0, ge=0.25, le=8.0)


class WorldEvent(BaseModel):
    id: str
    tick: int
    day: int
    time_str: str
    event_type: EventType
    actor_id: str | None = None
    target_id: str | None = None
    description: str
    speech: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class InferenceMetrics(BaseModel):
    status: InferenceStatus = "demo_mode"
    model: str = "qwen3:4b-instruct"
    mode: InferenceMode = "ollama"
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    fallback_decisions: int = 0
    pending_decisions: int = 0
    avg_latency_ms: float = 0.0
    last_latency_ms: float = 0.0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    error_rate: float = 0.0
    last_error: str | None = None


class DailySummary(BaseModel):
    day: int
    tick: int
    headline: str
    summary: str
    highlights: list[str] = Field(default_factory=list)
    stats: dict[str, int] = Field(default_factory=dict)
    source: DecisionSource = "rules_demo"


class WorldState(BaseModel):
    world_id: str = "aldea-aether"
    name: str = "Aldea Aether"
    seed: int
    clock: WorldClock
    world_map: WorldMap
    villagers: list[Villager]
    global_resources: dict[ResourceType, int]
    market_prices: dict[str, int] = Field(
        default_factory=lambda: {
            "food": 3,
            "wood": 2,
            "stone": 3,
            "herbs": 3,
            "craft": 5,
            "bread": 5,
            "remedy": 6,
            "tools": 8,
            "weapons": 10,
        }
    )
    environment: EnvironmentState = Field(default_factory=EnvironmentState)
    politics: PoliticsState = Field(default_factory=PoliticsState)
    recent_events: list[WorldEvent] = Field(default_factory=list)
    daily_summaries: list[DailySummary] = Field(default_factory=list)
    inference_metrics: InferenceMetrics = Field(default_factory=InferenceMetrics)


class VillagerDetail(BaseModel):
    villager: Villager
    relationships: list[Relationship]
    memories: list[Memory]
    recent_events: list[WorldEvent]


class ControlCommand(BaseModel):
    action: ControlAction
    speed: float | None = Field(default=None, ge=0.25, le=8.0)
    seed: int | None = None
    inference_mode: InferenceMode | None = None


class SaveSlot(BaseModel):
    id: str
    name: str
    world_name: str
    seed: int
    day: int
    time_str: str
    tick: int
    population: int
    saved_at: str
    size_bytes: int


class CreateSaveRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class WSMessage(BaseModel):
    type: WSMessageType
    payload: dict[str, Any]

"""Contratos Pydantic v2 compartidos para el mundo, habitantes, inferencia y API."""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field, model_validator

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
    "fountain",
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
    "give",
    "ask",
    "promise",
    "take",
    "teach",
    "follow",
    "refuse",
    "found_group",
    "join_group",
    "leave_group",
    "invent",
    "attack",
    "hunt",
    "heal",
    "court",
    "break_up",
    "fell_tree",
    "demolish",
]

# Piezas con las que se componen metas y acciones inventadas
StepKind = Literal[
    "go",
    "gather",
    "craft",
    "build",
    "talk",
    "give",
    "ask",
    "promise",
    "take",
    "teach",
    "follow",
    "refuse",
    "found_group",
    "join_group",
    "leave_group",
    "propose_norm",
    "run_for_mayor",
    "attack",
    "hunt",
    "heal",
    "court",
    "break_up",
    "fell_tree",
    "demolish",
]

SkillType = Literal["gathering", "crafting", "baking", "healing", "smithing"]

GroupKind = Literal["guild", "family", "faction", "business"]

RefusalKind = Literal["work", "tax", "trade"]

NormTrigger = Literal[
    "steal", "break_promise", "refuse_help", "refuse_work", "carry_weapons", "help",
    "assault", "vandalism",
]

AnimalSpecies = Literal[
    "rabbit", "pheasant", "fox", "goat", "deer", "boar", "wolf", "bear"
]

AnimalState = Literal["wandering", "fleeing", "hunting"]

NormEffect = Literal["fine", "compensate", "shame", "expel", "reward"]

MemoryKind = Literal["fact", "rumor", "opinion", "reflection"]

RegimeType = Literal["democracy", "oligarchy", "dictatorship", "anarchy"]

LawKind = Literal[
    "tax",
    "rationing",
    "construction",
    "regime_change",
    "welfare",
    "security",
    "custom",
    "norm",
]

ActionStatus = Literal["idle", "in_progress", "completed", "cancelled", "failed"]

DecisionSource = Literal["ollama", "rules_demo", "engine_fallback", "plan"]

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
    # Trabajo acumulado para derribarlo y quién ha puesto el hombro
    demolition_work: int = 0
    demolition_workers: list[str] = Field(default_factory=list)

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
    # Sube con cada cambio de casillas o zonas
    revision: int = 0
    # Casillas taladas y contadores del límite del bosque
    cleared: list[tuple[int, int]] = Field(default_factory=list)
    initial_trees: int = 0
    felled_day: int = 0
    felled_today: int = 0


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


class NormRule(BaseModel):
    """Regla «quien haga X, consecuencia Y», compuesta solo de piezas del catálogo."""

    trigger: NormTrigger
    effect: NormEffect = "fine"
    amount: int = Field(default=2, ge=0, le=10)
    scope_group_id: str | None = None

    @model_validator(mode="after")
    def _coherent(self) -> NormRule:
        # Solo se premia ayudar, y ayudar solo puede premiarse
        if self.trigger == "help":
            self.effect = "reward"
        elif self.effect == "reward":
            self.effect = "fine"
        return self


class PrimitiveParams(BaseModel):
    """Parámetros comunes a decisiones, acciones en curso y pasos de un plan."""

    resource: ResourceType | None = None
    # En las metas es un total a reunir y puede superar lo que se maneja de una vez
    amount: int = Field(default=0, ge=0, le=9999)
    coins: int = Field(default=0, ge=0, le=50)
    due_days: int = Field(default=0, ge=0, le=7)
    skill: SkillType | None = None
    group_name: str | None = Field(default=None, max_length=50)
    group_kind: GroupKind | None = None
    refuse_what: RefusalKind | None = None
    norm: NormRule | None = None


class PlanStep(PrimitiveParams):
    """Paso de una meta. El motor lo ejecuta y comprueba; nunca se da por hecho."""

    id: str
    kind: StepKind
    description: str = ""
    target_id: str | None = None
    building_type: BuildingType | None = None
    status: Literal["pending", "done", "failed"] = "pending"
    progress: int = 0
    attempts: int = 0
    spent: int = 0
    is_alternative: bool = False


class Goal(BaseModel):
    id: str
    title: str
    reason: str = ""
    origin: Literal["rules", "ollama", "invented"] = "rules"
    status: Literal["active", "completed", "abandoned"] = "active"
    created_day: int = 1
    closed_day: int | None = None
    steps: list[PlanStep] = Field(default_factory=list)
    setbacks: list[str] = Field(default_factory=list)


class Opinion(BaseModel):
    """Conclusión que un habitante saca de lo vivido con alguien."""

    target_id: str
    text: str
    stance: int = Field(default=0, ge=-100, le=100)
    day: int = 1


class Refusal(BaseModel):
    what: RefusalKind
    target_id: str | None = None
    until_day: int
    reason: str = ""


class SocialRequest(BaseModel):
    """Petición de un vecino a otro, pendiente de que el otro decida."""

    id: str
    from_id: str
    to_id: str
    resource: ResourceType | None = None
    amount: int = Field(default=0, ge=0)
    coins: int = Field(default=0, ge=0)
    skill: SkillType | None = None
    group_id: str | None = None
    repay_days: int = Field(default=0, ge=0)
    text: str = ""
    created_day: int
    status: Literal["open", "accepted", "refused", "expired"] = "open"


class SocialPromise(BaseModel):
    id: str
    from_id: str
    to_id: str
    resource: ResourceType | None = None
    amount: int = Field(default=0, ge=0)
    coins: int = Field(default=0, ge=0)
    due_day: int
    text: str = ""
    status: Literal["open", "kept", "broken"] = "open"


class Group(BaseModel):
    id: str
    name: str
    kind: GroupKind = "guild"
    purpose: str = ""
    resource: ResourceType | None = None
    founder_id: str
    members: list[str] = Field(default_factory=list)
    treasury: int = Field(default=0, ge=0)
    founded_day: int
    active: bool = True


class Incident(BaseModel):
    """Lo que ocurrió cuando alguien hizo algo que una norma puede premiar o castigar."""

    id: str
    day: int
    time_str: str
    trigger: NormTrigger
    actor_id: str
    victim_id: str | None = None
    witnesses: list[str] = Field(default_factory=list)
    norm_id: str | None = None
    outcome: str


class SocietyState(BaseModel):
    groups: list[Group] = Field(default_factory=list)
    requests: list[SocialRequest] = Field(default_factory=list)
    promises: list[SocialPromise] = Field(default_factory=list)
    incidents: list[Incident] = Field(default_factory=list)
    treasury: int = Field(default=0, ge=0)
    rewarded_today: list[str] = Field(default_factory=list)


class ActiveAction(PrimitiveParams):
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
    support: bool = True
    attempt: str | None = None
    invented_steps: list[PlanStep] = Field(default_factory=list)
    plan_id: str | None = None
    step_id: str | None = None
    chases: int = 0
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
    kind: MemoryKind = "fact"
    # A quién retrata el recuerdo y si lo deja bien (+) o mal (-)
    about_id: str | None = None
    valence: int = Field(default=0, ge=-3, le=3)
    # De quién lo oyó y qué suceso lo originó, para no contarlo dos veces
    source_id: str | None = None
    origin_id: str | None = None


class Animal(BaseModel):
    """Animal salvaje de paso por los alrededores."""

    id: str
    species: AnimalSpecies
    position: Position
    health: float = Field(ge=0.0)
    max_health: float = Field(gt=0.0)
    state: AnimalState = "wandering"
    target_id: str | None = None
    leaves_tick: int
    # Daño hecho por cada vecino, para repartir la comida
    hunters: dict[str, float] = Field(default_factory=dict)


class Mania(BaseModel):
    """Lo que le ha dado por hacer a quien perdió el norte. Lo inventa el modelo."""

    text: str = Field(max_length=200)
    since_day: int
    until_day: int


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
    current_goal: Goal | None = None
    side_plan: Goal | None = None
    past_goals: list[Goal] = Field(default_factory=list)
    opinions: list[Opinion] = Field(default_factory=list)
    refusals: list[Refusal] = Field(default_factory=list)
    skills: dict[SkillType, int] = Field(default_factory=dict)
    last_reflection: str = ""
    last_reflection_day: int = 0
    last_reflection_tick: int = 0
    needs_reflection: bool = False
    pressure: float = Field(default=0.0, ge=0.0, le=100.0)
    strain: list[str] = Field(default_factory=list)
    mania: Mania | None = None
    health: float = Field(default=100.0, ge=0.0, le=100.0)
    recovering_until_tick: int | None = None
    partner_id: str | None = None
    partner_since_day: int | None = None


class LLMDecision(PrimitiveParams):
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
    support: bool = True
    attempt: str | None = Field(default=None, max_length=240)
    steps: list[PlanStep] = Field(default_factory=list)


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
    demolition_work: int = 0
    demolition_workers: list[str] = Field(default_factory=list)


class Law(BaseModel):
    id: str
    title: str
    description: str
    kind: LawKind = "custom"
    enacted_day: int
    enacted_by: str | None = None
    active: bool = True
    norm: NormRule | None = None
    # Edificio que esta ley o decreto manda derribar
    demolish_id: str | None = None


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
    norm: NormRule | None = None
    demolish_id: str | None = None
    # Día en que se rechazó, para que su autor no la repita enseguida
    closed_day: int | None = None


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


class CivicOption(BaseModel):
    id: str
    label: str


class CivicQuestion(BaseModel):
    """Consulta corta sobre un solo asunto serio, con respuestas cerradas."""

    villager_id: str
    name: str
    tick: int
    kind: Literal["proposal", "election", "candidacy", "norm", "strain"]
    subject: str
    target_id: str | None = None
    facts: list[str]
    question: str
    options: list[CivicOption]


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
    autonomy: dict[str, Any] = Field(default_factory=dict)


class WorldClock(BaseModel):
    tick: int = 0
    day: int = 1
    hour: int = 7
    minute: int = 0
    time_str: str = "07:00"
    day_phase: DayPhase = "morning"
    paused: bool = False
    # La pausa es por falta de modelo y acabará sola cuando vuelva
    waiting_for_ai: bool = False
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
    animals: list[Animal] = Field(default_factory=list)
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
    society: SocietyState = Field(default_factory=SocietyState)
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


class TickUpdatePayload(TypedDict):
    """Delta de `tick_update`: solo `clock` y `new_events` van siempre.

    `villagers` son parciales `{id, ...campos cambiados}`, salvo con `villagers_full`.
    """

    clock: dict[str, Any]
    new_events: list[dict[str, Any]]
    villagers: NotRequired[list[dict[str, Any]]]
    villagers_full: NotRequired[bool]
    environment: NotRequired[dict[str, Any]]
    politics: NotRequired[dict[str, Any]]
    society: NotRequired[dict[str, Any]]
    market_prices: NotRequired[dict[str, int]]
    global_resources: NotRequired[dict[str, int]]
    animals: NotRequired[list[dict[str, Any]]]
    resource_nodes: NotRequired[list[dict[str, Any]]]
    inference_metrics: NotRequired[dict[str, Any]]
    world_map: NotRequired[dict[str, Any]]


class WSMessage(BaseModel):
    type: WSMessageType
    payload: dict[str, Any]

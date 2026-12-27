"""Motor autoritativo de simulación de Aldea Aether."""

from __future__ import annotations

from collections import Counter
import random
from difflib import SequenceMatcher
from collections.abc import Callable
from typing import Any
import uuid

from app.config import Settings, get_settings
from app.persistence.repository import WorldRepository
from app.schemas import (
    ActiveAction,
    AdminInterventionRequest,
    BuildingType,
    ConstructionProject,
    DailySummary,
    DecisionRequestContext,
    DecisionSource,
    EnvironmentState,
    EventType,
    InferenceMetrics,
    InferenceMode,
    LawKind,
    LLMDecision,
    Memory,
    Position,
    Proposal,
    Relationship,
    ResourceType,
    SeasonType,
    Villager,
    VillagerDetail,
    WeatherType,
    WorldClock,
    WorldEvent,
    WorldState,
)
from app.simulation.clock import advance_clock
from app.simulation.pathfinding import building_tiles, find_path
from app.simulation.rules_decider import RuleBasedDecider
from app.simulation.villagers import create_initial_villagers
from app.simulation.world_map import (
    OFFSET_X,
    OFFSET_Y,
    TOWN_HEIGHT,
    TOWN_WIDTH,
    expand_map,
    create_world_map,
    find_buildable_plot,
    find_nearest_walkable,
    get_resource_node,
    get_zone_by_id,
    is_walkable,
    place_scenery,
)
from app.simulation import (
    autonomy,
    combat,
    construction,
    economy,
    planning,
    politics,
    forestry,
    pressure,
    primitives,
    relationships,
    society,
    wildlife,
)
from app.simulation.limits import _clamp
from app.simulation.memory_search import search_memories

ALL_RESOURCES: tuple[ResourceType, ...] = (
    "food",
    "wood",
    "stone",
    "herbs",
    "craft",
    "bread",
    "remedy",
    "tools",
    "weapons",
)

SEASONS: tuple[SeasonType, ...] = ("spring", "summer", "autumn", "winter")

_SEASON_WEATHER_WEIGHTS: dict[SeasonType, list[tuple[WeatherType, float]]] = {
    "spring": [("sunny", 0.45), ("cloudy", 0.30), ("rain", 0.20), ("storm", 0.05)],
    "summer": [("sunny", 0.50), ("heatwave", 0.25), ("cloudy", 0.15), ("storm", 0.10)],
    "autumn": [("cloudy", 0.35), ("rain", 0.30), ("sunny", 0.25), ("storm", 0.10)],
    "winter": [("cloudy", 0.40), ("rain", 0.25), ("storm", 0.20), ("sunny", 0.15)],
}

_SEASON_BASE_TEMP: dict[SeasonType, int] = {
    "spring": 19,
    "summer": 29,
    "autumn": 14,
    "winter": 5,
}

_WEATHER_TEMP_OFFSET: dict[WeatherType, int] = {
    "sunny": 2,
    "cloudy": -1,
    "rain": -3,
    "storm": -5,
    "heatwave": 8,
}

# Se sigue en la cama hasta tener esta energía; al despertar suma otros 25
SLEEP_UNTIL_ENERGY = 75.0
SLEEP_ENERGY_PER_TICK = 2.5


ACTION_DURATIONS: dict[str, int] = {
    "eat": 8,
    "sleep": 6,
    "work": 4,
    "gather": 3,
    "talk": 2,
    "trade": 2,
    "wait": 2,
    "walk": 1,
    "build": 3,
    "run_for_mayor": 1,
    "vote": 1,
    "propose_law": 2,
    "decree": 1,
}


SEASON_NAMES = {
    "spring": "la primavera", "summer": "el verano",
    "autumn": "el otoño", "winter": "el invierno",
}
WEATHER_NAMES = {
    "sunny": "sol", "cloudy": "nubes", "rain": "lluvia",
    "storm": "tormenta", "heatwave": "ola de calor",
}
SCARCITY_NAMES = {
    "normal": "reservas normales", "low": "reservas bajas", "scarce": "escasez",
}


class SimulationEngine:
    """Gestiona reloj, mapa, necesidades, acciones, memoria, relaciones y persistencia."""

    def __init__(
        self,
        settings: Settings | None = None,
        repository: WorldRepository | None = None,
        seed: int | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repository = repository
        self._seed = seed if seed is not None else self.settings.world_seed
        # Lo fija quien tiene la inferencia; sin modelo, las reglas lo deciden todo
        self.llm_active: Callable[[], bool] = lambda: False
        self._rng = random.Random(self._seed)
        self._rules_decider = RuleBasedDecider(seed=self._seed)
        self._regen_accumulator: dict[str, float] = {}
        self._blocked_ticks: dict[str, int] = {}
        # Azar propio: la vida social no altera las secuencias del clima o las rutinas
        self._autonomy_rng = random.Random(self._seed ^ 0xA17E)
        self._seed_danger_rngs(self._seed)
        self._fresh_events: list[WorldEvent] = []
        self._pending_reflections: list[str] = []
        self._banner_expires_tick: int | None = None

        self.relationships: dict[tuple[str, str], Relationship] = {}
        self.memories: dict[str, list[Memory]] = {}
        self.events: list[WorldEvent] = []
        self.daily_summaries: dict[int, DailySummary] = {}
        self._pending_summary_days: list[int] = []
        self.state: WorldState

        if self.repository is not None and self.repository.has_saved_world():
            loaded = self.repository.load_world(
                max_recent_events=self.settings.max_recent_events
            )
            if loaded is not None:
                self.state, self.relationships, self.memories, self.events = loaded
                self._seed = self.state.seed
                self._rng = random.Random(self._seed + self.state.clock.tick)
                self._autonomy_rng = random.Random(
                    (self._seed + self.state.clock.tick) ^ 0xA17E
                )
                self._seed_danger_rngs(self._seed + self.state.clock.tick)
                autonomy.seed_skills(self)
                self._rules_decider = RuleBasedDecider(
                    seed=self._seed + self.state.clock.tick
                )
                self.daily_summaries = {
                    ds.day: ds for ds in self.state.daily_summaries
                }
                self._place_scenery()
                self._expand_old_map()
                self._resolve_overlapping_villagers()
                self._recompute_global_resources()
                self._backfill_missing_daily_summaries()
                return

        self._init_fresh_world(self._seed)

    def _seed_danger_rngs(self, seed: int) -> None:
        """Peleas y fauna tienen su propio azar."""
        self._combat_rng = random.Random(seed ^ 0xC0B7)
        self._wild_rng = random.Random(seed ^ 0xFA07)

    def _init_fresh_world(self, seed: int) -> None:
        self._seed = seed
        self._rng = random.Random(seed)
        self._autonomy_rng = random.Random(seed ^ 0xA17E)
        self._seed_danger_rngs(seed)
        self._fresh_events = []
        self._pending_reflections = []
        self._rules_decider = RuleBasedDecider(seed=seed)
        self._regen_accumulator = {}
        self._blocked_ticks = {}
        self._banner_expires_tick = None
        self.daily_summaries = {}
        self._pending_summary_days = []

        world_map = create_world_map(seed=seed)
        villagers, relationships, memories = create_initial_villagers(world_map)
        self.relationships = relationships
        self.memories = memories

        clock = WorldClock()
        init_event = WorldEvent(
            id=f"ev-init-{uuid.uuid4().hex[:8]}",
            tick=0,
            day=clock.day,
            time_str=clock.time_str,
            event_type="world",
            description="Comienza una nueva simulación en Aldea Aether con 10 habitantes.",
            metadata={"seed": seed},
        )
        self.events = [init_event]

        metrics = InferenceMetrics(
            status="demo_mode" if self.settings.inference_mode == "demo" else "unavailable",
            model=self.settings.ollama_model,
            mode=self.settings.inference_mode,
        )

        self.state = WorldState(
            seed=seed,
            clock=clock,
            world_map=world_map,
            villagers=villagers,
            global_resources={r: 0 for r in ALL_RESOURCES},
            environment=EnvironmentState(
                weather="sunny",
                season="spring",
                temperature_c=21,
                scarcity_level="normal",
                active_banner=None,
            ),
            recent_events=list(self.events),
            inference_metrics=metrics,
        )
        autonomy.seed_skills(self)
        self._recompute_global_resources()
        self._update_scarcity_level()
        self.save()

    # ------------------------------------------------------------------
    # Persistencia y control
    # ------------------------------------------------------------------

    def save(self) -> None:
        if self.repository is None:
            return
        self.repository.save_world(
            state=self.state,
            relationships=self.relationships,
            memories=self.memories,
            events=self.events,
        )

    def pause(self, waiting_for_ai: bool = False) -> WorldClock:
        self.state.clock.paused = True
        self.state.clock.waiting_for_ai = waiting_for_ai
        self.save()
        return self.state.clock

    def resume(self) -> WorldClock:
        self.state.clock.paused = False
        self.state.clock.waiting_for_ai = False
        self.save()
        return self.state.clock

    def set_speed(self, speed: float) -> WorldClock:
        self.state.clock.speed = max(0.25, min(8.0, speed))
        self.save()
        return self.state.clock

    def set_inference_mode(self, mode: InferenceMode) -> InferenceMetrics:
        self.state.inference_metrics.mode = mode
        if mode == "demo":
            self.state.inference_metrics.status = "demo_mode"
        self.save()
        return self.state.inference_metrics

    def update_inference_metrics(self, metrics: InferenceMetrics) -> None:
        self.state.inference_metrics = metrics

    def reset_world(self, seed: int | None = None) -> WorldState:
        new_seed = seed if seed is not None else self._seed
        if self.repository is not None:
            self.repository.clear_world()
        self._init_fresh_world(new_seed)
        return self.get_world_state()

    def reload_from_repository(self) -> WorldState:
        """Recarga por completo el estado en memoria desde SQLite tras cargar una partida."""
        if self.repository is None:
            raise RuntimeError("No hay repositorio SQLite configurado para recargar.")
        loaded = self.repository.load_world(
            max_recent_events=self.settings.max_recent_events
        )
        if loaded is None:
            raise RuntimeError("La base de datos no contiene un mundo guardado válido.")

        self.state, self.relationships, self.memories, self.events = loaded
        self._seed = self.state.seed
        self._rng = random.Random(self._seed + self.state.clock.tick)
        self._autonomy_rng = random.Random(
            (self._seed + self.state.clock.tick) ^ 0xA17E
        )
        self._seed_danger_rngs(self._seed + self.state.clock.tick)
        self._fresh_events = []
        self._pending_reflections = []
        autonomy.seed_skills(self)
        self._rules_decider = RuleBasedDecider(
            seed=self._seed + self.state.clock.tick
        )
        self._regen_accumulator = {}
        self._blocked_ticks = {}
        self._banner_expires_tick = None
        self._pending_summary_days = []
        self.daily_summaries = {ds.day: ds for ds in self.state.daily_summaries}
        self._place_scenery()
        self._expand_old_map()
        self._resolve_overlapping_villagers()
        self._recompute_global_resources()
        self._backfill_missing_daily_summaries()
        return self.get_world_state()

    # ------------------------------------------------------------------
    # Consultas de estado
    # ------------------------------------------------------------------

    def get_villager(self, villager_id: str) -> Villager | None:
        for v in self.state.villagers:
            if v.id == villager_id:
                return v
        return None

    def get_world_state(self) -> WorldState:
        self._recompute_global_resources()
        self.state.recent_events = self.events[-self.settings.max_recent_events :]
        self.state.daily_summaries = self.get_daily_summaries()
        return self.state

    def get_daily_summaries(self) -> list[DailySummary]:
        """Devuelve los resúmenes diarios ordenados del más reciente al más antiguo."""
        return sorted(
            self.daily_summaries.values(), key=lambda ds: ds.day, reverse=True
        )

    def pop_pending_summary_days(self) -> list[int]:
        """Devuelve y vacía la cola de días cerrados pendientes de enriquecer por LLM."""
        days = list(self._pending_summary_days)
        self._pending_summary_days.clear()
        return days

    def build_daily_summary_context(self, day: int) -> dict:
        """Construye un contexto compacto de eventos y estadísticas de un día para el LLM."""
        day_events = self._collect_events_for_day(day)
        base = self.daily_summaries.get(day) or self._generate_base_daily_summary(day)

        name_by_id = {v.id: v.name for v in self.state.villagers}
        activity_counts: Counter[str] = Counter()
        sample_conversations: list[str] = []
        sample_trades: list[str] = []
        sample_actions: list[str] = []

        for ev in day_events:
            if ev.actor_id:
                activity_counts[name_by_id.get(ev.actor_id, ev.actor_id)] += 1
            if ev.event_type == "conversation" and len(sample_conversations) < 6:
                sample_conversations.append(f"[{ev.time_str}] {ev.description}")
            elif ev.event_type == "trade" and len(sample_trades) < 6:
                sample_trades.append(f"[{ev.time_str}] {ev.description}")
            elif ev.event_type == "action" and len(sample_actions) < 8:
                sample_actions.append(f"[{ev.time_str}] {ev.description}")

        return {
            "day": day,
            "tick": base.tick,
            "stats": dict(base.stats),
            "base_headline": base.headline,
            "highlights": list(base.highlights),
            "sample_conversations": sample_conversations,
            "sample_trades": sample_trades,
            "sample_actions": sample_actions,
            "most_active_villagers": [
                {"name": name, "events": count}
                for name, count in activity_counts.most_common(5)
            ],
            "global_resources": dict(self.state.global_resources),
        }

    def apply_daily_summary(self, summary: DailySummary) -> DailySummary:
        """Actualiza (o inserta) el resumen de un día y lo persiste en SQLite."""
        self.daily_summaries[summary.day] = summary
        self.state.daily_summaries = self.get_daily_summaries()
        if self.repository is not None:
            self.repository.save_daily_summary(summary)
        return summary

    def get_relationships(self, villager_id: str) -> list[Relationship]:
        rels = [
            rel
            for (vid, _), rel in self.relationships.items()
            if vid == villager_id
        ]
        rels.sort(key=lambda r: (abs(r.affinity), r.interactions_count), reverse=True)
        return rels

    def get_memories(
        self,
        villager_id: str,
        limit: int = 20,
        include_private: bool = False,
        participants: set[str] | None = None,
        query: str = "",
    ) -> list[Memory]:
        """Recupera recuerdos del dueño por parecido, actualidad, importancia y personas."""
        all_mems = self.memories.get(villager_id, [])
        filtered = [
            m for m in all_mems if include_private or not m.is_private
        ]
        return search_memories(
            filtered,
            current_tick=self.state.clock.tick,
            limit=limit,
            query=query,
            participants=participants,
        )

    def get_villager_detail(self, villager_id: str) -> VillagerDetail | None:
        villager = self.get_villager(villager_id)
        if villager is None:
            return None
        v_events = [
            ev
            for ev in self.events
            if ev.actor_id == villager_id or ev.target_id == villager_id
        ][-25:]
        return VillagerDetail(
            villager=villager,
            relationships=self.get_relationships(villager_id),
            memories=self.get_memories(villager_id, limit=25, include_private=False),
            recent_events=v_events,
        )

    # ------------------------------------------------------------------
    # Hooks de inferencia asíncrona y contexto acotado
    # ------------------------------------------------------------------

    def get_villagers_needing_decision(self) -> list[Villager]:
        if self.state.clock.paused:
            return []
        tick = self.state.clock.tick
        return [
            v
            for v in self.state.villagers
            if v.current_action is None
            and not v.pending_decision
            and tick >= v.next_decision_tick
            and not combat.is_unavailable(self, v)
        ]

    def mark_pending_decision(self, villager_id: str, pending: bool = True) -> None:
        v = self.get_villager(villager_id)
        if v is not None:
            v.pending_decision = pending
        self.state.inference_metrics.pending_decisions = sum(
            1 for item in self.state.villagers if item.pending_decision
        )

    def build_decision_context(self, villager_id: str) -> DecisionRequestContext:
        """Construye el contexto acotado para Ollama preservando recuerdos privados del dueño."""
        villager = self.get_villager(villager_id)
        if villager is None:
            raise KeyError(f"Villager not found: {villager_id}")

        nearby_villagers = [
            {
                "id": other.id,
                "name": other.name,
                "role": other.role,
                "distance": villager.position.distance_to(other.position),
                "activity": other.current_activity,
                "inventory": other.inventory,
                "in_conversation": bool(other.active_conversation_with),
                "conversation_type": other.conversation_type,
                "conversation_size": len(other.conversation_participants),
                "health": round(other.health),
                "recovering": combat.is_recovering(other),
            }
            for other in self.state.villagers
            if other.id != villager.id
            and villager.position.distance_to(other.position) <= 10
        ]
        nearby_ids = {item["id"] for item in nearby_villagers}

        nearby_nodes = [
            {
                "id": node.id,
                "name": node.name,
                "resource_type": node.resource_type,
                "amount": node.amount,
                "distance": villager.position.distance_to(node.position),
            }
            for node in self.state.world_map.resource_nodes
            if node.amount > 0
        ]

        zones = [
            {
                "id": z.id,
                "name": z.name,
                "zone_type": z.zone_type,
            }
            for z in self.state.world_map.zones
            if z.zone_type in ("plaza", "work_zone") or z.id == villager.home_id
        ]

        available_actions = self._list_available_actions(villager, nearby_villagers)
        relevant_memories = self.get_memories(
            villager_id,
            limit=6,
            include_private=True,
            participants=nearby_ids,
            query=autonomy.memory_query(
                self, villager, [item["name"] for item in nearby_villagers]
            ),
        )
        relevant_rels = [
            rel
            for rel in self.get_relationships(villager_id)
            if rel.target_id in nearby_ids
        ][:5]

        active_conv: dict | None = None
        if villager.active_conversation_with and villager.conversation_turns_left > 0:
            partner = self.get_villager(villager.active_conversation_with)
            if partner is not None and villager.position.distance_to(partner.position) <= 6:
                name_by_id = {v.id: v.name for v in self.state.villagers}
                part_ids = (
                    list(villager.conversation_participants)
                    if villager.conversation_participants
                    else [villager.id, partner.id]
                )
                conv_type = villager.conversation_type or (
                    "group" if len(part_ids) >= 3 else "one_on_one"
                )
                active_conv = {
                    "conversation_type": conv_type,
                    "partner_id": partner.id,
                    "partner_name": partner.name,
                    "participants": [
                        {"id": pid, "name": name_by_id.get(pid, pid)}
                        for pid in part_ids
                    ],
                    "last_heard_speech": villager.last_heard_speech or "",
                    "turns_left": villager.conversation_turns_left,
                }
            else:
                self._clear_villager_conversation(villager)

        return DecisionRequestContext(
            villager_id=villager.id,
            tick=self.state.clock.tick,
            day=self.state.clock.day,
            time_str=self.state.clock.time_str,
            day_phase=self.state.clock.day_phase,
            environment=self.state.environment,
            politics=self.state.politics,
            market_prices=dict(self.state.market_prices),
            active_conversation=active_conv,
            identity={
                "name": villager.name,
                "role": villager.role,
                "personality": villager.personality,
                "dynamic_traits": villager.dynamic_traits,
                "backstory": villager.backstory,
                "goals": villager.goals,
                "preferences": villager.preferences,
            },
            status={
                "position": villager.position.model_dump(),
                "home_id": villager.home_id,
                "needs": villager.needs.model_dump(),
                "mood": villager.mood,
                "mood_label": villager.mood_label,
                "coins": villager.coins,
                "inventory": villager.inventory,
                "current_activity": villager.current_activity,
                "health": round(villager.health),
                "partner_id": villager.partner_id,
            },
            surroundings={
                "animals": [
                    {
                        "id": a.id,
                        "name": wildlife.name_of(a),
                        "distance": villager.position.distance_to(a.position),
                        "dangerous": wildlife.SPECIES[a.species].damage >= 8,
                    }
                    for a in self.state.animals
                    if villager.position.distance_to(a.position) <= wildlife.HUNT_RANGE
                ],
                "nearby_villagers": nearby_villagers,
                "resource_nodes": nearby_nodes,
                "zones": zones,
            },
            memories=relevant_memories,
            relationships=relevant_rels,
            available_actions=available_actions,
            autonomy=autonomy.build_context(self, villager),
        )

    def _list_available_actions(
        self,
        villager: Villager,
        nearby_villagers: list[dict],
    ) -> list[dict]:
        actions: list[dict] = [
            {"action": "walk", "description": "Caminar a una zona (plaza, taller, casa)"},
            {"action": "sleep", "target_id": villager.home_id, "description": "Ir a casa y dormir para recuperar energía"},
            {"action": "work", "description": "Trabajar en un taller (produce craft, bread, remedy, tools o weapons)"},
            {"action": "gather", "description": "Recolectar recursos en un nodo disponible"},
            {"action": "wait", "description": "Esperar y observar el entorno"},
        ]
        if (
            villager.inventory.get("food", 0) > 0
            or villager.inventory.get("bread", 0) > 0
            or villager.inventory.get("remedy", 0) > 0
        ):
            actions.append({"action": "eat", "description": "Comer comida/pan o tomar un remedio del inventario"})
        if villager.inventory.get("wood", 0) >= 1 or villager.inventory.get("stone", 0) >= 1:
            actions.append(
                {
                    "action": "build",
                    "description": "Iniciar o aportar madera/piedra a una construcción (tavern, granary, town_hall, watchtower)",
                }
            )
        pol = self.state.politics
        if pol.election_active:
            if villager.id not in pol.candidates:
                actions.append({"action": "run_for_mayor", "description": "Presentarse como candidato a alcalde"})
            if pol.candidates and villager.id not in pol.votes:
                actions.append({"action": "vote", "targets": pol.candidates, "description": "Votar a un candidato a alcalde"})
        else:
            open_props = [p.id for p in autonomy.votable_proposals(self, villager)]
            if open_props:
                actions.append({"action": "vote", "targets": open_props, "description": "Votar una propuesta del tablón"})
            actions.append({"action": "propose_law", "description": "Publicar una propuesta de ley en el tablón de la plaza"})
        if (
            villager.id == pol.mayor_id
            or villager.inventory.get("weapons", 0) >= 1
            or "armado" in villager.dynamic_traits
        ):
            actions.append(
                {
                    "action": "decree",
                    "description": "Promulgar decreto (impuestos, racionamiento, construcción, dictadura o restaurar democracia)",
                }
            )
        # A quien se recupera solo se le puede dar algo o curarle
        free = [v for v in nearby_villagers if not v.get("recovering")]
        actions.extend(self._danger_actions(villager, nearby_villagers, free))
        if forestry.fell_block(self, villager.id) is None:
            actions.append({"action": "fell_tree", "description": "Talar un árbol de la linde (da madera y abre sitio)"})
        sites = [site.id for site in forestry.demolishable(self)]
        if sites:
            actions.append({"action": "demolish", "targets": sites, "description": "Derribar un edificio hecho por los vecinos"})
        if nearby_villagers and not free:
            actions.append(
                {
                    "action": "give",
                    "targets": [v["id"] for v in nearby_villagers],
                    "description": "Dar bienes o monedas",
                }
            )
        if free:
            actions.append(
                {
                    "action": "talk",
                    "targets": [v["id"] for v in free],
                    "description": "Conversar con un vecino cercano",
                }
            )
            actions.append(
                {
                    "action": "trade",
                    "targets": [v["id"] for v in free],
                    "description": "Intercambiar recursos o monedas con un vecino cercano",
                }
            )
            targets = [v["id"] for v in free]
            for name, description in (
                ("give", "Dar bienes o monedas (también para prestar o devolver)"),
                ("ask", "Pedir bienes, que te enseñen o que se una a tu grupo"),
                ("promise", "Prometer una entrega con plazo"),
                ("take", "Quitarle algo; si te ven habrá consecuencias"),
                ("teach", "Enseñar lo que sabes"),
                ("follow", "Seguir a alguien un rato"),
            ):
                ids = [v["id"] for v in nearby_villagers] if name == "give" else targets
                actions.append(
                    {"action": name, "targets": ids, "description": description}
                )
        actions.append({"action": "refuse", "description": "Negarte a una petición, a trabajar, a pagar impuestos o a comerciar con alguien"})
        actions.append({"action": "found_group", "description": "Fundar gremio, familia, facción o negocio (2 monedas)"})
        open_groups = [g for g in self.state.society.groups if g.active]
        for name, ids in (
            ("join_group", [g.id for g in open_groups if villager.id not in g.members]),
            ("leave_group", [g.id for g in open_groups if villager.id in g.members]),
        ):
            if ids:
                actions.append({"action": name, "targets": ids, "description": "Entrar o salir de un grupo"})
        actions.append({"action": "invent", "description": "Hacer algo que no está en la lista, descrito con tus palabras"})
        return actions

    def _danger_actions(
        self, villager: Villager, nearby: list[dict], free: list[dict]
    ) -> list[dict]:
        """Pelear, cazar, curar y la pareja: solo cuando se pueden hacer."""
        actions: list[dict] = []

        def add(name: str, targets: list[str], description: str) -> None:
            if targets:
                actions.append({"action": name, "targets": targets, "description": description})

        fit = villager.health >= combat.YIELD_HEALTH
        if fit:
            add("attack", [v["id"] for v in free], "Pelearte con un vecino")
            prey = sorted(
                (
                    a for a in self.state.animals
                    if villager.position.distance_to(a.position) <= wildlife.HUNT_RANGE
                ),
                key=lambda a: villager.position.distance_to(a.position),
            )
            add("hunt", [a.id for a in prey], "Cazar un animal cercano")
        if villager.inventory.get("remedy", 0) >= 1:
            hurt_ids = [v["id"] for v in nearby if v.get("health", 100) < 95]
            if villager.health < 95:
                hurt_ids.insert(0, villager.id)
            add("heal", hurt_ids, "Curar con un remedio")
        if villager.partner_id is None:
            single = []
            for item in free:
                other = self.get_villager(item["id"])
                if other is not None and other.partner_id is None:
                    single.append(other.id)
            add("court", single, "Pedirle que sea tu pareja")
        else:
            add(
                "break_up", [v["id"] for v in free if v["id"] == villager.partner_id],
                "Romper con tu pareja",
            )
        return actions

    def decide_with_rules(self, villager_id: str) -> WorldEvent | None:
        """Ejecuta el modo demostración basado en reglas para un habitante."""
        villager = self.get_villager(villager_id)
        if villager is None or combat.is_unavailable(self, villager):
            return None
        if self._flee_or_fight(villager):
            return None
        planned = planning.advance_plan(self, villager)
        if planned is not None:
            return planned
        if villager.current_action is not None:
            return None
        decision = autonomy.decide(self, villager) or self._rules_decider.decide(
            villager=villager,
            all_villagers=[
                v for v in self.state.villagers if not combat.is_recovering(v)
            ],
            world_map=self.state.world_map,
            clock=self.state.clock,
            environment=self.state.environment,
            politics=self.state.politics,
            civic=not self.llm_active(),
        )
        return self.apply_decision(
            villager_id=villager_id,
            decision=decision,
            source="rules_demo",
            requested_tick=self.state.clock.tick,
        )

    def attend_body(self, villager: Villager) -> bool:
        """Resuelve por reglas el hambre y el sueño, que no necesitan pensarse."""
        if combat.is_unavailable(self, villager):
            return False
        # El peligro va antes que el hambre y el sueño
        if self._flee_or_fight(villager):
            return True
        needs = villager.needs
        tired = needs.energy < 25 or (
            self.state.clock.day_phase == "night" and needs.energy < 75
        )
        # Con hambre moderada decide él (comer, pedir, robar…); esto es solo la urgencia
        if needs.hunger >= 25 and not tired:
            return self._restock_pantry(villager)
        if villager.active_conversation_with:
            self._clear_villager_conversation(villager)
        return self.decide_with_rules(villager.id) is not None

    def _restock_pantry(self, villager: Villager) -> bool:
        """Ir a por comida antes de que falte tampoco necesita pensarse."""
        if villager.current_action is not None or villager.active_conversation_with:
            return False
        decision = autonomy.restock(self, villager)
        if decision is None:
            return False
        self.apply_decision(
            villager_id=villager.id, decision=decision, source="rules_demo",
            requested_tick=self.state.clock.tick,
        )
        return True

    def _flee_or_fight(self, villager: Villager) -> bool:
        if villager.current_action is not None:
            return False
        animal = wildlife.threat_to(self, villager)
        if animal is None:
            return False
        wildlife.react(self, villager, animal)
        return True

    def _already_said(self, villager: Villager, speech: str | None) -> bool:
        """Si en el último día ya dijo casi lo mismo."""
        text = (speech or "").strip().lower()
        since = self.state.clock.tick - 24 * 60 // self.settings.minutes_per_tick
        return bool(text) and any(
            SequenceMatcher(None, text, ev.speech.lower()).ratio() > 0.8
            for ev in self.state.recent_events
            if ev.actor_id == villager.id and ev.speech and ev.tick >= since
        )

    def apply_decision(
        self,
        villager_id: str,
        decision: LLMDecision,
        source: DecisionSource = "ollama",
        requested_tick: int | None = None,
    ) -> WorldEvent | None:
        """Valida una decisión contra el estado actual y la convierte en ActiveAction."""
        villager = self.get_villager(villager_id)
        if villager is None:
            return None

        self.mark_pending_decision(villager_id, False)

        # Respetar la pausa del mundo incluso si llega una respuesta en vuelo
        if self.state.clock.paused:
            return None

        # Quien se recupera o está en plena pelea no atiende respuestas tardías
        if combat.is_unavailable(self, villager):
            return None

        # Descartar respuestas atrasadas o si el habitante ya está ocupado
        if requested_tick is not None and (self.state.clock.tick - requested_tick) > 20:
            return None
        if villager.current_action is not None:
            return None

        if (
            source == "ollama"
            and decision.action == "talk"
            and self._already_said(villager, decision.speech)
        ):
            # El modelo pequeño tiende a repetirse: deja la charla y sigue con su vida
            self._clear_villager_conversation(villager)
            return self.decide_with_rules(villager_id)

        active = self._validate_and_build_action(villager, decision, source)
        villager.current_action = active
        villager.last_decision_tick = self.state.clock.tick
        villager.decision_source = active.source
        villager.last_intention = active.intention or decision.intention or ""
        if active.speech:
            villager.last_speech = active.speech
        villager.current_activity = self._describe_activity(villager, active)

        ev = self._record_event(
            event_type="decision",
            actor_id=villager.id,
            target_id=active.target_id,
            description=f"{villager.name} decide: {villager.current_activity}",
            speech=active.speech if active.action == "talk" else None,
            metadata={
                "action": active.action,
                "source": active.source,
                "intention": villager.last_intention,
            },
        )
        return ev

    def _validate_and_build_action(
        self,
        villager: Villager,
        decision: LLMDecision,
        source: DecisionSource,
    ) -> ActiveAction:
        tick = self.state.clock.tick
        action = decision.action

        def fallback(reason: str) -> ActiveAction:
            return ActiveAction(
                action="wait",
                status="in_progress",
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["wait"],
                remaining_ticks=ACTION_DURATIONS["wait"],
                intention=reason,
                source="engine_fallback",
            )

        if action in primitives.PRIMITIVES:
            return primitives.build_action(self, villager, decision, source, fallback)

        if action == "eat":
            has_edible = (
                villager.inventory.get("food", 0) >= 1
                or villager.inventory.get("bread", 0) >= 1
                or (
                    villager.inventory.get("remedy", 0) >= 1
                    and villager.needs.energy < 60
                )
            )
            if not has_edible:
                return fallback("Quería comer pero no tengo comida disponible.")
            return ActiveAction(
                action="eat",
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["eat"],
                remaining_ticks=ACTION_DURATIONS["eat"],
                intention=decision.intention or "Comer para recuperar fuerzas.",
                source=source,
            )

        if action == "sleep":
            dest = self._resolve_home_tile(villager)
            if self._is_at_own_home(villager):
                path: list[Position] = []
                dest = villager.position
            else:
                path = find_path(self.state.world_map, villager.position, dest)
                if not path:
                    return fallback("No encontré camino hacia mi casa para dormir.")
            return ActiveAction(
                action="sleep",
                target_id=villager.home_id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["sleep"],
                remaining_ticks=ACTION_DURATIONS["sleep"],
                intention=decision.intention or "Descansar en mi casa.",
                source=source,
            )

        if action == "gather":
            node = (
                get_resource_node(self.state.world_map, decision.target_id)
                if decision.target_id
                else None
            )
            if node is None or node.amount <= 0:
                available_nodes = [
                    n for n in self.state.world_map.resource_nodes if n.amount > 0
                ]
                if not available_nodes:
                    return fallback("No quedan recursos disponibles para recolectar ahora.")
                available_nodes.sort(
                    key=lambda n: villager.position.distance_to(n.position)
                )
                node = available_nodes[0]
            avoid = self._occupied_tiles(villager.id) | self._reserved_tiles(villager.id)
            dest = self._find_free_tile_near(node.position, villager, avoid)
            path = find_path(self.state.world_map, villager.position, dest)
            duration = ACTION_DURATIONS["gather"] - int(
                villager.skills.get("gathering", 0) >= 2
            )
            return ActiveAction(
                action="gather",
                target_id=node.id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=duration,
                remaining_ticks=duration,
                intention=decision.intention or f"Recolectar en {node.name}.",
                source=source,
            )

        if action == "work":
            if society.is_refusing(villager, "work"):
                return fallback("Dije que no trabajaría y lo mantengo.")
            zone = (
                get_zone_by_id(self.state.world_map, decision.target_id)
                if decision.target_id
                else None
            )
            if zone is None or zone.zone_type != "work_zone":
                work_zones = [
                    z for z in self.state.world_map.zones if z.zone_type == "work_zone"
                ]
                if not work_zones:
                    return fallback("No hay zona de trabajo disponible.")
                work_zones.sort(key=lambda z: villager.position.distance_to(z.center))
                zone = work_zones[0]
            avoid = self._occupied_tiles(villager.id) | self._reserved_tiles(villager.id)
            dest = self._find_spacious_tile_in_zone(zone, villager, avoid)
            path = find_path(self.state.world_map, villager.position, dest)
            duration = ACTION_DURATIONS["work"] - autonomy.work_speedup(
                villager, decision.resource
            )
            return ActiveAction(
                action="work",
                target_id=zone.id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=duration,
                remaining_ticks=duration,
                resource=decision.resource,
                intention=decision.intention or f"Trabajar en {zone.name}.",
                source=source,
            )

        if action == "talk":
            target = (
                self.get_villager(decision.target_id) if decision.target_id else None
            )
            if target is None or target.id == villager.id:
                return fallback("No encontré con quién conversar.")
            # Si la frase nombra a otro vecino, es con ese con quien quiere hablar
            named = relationships.addressee(self, villager, decision.speech)
            if named is not None and not combat.is_recovering(named):
                target = named
            if combat.is_recovering(target):
                return fallback(f"{target.name} está recuperándose en casa.")

            # Control de privacidad 1:1 y límite de charlas grupales (máx. 4 participantes, 1 grupo a la vez)
            if (
                target.active_conversation_with
                and villager.id not in target.conversation_participants
            ):
                current_size = len(target.conversation_participants) or 2
                can_join_group = (
                    self._is_in_social_hub(target.position)
                    and current_size < 4
                    and (
                        target.conversation_type == "group"
                        or self._active_group_count() == 0
                    )
                )
                if not can_join_group:
                    # Buscar vecino libre cercano para charla 1:1 en lugar de aglomerar
                    free_alt = [
                        v
                        for v in self.state.villagers
                        if v.id != villager.id
                        and not v.active_conversation_with
                        and not combat.is_recovering(v)
                        and villager.position.distance_to(v.position) <= 8
                    ]
                    if free_alt:
                        free_alt.sort(key=lambda v: villager.position.distance_to(v.position))
                        target = free_alt[0]
                    else:
                        return fallback(
                            "No quiero interrumpir esa conversación; buscaré otra actividad."
                        )

            if 1 <= villager.position.distance_to(target.position) <= 2:
                dest = villager.position
                path = []
            else:
                avoid = self._occupied_tiles(villager.id) | self._reserved_tiles(villager.id)
                dest = self._find_free_tile_near(
                    target.position, villager, avoid, prefer_adjacent=True
                )
                path = find_path(self.state.world_map, villager.position, dest)
            speech = (
                relationships.address_to(self, target, decision.speech.strip())
                if decision.speech and decision.speech.strip()
                else f"Hola {target.name.split()[0]}, ¿cómo te va el día?"
            )
            return ActiveAction(
                action="talk",
                target_id=target.id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["talk"],
                remaining_ticks=ACTION_DURATIONS["talk"],
                speech=speech,
                intention=decision.intention or f"Conversar con {target.name}.",
                source=source,
            )

        if action == "trade":
            target = (
                self.get_villager(decision.target_id) if decision.target_id else None
            )
            give_res = decision.trade_give_resource
            give_amt = decision.trade_give_amount
            recv_res = decision.trade_receive_resource
            recv_amt = decision.trade_receive_amount
            coins_amt = decision.trade_coins
            is_coin_trade = (
                target is not None
                and target.id != villager.id
                and coins_amt > 0
                and recv_res is not None
                and recv_amt > 0
                and villager.coins >= coins_amt
                and target.inventory.get(recv_res, 0) >= recv_amt
            )
            is_barter_trade = (
                target is not None
                and target.id != villager.id
                and give_res is not None
                and recv_res is not None
                and give_amt > 0
                and recv_amt > 0
                and give_res != recv_res
                and villager.inventory.get(give_res, 0) >= give_amt
                and target.inventory.get(recv_res, 0) >= recv_amt
            )
            if target is not None and (
                society.is_refusing(target, "trade", villager.id)
                or society.is_refusing(villager, "trade", target.id)
            ):
                return fallback(f"{target.name} y yo no hacemos tratos.")
            if target is not None and combat.is_recovering(target):
                return fallback(f"{target.name} está recuperándose en casa.")
            if not (is_coin_trade or is_barter_trade):
                return fallback("El intercambio propuesto no cumple los requisitos actuales.")
            if 1 <= villager.position.distance_to(target.position) <= 2:
                dest = villager.position
                path = []
            else:
                avoid = self._occupied_tiles(villager.id) | self._reserved_tiles(villager.id)
                dest = self._find_free_tile_near(
                    target.position, villager, avoid, prefer_adjacent=True
                )
                path = find_path(self.state.world_map, villager.position, dest)
            return ActiveAction(
                action="trade",
                target_id=target.id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["trade"],
                remaining_ticks=ACTION_DURATIONS["trade"],
                speech=decision.speech,
                intention=decision.intention or f"Intercambiar recursos con {target.name}.",
                trade_give_resource=give_res,
                trade_give_amount=give_amt,
                trade_receive_resource=recv_res,
                trade_receive_amount=recv_amt,
                trade_coins=coins_amt,
                source=source,
            )

        if action == "build":
            if (
                villager.inventory.get("wood", 0) < 1
                and villager.inventory.get("stone", 0) < 1
            ):
                return fallback("Necesito madera o piedra para construir.")
            project = self.state.politics.active_construction
            btype: BuildingType = decision.building_type or (
                project.building_type if project else "tavern"
            )
            if project is None:
                spec = construction.BUILDING_SPECS.get(btype, construction.BUILDING_SPECS["tavern"])
                plot = find_buildable_plot(
                    self.state.world_map,
                    width=spec["width"],
                    height=spec["height"],
                    prefer_near=villager.position,
                )
                if plot is None:
                    return fallback("No encontré parcela libre para construir.")
                bx, by = plot
                project = ConstructionProject(
                    id=f"proj-{tick}-{uuid.uuid4().hex[:5]}",
                    building_type=btype,
                    name=spec["name"],
                    x=bx,
                    y=by,
                    width=spec["width"],
                    height=spec["height"],
                    wood_needed=spec["wood"],
                    stone_needed=spec["stone"],
                    started_by=villager.id,
                )
                self.state.politics.active_construction = project
                for ty in range(by, by + project.height):
                    for tx in range(bx, bx + project.width):
                        self.state.world_map.tiles[ty][tx] = "construction"
                self.state.world_map.revision += 1
            site = Position(x=project.x, y=project.y)
            avoid = self._occupied_tiles(villager.id) | self._reserved_tiles(villager.id)
            dest = self._find_free_tile_near(site, villager, avoid)
            path = find_path(self.state.world_map, villager.position, dest)
            return ActiveAction(
                action="build",
                target_id=project.id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["build"],
                remaining_ticks=ACTION_DURATIONS["build"],
                building_type=project.building_type,
                intention=decision.intention or f"Construir {project.name}.",
                source=source,
            )

        if action == "run_for_mayor":
            pol = self.state.politics
            if not pol.election_active and pol.regime != "democracy":
                return fallback("No hay elecciones activas en este régimen.")
            if villager.id in pol.candidates:
                return fallback("Ya soy candidato en las elecciones actuales.")
            return ActiveAction(
                action="run_for_mayor",
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["run_for_mayor"],
                remaining_ticks=ACTION_DURATIONS["run_for_mayor"],
                speech=decision.speech,
                intention=decision.intention or "Presentarme a la alcaldía de Aldea Aether.",
                source=source,
            )

        if action == "vote":
            pol = self.state.politics
            if pol.election_active and pol.candidates:
                if villager.id in pol.votes:
                    return fallback("Ya he votado en estas elecciones.")
                cand = (
                    decision.target_id
                    if decision.target_id in pol.candidates
                    else pol.candidates[0]
                )
                return ActiveAction(
                    action="vote",
                    target_id=cand,
                    started_tick=tick,
                    duration_ticks=ACTION_DURATIONS["vote"],
                    remaining_ticks=ACTION_DURATIONS["vote"],
                    speech=decision.speech,
                    intention=decision.intention or "Emitir mi voto en las elecciones.",
                    source=source,
                )
            open_props = [p for p in pol.proposals if p.status == "open"]
            if not open_props:
                return fallback("No hay elecciones ni propuestas abiertas para votar.")
            open_props = autonomy.votable_proposals(self, villager)
            if not open_props:
                return fallback("Ya he votado todo lo que hay en el tablón.")
            prop = next(
                (p for p in open_props if p.id == decision.target_id), open_props[-1]
            )
            return ActiveAction(
                action="vote",
                target_id=prop.id,
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["vote"],
                remaining_ticks=ACTION_DURATIONS["vote"],
                speech=decision.speech,
                intention=decision.intention or f"Votar la propuesta «{prop.title}».",
                support=decision.support,
                source=source,
            )

        # Una norma de obras puede pedir que se derribe un edificio concreto
        demolish_id = None
        if action in ("propose_law", "decree") and decision.norm is None:
            site = forestry.find_site(self, decision.target_id)
            if site is not None and decision.law_kind in (None, "construction"):
                demolish_id = site.id
                decision = decision.model_copy(
                    update={
                        "law_kind": "construction",
                        "law_title": decision.law_title or f"Derribar {site.name}"[:80],
                    }
                )

        if action == "propose_law":
            if decision.norm is not None:
                scope = decision.norm.scope_group_id
                if villager.id not in society.norm_voters(self, decision.norm) or (
                    scope is not None and society.get_group(self, scope) is None
                ):
                    return fallback("No puedo proponer normas para un grupo que no es el mío.")
            title = (decision.law_title or decision.intention or "Propuesta vecinal").strip()[:80]
            if decision.norm is not None:
                title = planning.coherent_title(title, decision.norm)
            problem, waiting = society.proposal_problem(self, villager.id, title, decision.norm)
            if problem is not None:
                if waiting is not None and self.llm_active():
                    self._note_wanted(villager, waiting)
                return fallback(problem)
            kind: LawKind = decision.law_kind or "custom"
            return ActiveAction(
                action="propose_law",
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["propose_law"],
                remaining_ticks=ACTION_DURATIONS["propose_law"],
                speech=decision.speech,
                intention=decision.intention or f"Proponer ley: {title}",
                law_title=title,
                law_kind="norm" if decision.norm else kind,
                norm=decision.norm,
                target_id=demolish_id,
                source=source,
            )

        if action == "decree":
            pol = self.state.politics
            can_decree = (
                villager.id == pol.mayor_id
                or villager.inventory.get("weapons", 0) >= 1
                or "armado" in villager.dynamic_traits
                or "autoritario" in villager.dynamic_traits
            )
            if not can_decree:
                return fallback("Solo el alcalde o alguien con fuerza armada puede promulgar decretos.")
            title = (decision.law_title or decision.intention or "Decreto municipal").strip()[:80]
            if decision.norm is not None:
                title = planning.coherent_title(title, decision.norm)
            kind = decision.law_kind or "custom"
            return ActiveAction(
                action="decree",
                started_tick=tick,
                duration_ticks=ACTION_DURATIONS["decree"],
                remaining_ticks=ACTION_DURATIONS["decree"],
                speech=decision.speech,
                intention=decision.intention or f"Promulgar decreto: {title}",
                law_title=title,
                law_kind="norm" if decision.norm else kind,
                norm=decision.norm,
                target_id=demolish_id,
                source=source,
            )

        if action == "walk":
            dest_raw: Position | None = None
            target_zone = None
            if decision.target_id:
                zone = get_zone_by_id(self.state.world_map, decision.target_id)
                if zone is not None:
                    target_zone = zone
                    dest_raw = zone.center
                else:
                    node = get_resource_node(self.state.world_map, decision.target_id)
                    if node is not None:
                        dest_raw = node.position
            if dest_raw is None and decision.target_position is not None:
                dest_raw = decision.target_position
            if dest_raw is None:
                # Diversificar destino por defecto evitando saturar siempre el centro de la plaza
                candidate_zones = [
                    z
                    for z in self.state.world_map.zones
                    if z.zone_type in ("plaza", "work_zone", "food_source", "resource_source")
                    and not z.id.startswith("wild-")
                ]
                if candidate_zones:
                    candidate_zones.sort(
                        key=lambda z: sum(
                            1
                            for other in self.state.villagers
                            if other.id != villager.id
                            and other.position.distance_to(z.center) <= 4
                        )
                    )
                    target_zone = candidate_zones[0]
                    dest_raw = target_zone.center
                else:
                    dest_raw = villager.home_position
            avoid = self._occupied_tiles(villager.id) | self._reserved_tiles(villager.id)
            if target_zone is not None and target_zone.zone_type != "house":
                dest = self._find_spacious_tile_in_zone(target_zone, villager, avoid)
            else:
                dest = self._find_free_tile_near(dest_raw, villager, avoid)
            path = find_path(self.state.world_map, villager.position, dest)
            return ActiveAction(
                action="walk",
                target_id=decision.target_id,
                target_position=dest,
                path=path,
                started_tick=tick,
                duration_ticks=max(1, len(path)),
                remaining_ticks=max(1, len(path)),
                intention=decision.intention or "Caminar por la aldea.",
                source=source,
            )

        # wait
        return ActiveAction(
            action="wait",
            started_tick=tick,
            duration_ticks=ACTION_DURATIONS["wait"],
            remaining_ticks=ACTION_DURATIONS["wait"],
            intention=decision.intention or "Esperar tranquilamente.",
            source=source,
        )

    # ------------------------------------------------------------------
    # Avance de tick de simulación
    # ------------------------------------------------------------------

    def step(self, auto_decide_with_rules: bool = True) -> list[WorldEvent]:
        """Avanza la simulación un tick. Respeta la pausa estrictamente."""
        if self.state.clock.paused:
            return []

        prev_day = self.state.clock.day
        self.state.clock = advance_clock(
            self.state.clock, self.settings.minutes_per_tick
        )
        tick = self.state.clock.tick

        # 0. Si cambió el día, cerrar crónica diaria y rotar estación/clima
        if self.state.clock.day > prev_day:
            self._recompute_global_resources()
            summary = self._generate_base_daily_summary(prev_day)
            self.daily_summaries[prev_day] = summary
            self.state.daily_summaries = self.get_daily_summaries()
            if prev_day not in self._pending_summary_days:
                self._pending_summary_days.append(prev_day)
            self._record_event(
                event_type="world",
                actor_id=None,
                target_id=None,
                description=f"Cierra el Día {prev_day}: {summary.headline}",
                metadata={"closed_day": prev_day, "new_day": self.state.clock.day},
            )
            self._advance_environment_for_new_day()
            pressure.new_day(self)
            politics.advance_politics_for_new_day(self)
            society.advance_society_for_new_day(self)
            self.save()
            self._forget_old_history()
        else:
            # Limpiar banner temporal vencido y actualizar temperatura por fase del día
            if (
                self._banner_expires_tick is not None
                and tick >= self._banner_expires_tick
            ):
                self.state.environment.active_banner = None
                self._banner_expires_tick = None
            self._update_temperature()

        # 1. Regeneración gradual de nodos de recursos (afectada por estación y clima)
        self._regenerate_resources()

        # 2. Evolución de necesidades, ánimo/rasgos y progreso de acciones activas
        for villager in self.state.villagers:
            self._evolve_needs(villager)
            pressure.body_tick(self, villager)
            combat.advance_health(self, villager)
            self._update_mood_and_traits(villager)
            act = villager.current_action
            if act is not None:
                ev = self._advance_action(villager)
                if act.plan_id is not None and villager.current_action is None:
                    planning.on_action_finished(self, villager, act, ev)

        wildlife.advance(self)
        relationships.check_couples(self)

        # 2b. Reflexión: al empezar el día o tras algo que le haya marcado
        for villager in planning.due_for_reflection(self):
            planning.reflect(self, villager)
            if villager.id not in self._pending_reflections:
                self._pending_reflections.append(villager.id)

        # 3. Decisiones por reglas para habitantes ociosos si está habilitado
        if auto_decide_with_rules:
            for villager in self.get_villagers_needing_decision():
                self.decide_with_rules(villager.id)

        self._recompute_global_resources()
        self._update_scarcity_level()
        economy.update_market_prices(self)

        if tick % self.settings.autosave_interval_ticks == 0:
            self.save()

        return self.take_fresh_events()

    def take_fresh_events(self) -> list[WorldEvent]:
        """Entrega los sucesos registrados desde la última vez, en orden."""
        events, self._fresh_events = self._fresh_events, []
        return events

    def pop_pending_reflections(self) -> list[str]:
        """Habitantes que acaban de reflexionar y a los que el modelo puede dar más hondura."""
        ids, self._pending_reflections = self._pending_reflections, []
        return ids

    def _regenerate_resources(self) -> None:
        env = self.state.environment
        for node in self.state.world_map.resource_nodes:
            if node.amount >= node.max_amount:
                self._regen_accumulator[node.id] = 0.0
                continue
            rate = node.regen_rate
            if node.resource_type in ("food", "herbs"):
                if env.season == "winter":
                    rate *= 0.35
                elif env.weather in ("heatwave", "storm"):
                    rate *= 0.45
                elif env.weather == "rain":
                    rate *= 1.15
                elif env.season == "autumn":
                    rate *= 0.85
                elif env.season == "spring":
                    rate *= 1.1
            acc = self._regen_accumulator.get(node.id, 0.0) + rate
            if acc >= 1.0:
                add_amt = int(acc)
                node.amount = min(node.max_amount, node.amount + add_amt)
                acc -= add_amt
            self._regen_accumulator[node.id] = acc

    def _evolve_needs(self, villager: Villager) -> None:
        action = villager.current_action.action if villager.current_action else "wait"
        hunger_delta = -0.65
        energy_delta = -0.55
        social_delta = -0.35

        if action == "work":
            hunger_delta = -1.0
            energy_delta = -1.2
        elif action == "gather":
            hunger_delta = -0.9
            energy_delta = -0.95
        elif (
            action == "sleep"
            and villager.current_action is not None
            and not villager.current_action.path
            and self._is_at_own_home(villager)
        ):
            hunger_delta = -0.25
            energy_delta = SLEEP_ENERGY_PER_TICK
        elif action == "talk":
            social_delta = +2.0

        # Malherido, el esfuerzo cuesta más
        if action in ("work", "gather") and villager.health < combat.WEAK_HEALTH:
            energy_delta -= 0.3

        # Efecto climático cuando el habitante está al aire libre
        if not self._is_sheltered(villager):
            weather = self.state.environment.weather
            if weather == "storm":
                energy_delta -= 0.70
            elif weather == "rain":
                energy_delta -= 0.40
            elif weather == "heatwave":
                hunger_delta -= 0.25
                energy_delta -= 0.35

        villager.needs.hunger = round(_clamp(villager.needs.hunger + hunger_delta), 2)
        villager.needs.energy = round(_clamp(villager.needs.energy + energy_delta), 2)
        villager.needs.social = round(_clamp(villager.needs.social + social_delta), 2)

    def _advance_action(self, villager: Villager) -> WorldEvent | None:
        act = villager.current_action
        if act is None:
            return None

        moving = {
            "follow": primitives.advance_follow,
            "attack": combat.advance_attack,
            "hunt": combat.advance_hunt,
            "demolish": forestry.advance_demolish,
        }.get(act.action)
        if moving is not None:
            if not moving(self, villager, act):
                return None
            ev = self._complete_action(villager, act)
            villager.current_action = None
            villager.next_decision_tick = (
                self.state.clock.tick + self.settings.decision_cooldown_ticks
            )
            return ev

        # Si hay ruta pendiente, avanzar 1 casilla por tick evitando apilamientos
        # Malherido se huye cojeando: un paso de cada tres
        if (
            act.intention == wildlife.FLEE_INTENT
            and villager.health < combat.WEAK_HEALTH
            and self.state.clock.tick % 3
        ):
            return None

        if act.path:
            next_pos = act.path[0]
            occupied = self._occupied_tiles(villager.id)
            if (next_pos.x, next_pos.y) in occupied:
                self._blocked_ticks[villager.id] = (
                    self._blocked_ticks.get(villager.id, 0) + 1
                )
                if len(act.path) == 1:
                    # El destino final está ocupado: elegir casilla libre cercana
                    if act.action == "sleep":
                        if self._is_at_own_home(villager):
                            act.path = []
                            act.target_position = villager.position
                            villager.current_activity = "Durmiendo en casa"
                            return None
                        new_home = self._resolve_home_tile(villager)
                        if (new_home.x, new_home.y) not in occupied:
                            act.target_position = new_home
                            act.path = find_path(
                                self.state.world_map,
                                villager.position,
                                new_home,
                                blocked=occupied,
                            )
                            return None
                        return None

                    if act.action == "walk":
                        # Ya está adyacente al destino ocupado: quedarse en la casilla libre actual
                        act.path = []
                        act.target_position = villager.position
                        villager.current_action = None
                        villager.next_decision_tick = (
                            self.state.clock.tick + self.settings.decision_cooldown_ticks
                        )
                        villager.current_activity = "Llegó a su destino"
                        return self._record_event(
                            event_type="action",
                            actor_id=villager.id,
                            target_id=act.target_id,
                            description=f"{villager.name} llegó a ({villager.position.x}, {villager.position.y}).",
                        )

                    # Para gather/work/talk/trade: si ya estamos cerca del objetivo, actuar desde aquí
                    ref = act.target_position or next_pos
                    if villager.position.distance_to(ref) <= 2:
                        act.path = []
                        act.target_position = villager.position
                        return None

                    avoid = occupied | self._reserved_tiles(villager.id)
                    alt = self._find_free_tile_near(ref, villager, avoid)
                    act.target_position = alt
                    act.path = find_path(
                        self.state.world_map, villager.position, alt, blocked=occupied
                    )
                    return None

                # Casilla intermedia ocupada: intentar rodear al habitante
                final_goal = act.path[-1]
                detour = find_path(
                    self.state.world_map,
                    villager.position,
                    final_goal,
                    blocked=occupied,
                )
                if detour:
                    act.path = detour
                    next_pos = act.path.pop(0)
                    villager.position = next_pos
                    self._blocked_ticks[villager.id] = 0
                elif self._blocked_ticks[villager.id] >= 3:
                    # Evitar bloqueos permanentes: finalizar desplazamiento en casilla libre
                    self._blocked_ticks[villager.id] = 0
                    if act.action == "sleep" and not self._is_at_own_home(villager):
                        villager.current_action = None
                        villager.next_decision_tick = (
                            self.state.clock.tick + self.settings.decision_cooldown_ticks
                        )
                        villager.current_activity = "Camino a casa bloqueado"
                        return None
                    act.path = []
                    act.target_position = villager.position
                    return None
                else:
                    return None
            else:
                act.path.pop(0)
                villager.position = next_pos
                self._blocked_ticks[villager.id] = 0

            if act.action == "sleep" and not act.path and self._is_at_own_home(villager):
                villager.current_activity = "Durmiendo en casa"

            if act.action == "walk" and not act.path:
                villager.current_action = None
                villager.next_decision_tick = (
                    self.state.clock.tick + self.settings.decision_cooldown_ticks
                )
                villager.current_activity = "Llegó a su destino"
                return self._record_event(
                    event_type="action",
                    actor_id=villager.id,
                    target_id=act.target_id,
                    description=f"{villager.name} llegó a ({villager.position.x}, {villager.position.y}).",
                )
            return None

        # Garantizar que nunca duerma fuera de su propia casa
        if act.action == "sleep" and not self._is_at_own_home(villager):
            dest = self._resolve_home_tile(villager)
            path = find_path(self.state.world_map, villager.position, dest)
            if path:
                act.target_position = dest
                act.path = path
                villager.current_activity = "Yendo a descansar a casa"
                return None
            villager.current_action = None
            villager.next_decision_tick = (
                self.state.clock.tick + self.settings.decision_cooldown_ticks
            )
            villager.current_activity = "No pudo llegar a su casa para dormir"
            return None

        if primitives.chase(self, villager, act):
            return None
        if act.action == "fell_tree" and forestry.reposition(self, villager, act):
            return None

        # Ya está en el lugar: descontar ticks de ejecución
        act.remaining_ticks = max(0, act.remaining_ticks - 1)
        if act.remaining_ticks > 0:
            return None
        # El hambre urgente sí levanta de la cama
        if (
            act.action == "sleep"
            and villager.needs.energy < SLEEP_UNTIL_ENERGY
            and villager.needs.hunger >= 25
        ):
            return None

        # Completar acción y aplicar consecuencias
        ev = self._complete_action(villager, act)
        villager.current_action = None
        villager.next_decision_tick = (
            self.state.clock.tick + self.settings.decision_cooldown_ticks
        )
        return ev

    def _complete_action(
        self, villager: Villager, act: ActiveAction
    ) -> WorldEvent | None:
        tick = self.state.clock.tick

        if act.action == "eat":
            if villager.inventory.get("bread", 0) >= 1:
                villager.inventory["bread"] -= 1
                villager.needs.hunger = round(_clamp(villager.needs.hunger + 55.0), 2)
                villager.needs.energy = round(_clamp(villager.needs.energy + 10.0), 2)
                villager.mood = round(_clamp(villager.mood + 6.0), 2)
                villager.current_activity = "Disfrutó un pan recién horneado"
                desc = f"{villager.name} comió pan recién horneado."
                self._add_memory(villager.id, [villager.id], 5, desc)
                return self._record_event("action", villager.id, None, desc)
            if villager.inventory.get("remedy", 0) >= 1 and villager.needs.energy < 60:
                villager.inventory["remedy"] -= 1
                villager.health = round(_clamp(villager.health + 15.0), 2)
                villager.needs.energy = round(_clamp(villager.needs.energy + 30.0), 2)
                villager.mood = round(_clamp(villager.mood + 15.0), 2)
                villager.current_activity = "Tomó un remedio herbal"
                desc = f"{villager.name} tomó un remedio herbal y recuperó ánimo y energía."
                self._add_memory(villager.id, [villager.id], 5, desc)
                return self._record_event("action", villager.id, None, desc)
            if villager.inventory.get("food", 0) >= 1:
                villager.inventory["food"] -= 1
                villager.needs.hunger = round(_clamp(villager.needs.hunger + 38.0), 2)
                villager.needs.energy = round(_clamp(villager.needs.energy + 5.0), 2)
                villager.current_activity = "Terminó de comer"
                desc = f"{villager.name} comió una ración de comida."
                self._add_memory(villager.id, [villager.id], 4, desc)
                return self._record_event("action", villager.id, None, desc)
            villager.current_activity = "Sin comida para comer"
            return self._record_event(
                "action",
                villager.id,
                None,
                f"{villager.name} intentó comer pero se quedó sin comida.",
            )

        if act.action == "sleep":
            if not self._is_at_own_home(villager):
                villager.current_activity = "No pudo dormir fuera de su casa"
                return self._record_event(
                    "action",
                    villager.id,
                    villager.home_id,
                    f"{villager.name} no pudo descansar porque no estaba en su propia casa.",
                )
            villager.needs.energy = round(_clamp(villager.needs.energy + 25.0), 2)
            villager.current_activity = "Despertó descansado"
            desc = f"{villager.name} descansó en su casa y recuperó energías."
            self._add_memory(villager.id, [villager.id], 4, desc)
            return self._record_event("action", villager.id, villager.home_id, desc)

        if act.action == "gather":
            node = (
                get_resource_node(self.state.world_map, act.target_id)
                if act.target_id
                else None
            )
            if node is None or node.amount <= 0:
                villager.current_activity = "El recurso se agotó"
                return self._record_event(
                    "action",
                    villager.id,
                    act.target_id,
                    f"{villager.name} llegó al recurso pero ya estaba agotado.",
                )
            max_harvest = economy.harvest_size(villager, node.resource_type)
            amount = min(max_harvest, node.amount)
            node.amount -= amount
            villager.inventory[node.resource_type] = (
                villager.inventory.get(node.resource_type, 0) + amount
            )
            villager.current_activity = f"Recolectó {amount} de {economy.RESOURCE_NAMES[node.resource_type]}"
            desc = f"{villager.name} recolectó {amount} de {economy.RESOURCE_NAMES[node.resource_type]} en {node.name}."
            self._add_memory(villager.id, [villager.id], 5, desc)
            return self._record_event(
                "action",
                villager.id,
                node.id,
                desc,
                metadata={"resource": node.resource_type, "amount": amount},
            )

        if act.action == "work":
            # Crafteo ampliado con conservación estricta:
            # 1) Forja -> weapons o tools (1 stone + 1 wood)
            if (
                act.target_id == "work-smithy"
                and villager.inventory.get("stone", 0) >= 1
                and villager.inventory.get("wood", 0) >= 1
            ):
                villager.inventory["stone"] -= 1
                villager.inventory["wood"] -= 1
                wants_weapons = act.resource == "weapons" or act.resource != "tools" and (
                    "arma" in (act.intention or "").lower()
                    or self.state.politics.regime != "democracy"
                    or "autoritario" in villager.dynamic_traits
                    or "protector" in villager.personality
                )
                produced: ResourceType = "weapons" if wants_weapons else "tools"
                villager.inventory[produced] = villager.inventory.get(produced, 0) + 1
                villager.coins += 2
                if produced == "weapons":
                    self._grant_trait(villager, "armado")
                villager.current_activity = f"Forjó {economy.RESOURCE_NAMES[produced]}"
                desc = f"{villager.name} forjó {economy.RESOURCE_NAMES[produced]} (usando madera y piedra) y ganó 2 monedas."
                self._add_memory(villager.id, [villager.id], 6, desc)
                return self._record_event(
                    "action",
                    villager.id,
                    act.target_id,
                    desc,
                    metadata={"produced": produced, "coins_earned": 2},
                )

            # 2) Panadera en mercado o intención explícita de hornear -> bread (2 food -> 1 bread)
            if (
                act.resource in (None, "bread")
                and (act.target_id == "work-market" or "pan" in (act.intention or "").lower() or "horne" in (act.intention or "").lower())
                and villager.inventory.get("food", 0) >= 2
                and (villager.role == "Panadera" or "pan" in (act.intention or "").lower() or "horne" in (act.intention or "").lower())
            ):
                villager.inventory["food"] -= 2
                villager.inventory["bread"] = villager.inventory.get("bread", 0) + 1
                villager.coins += 2
                villager.current_activity = "Horneó pan"
                desc = f"{villager.name} horneó pan con dos raciones de comida y ganó 2 monedas."
                self._add_memory(villager.id, [villager.id], 6, desc)
                return self._record_event(
                    "action",
                    villager.id,
                    act.target_id,
                    desc,
                    metadata={"consumed": "food", "produced": "bread", "coins_earned": 2},
                )

            # 3) Herbolaria en mercado/botica o intención explícita -> remedy (2 herbs -> 1 remedy)
            if (
                act.resource in (None, "remedy")
                and (act.target_id == "work-market" or "remedio" in (act.intention or "").lower())
                and villager.inventory.get("herbs", 0) >= 2
                and (villager.role == "Herbolaria" or "remedio" in (act.intention or "").lower())
            ):
                villager.inventory["herbs"] -= 2
                villager.inventory["remedy"] = villager.inventory.get("remedy", 0) + 1
                villager.coins += 2
                villager.current_activity = "Preparó un remedio herbal"
                desc = f"{villager.name} preparó un remedio con dos manojos de hierbas y ganó 2 monedas."
                self._add_memory(villager.id, [villager.id], 6, desc)
                return self._record_event(
                    "action",
                    villager.id,
                    act.target_id,
                    desc,
                    metadata={"consumed": "herbs", "produced": "remedy", "coins_earned": 2},
                )

            # 4) Conservación estricta estándar: transforma 1 materia prima en 1 artesanía (craft)
            raw_choice: ResourceType | None = None
            for res in ("wood", "stone", "herbs"):
                if villager.inventory.get(res, 0) >= 1:
                    raw_choice = res  # type: ignore[assignment]
                    break
            if raw_choice is not None:
                villager.inventory[raw_choice] -= 1
                villager.inventory["craft"] = villager.inventory.get("craft", 0) + 1
                villager.coins += 1
                villager.current_activity = f"Elaboró artesanía con {economy.RESOURCE_NAMES[raw_choice]}"
                desc = f"{villager.name} elaboró una pieza de artesanía con {economy.RESOURCE_NAMES[raw_choice]}."
                self._add_memory(villager.id, [villager.id], 6, desc)
                return self._record_event(
                    "action",
                    villager.id,
                    act.target_id,
                    desc,
                    metadata={"consumed": raw_choice, "produced": "craft"},
                )
            villager.current_activity = "Realizó tareas de mantenimiento"
            desc = f"{villager.name} realizó tareas de mantenimiento en la zona de trabajo."
            self._add_memory(villager.id, [villager.id], 4, desc)
            return self._record_event("action", villager.id, act.target_id, desc)

        if act.action in primitives.PRIMITIVES:
            return primitives.complete(self, villager, act)

        if act.action == "talk":
            return relationships.complete_conversation(self, villager, act)

        if act.action == "trade":
            return economy.complete_trade(self, villager, act)

        if act.action == "build":
            return construction.complete_building(self, villager)

        if act.action in {"run_for_mayor", "vote", "propose_law", "decree"}:
            return politics.complete_political_action(self, villager, act)

        # wait / fallback
        villager.current_activity = "Observando la aldea"
        return self._record_event(
            "action",
            villager.id,
            None,
            f"{villager.name} esperó un momento observando el entorno.",
            metadata={"tick": tick},
        )

    # ------------------------------------------------------------------
    # Utilidades internas
    # ------------------------------------------------------------------

    def _note_wanted(self, villager: Villager, proposal: Proposal) -> None:
        """Quiso proponer algo que ya espera votos: que lo recuerde y lo vote primero."""
        origin = f"wanted:{proposal.id}"
        if proposal in autonomy.votable_proposals(self, villager) and not any(
            m.origin_id == origin for m in self.memories.get(villager.id, [])
        ):
            self._add_memory(
                villager.id, [villager.id, proposal.author_id], 5,
                f"Quise proponer algo que ya está en el tablón: «{proposal.title}». Aún puedo votarlo.",
                is_private=True, origin_id=origin,
            )

    def _add_memory(
        self,
        owner_id: str,
        participants: list[str],
        importance: int,
        description: str,
        is_private: bool = False,
        **about: Any,
    ) -> Memory:
        mem = Memory(
            id=f"mem-{self.state.clock.tick}-{owner_id}-{uuid.uuid4().hex[:6]}",
            owner_id=owner_id,
            tick=self.state.clock.tick,
            day=self.state.clock.day,
            time_str=self.state.clock.time_str,
            participants=participants,
            importance=importance,
            description=description,
            is_private=is_private,
            **about,
        )
        owner_list = self.memories.setdefault(owner_id, [])
        owner_list.append(mem)
        # Acotar la RAM: siempre lo reciente y, de lo antiguo, lo más importante
        if len(owner_list) > 300:
            old, recent = owner_list[:-60], owner_list[-60:]
            old.sort(key=lambda m: (m.importance, m.tick), reverse=True)
            self.memories[owner_id] = sorted(old[:180], key=lambda m: m.tick) + recent
        return mem

    def _record_event(
        self,
        event_type: EventType,
        actor_id: str | None,
        target_id: str | None,
        description: str,
        speech: str | None = None,
        metadata: dict | None = None,
    ) -> WorldEvent:
        ev = WorldEvent(
            id=f"ev-{self.state.clock.tick}-{uuid.uuid4().hex[:8]}",
            tick=self.state.clock.tick,
            day=self.state.clock.day,
            time_str=self.state.clock.time_str,
            event_type=event_type,
            actor_id=actor_id,
            target_id=target_id,
            description=description,
            speech=speech,
            metadata=metadata or {},
        )
        self.events.append(ev)
        self._fresh_events.append(ev)
        if len(self.events) > self.settings.max_recent_events * 3:
            self.events = self.events[-self.settings.max_recent_events * 2 :]
        self.state.recent_events = self.events[-self.settings.max_recent_events :]
        return ev

    def _is_at_own_home(self, villager: Villager) -> bool:
        home_zone = get_zone_by_id(self.state.world_map, villager.home_id)
        if home_zone is not None:
            return (
                home_zone.x <= villager.position.x < home_zone.x + home_zone.width
                and home_zone.y <= villager.position.y < home_zone.y + home_zone.height
            )
        return villager.position == villager.home_position

    def _is_inside_other_house(self, x: int, y: int, villager_id: str) -> bool:
        for zone in self.state.world_map.zones:
            if zone.zone_type != "house" or zone.owner_id == villager_id:
                continue
            if zone.x <= x < zone.x + zone.width and zone.y <= y < zone.y + zone.height:
                return True
        return False

    def _occupied_tiles(self, exclude_id: str | None = None) -> set[tuple[int, int]]:
        return {
            (v.position.x, v.position.y)
            for v in self.state.villagers
            if v.id != exclude_id
        }

    def _reserved_tiles(self, exclude_id: str | None = None) -> set[tuple[int, int]]:
        reserved: set[tuple[int, int]] = set()
        for v in self.state.villagers:
            if v.id == exclude_id or v.current_action is None:
                continue
            if v.current_action.target_position is not None:
                reserved.add(
                    (
                        v.current_action.target_position.x,
                        v.current_action.target_position.y,
                    )
                )
        return reserved

    def _resolve_home_tile(self, villager: Villager) -> Position:
        occupied = self._occupied_tiles(villager.id)
        home_zone = get_zone_by_id(self.state.world_map, villager.home_id)
        candidates: list[Position] = [villager.home_position]
        if home_zone is not None:
            for ty in range(home_zone.y, home_zone.y + home_zone.height):
                for tx in range(home_zone.x, home_zone.x + home_zone.width):
                    pos = Position(x=tx, y=ty)
                    if pos not in candidates:
                        candidates.append(pos)
        for pos in candidates:
            if (
                is_walkable(self.state.world_map, pos.x, pos.y)
                and (pos.x, pos.y) not in occupied
            ):
                return pos
        return find_nearest_walkable(self.state.world_map, villager.home_position)

    def _clear_villager_conversation(self, villager: Villager) -> None:
        villager.active_conversation_with = None
        villager.conversation_type = None
        villager.conversation_participants = []
        villager.conversation_turns_left = 0
        villager.last_heard_speech = None

    def _is_in_social_hub(self, pos: Position) -> bool:
        banner = (self.state.environment.active_banner or "").lower()
        if "festival" in banner or "mercader" in banner:
            return True
        plaza = get_zone_by_id(self.state.world_map, "plaza-central")
        if plaza is None:
            return False
        return (
            plaza.x - 2 <= pos.x < plaza.x + plaza.width + 2
            and plaza.y - 2 <= pos.y < plaza.y + plaza.height + 2
        )

    def _active_group_count(self) -> int:
        groups: set[tuple[str, ...]] = set()
        for v in self.state.villagers:
            if v.conversation_type == "group" and len(v.conversation_participants) >= 3:
                groups.add(tuple(sorted(v.conversation_participants)))
        return len(groups)

    def _personal_space_score(
        self,
        pos: Position,
        villager: Villager,
        ignore_ids: set[str] | None = None,
    ) -> tuple[int, int, int]:
        """Mayor es mejor: maximiza distancia mínima a otros y penaliza aglomeraciones/1:1 ajenos."""
        ignored = (ignore_ids or set()) | {villager.id}
        other_positions = [
            v.position for v in self.state.villagers if v.id not in ignored
        ]
        if not other_positions:
            return (0, 10, 0)
        min_dist = min(pos.distance_to(p) for p in other_positions)
        near_crowd = sum(1 for p in other_positions if pos.distance_to(p) <= 2)
        near_private_pair = sum(
            1
            for v in self.state.villagers
            if v.id not in ignored
            and v.conversation_type == "one_on_one"
            and pos.distance_to(v.position) <= 2
        )
        # Penalizar fuerte si hay >=2 vecinos pegados o una pareja 1:1 ajena
        crowd_penalty = -(near_crowd * 3 if near_crowd >= 2 else near_crowd) - near_private_pair * 4
        return (crowd_penalty, min(min_dist, 6), -villager.position.distance_to(pos))

    def _find_spacious_tile_in_zone(
        self,
        zone,
        villager: Villager,
        avoid: set[tuple[int, int]],
    ) -> Position:
        occupied_only = self._occupied_tiles(villager.id)
        for block_set in (avoid, occupied_only):
            candidates: list[Position] = []
            for ty in range(zone.y, zone.y + zone.height):
                for tx in range(zone.x, zone.x + zone.width):
                    if not is_walkable(self.state.world_map, tx, ty):
                        continue
                    if (tx, ty) in block_set:
                        continue
                    candidates.append(Position(x=tx, y=ty))
            if candidates:
                candidates.sort(
                    key=lambda p: self._personal_space_score(p, villager),
                    reverse=True,
                )
                return candidates[0]
        return self._find_free_tile_near(zone.center, villager, avoid)

    def _find_free_tile_near(
        self,
        target: Position,
        villager: Villager,
        avoid: set[tuple[int, int]],
        prefer_adjacent: bool = False,
        allow_other_houses: bool = False,
        max_radius: int = 8,
    ) -> Position:
        start_radius = 1 if prefer_adjacent else 0
        occupied_only = self._occupied_tiles(villager.id)
        buildings = building_tiles(self.state.world_map) if prefer_adjacent else {}
        target_building = buildings.get((target.x, target.y))

        for block_set in (avoid, occupied_only):
            for radius in range(start_radius, max_radius + 1):
                ring: list[Position] = []
                for dx in range(-radius, radius + 1):
                    for dy in range(-radius, radius + 1):
                        if abs(dx) != radius and abs(dy) != radius:
                            continue
                        nx, ny = target.x + dx, target.y + dy
                        if not is_walkable(self.state.world_map, nx, ny):
                            continue
                        if (nx, ny) in block_set:
                            continue
                        if not allow_other_houses and self._is_inside_other_house(
                            nx, ny, villager.id
                        ):
                            continue
                        ring.append(Position(x=nx, y=ny))
                if ring:
                    # Al acercarse a alguien, no quedarse al otro lado de su pared
                    ring.sort(
                        key=lambda p: (
                            buildings.get((p.x, p.y)) is target_building,
                            self._personal_space_score(p, villager),
                        ),
                        reverse=True,
                    )
                    return ring[0]

        return find_nearest_walkable(self.state.world_map, target)

    def _place_scenery(self) -> None:
        """Actualiza el mapa cargado y rehace las rutas que cruzaban un obstáculo."""
        world_map = self.state.world_map
        place_scenery(
            world_map, self.state.villagers, self.state.politics.active_construction
        )
        for villager in self.state.villagers:
            act = villager.current_action
            if act and any(not is_walkable(world_map, p.x, p.y) for p in act.path):
                act.path = find_path(world_map, villager.position, act.path[-1])

    def _expand_old_map(self) -> None:
        """Amplía una sola vez las partidas de 48x36 y desplaza todo lo que tenía sitio."""
        world_map = self.state.world_map
        if (world_map.width, world_map.height) != (TOWN_WIDTH, TOWN_HEIGHT):
            return
        expand_map(world_map)

        def move(pos: Position | None) -> None:
            if pos is not None:
                pos.x += OFFSET_X
                pos.y += OFFSET_Y

        for villager in self.state.villagers:
            move(villager.position)
            move(villager.home_position)
            act = villager.current_action
            if act is not None:
                # Una misma posición puede estar compartida: se copia antes de moverla
                act.path = [p.model_copy() for p in act.path]
                for pos in act.path:
                    move(pos)
                if act.target_position is not None:
                    act.target_position = act.target_position.model_copy()
                    move(act.target_position)
        for animal in self.state.animals:
            move(animal.position)
        project = self.state.politics.active_construction
        if project is not None:
            project.x += OFFSET_X
            project.y += OFFSET_Y
        self.save()

    def _resolve_overlapping_villagers(self) -> None:
        seen: set[tuple[int, int]] = set()
        for villager in self.state.villagers:
            key = (villager.position.x, villager.position.y)
            if key not in seen:
                seen.add(key)
                continue
            free_pos = self._find_free_tile_near(
                villager.position, villager, avoid=seen, prefer_adjacent=True
            )
            villager.position = free_pos
            seen.add((free_pos.x, free_pos.y))

    def _collect_events_for_day(self, day: int) -> list[WorldEvent]:
        by_id: dict[str, WorldEvent] = {}
        if self.repository is not None:
            for ev in self.repository.load_events_for_day(day):
                by_id[ev.id] = ev
        for ev in self.events:
            if ev.day == day:
                by_id[ev.id] = ev
        return sorted(by_id.values(), key=lambda e: (e.tick, e.id))

    def _generate_base_daily_summary(self, day: int) -> DailySummary:
        day_events = self._collect_events_for_day(day)
        conversations = [e for e in day_events if e.event_type == "conversation"]
        trades = [e for e in day_events if e.event_type == "trade"]
        actions = [e for e in day_events if e.event_type == "action"]
        decisions = [e for e in day_events if e.event_type == "decision"]

        stats: dict[str, int] = {
            "conversations": len(conversations),
            "trades": len(trades),
            "actions": len(actions),
            "decisions": len(decisions),
            "events": len(day_events),
            "food_total": int(self.state.global_resources.get("food", 0)),
            "wood_total": int(self.state.global_resources.get("wood", 0)),
            "stone_total": int(self.state.global_resources.get("stone", 0)),
            "herbs_total": int(self.state.global_resources.get("herbs", 0)),
            "craft_total": int(self.state.global_resources.get("craft", 0)),
        }

        highlights: list[str] = []
        seen_desc: set[str] = set()
        for bucket in (trades, conversations, actions):
            for ev in bucket:
                if ev.description in seen_desc:
                    continue
                seen_desc.add(ev.description)
                highlights.append(f"[{ev.time_str}] {ev.description}")
                if len(highlights) >= 5:
                    break
            if len(highlights) >= 5:
                break

        if not highlights:
            highlights.append(
                f"Jornada tranquila en Aldea Aether durante el Día {day}."
            )

        if len(trades) >= 2:
            headline = f"Día {day}: intensa actividad comercial en Aldea Aether"
        elif len(conversations) >= 3:
            headline = f"Día {day}: conversaciones y vida social en la plaza"
        elif len(actions) >= 5:
            headline = f"Día {day}: jornada de trabajo y recolección en la aldea"
        else:
            headline = f"Día {day}: jornada apacible en Aldea Aether"

        name_by_id = {v.id: v.name for v in self.state.villagers}
        actor_counts = Counter(
            name_by_id.get(e.actor_id, e.actor_id)
            for e in day_events
            if e.actor_id is not None
        )
        top_actors = [name for name, _ in actor_counts.most_common(2)]
        actors_phrase = (
            f" Los vecinos más activos fueron {' y '.join(top_actors)}."
            if top_actors
            else ""
        )

        summary_text = (
            f"Durante el Día {day} se registraron {len(day_events)} sucesos en Aldea Aether, "
            f"incluyendo {len(conversations)} conversaciones, {len(trades)} intercambios y "
            f"{len(actions)} acciones completadas.{actors_phrase} "
            f"Al cierre del día la aldea cuenta con {stats['food_total']} de comida, "
            f"{stats['wood_total']} de madera, {stats['stone_total']} de piedra y "
            f"{stats['craft_total']} de artesanía."
        )

        closing_tick = (
            max((e.tick for e in day_events), default=self.state.clock.tick)
            if day < self.state.clock.day
            else self.state.clock.tick
        )
        return DailySummary(
            day=day,
            tick=closing_tick,
            headline=headline,
            summary=summary_text,
            highlights=highlights,
            stats=stats,
            source="rules_demo",
        )

    def _oldest_kept_day(self) -> int:
        days = self.settings.history_days
        return max(1, self.state.clock.day - days) if days > 0 else 1

    def _forget_old_history(self) -> None:
        """Con límite de historia, borra lo antiguo salvo los recuerdos que aún se usan."""
        oldest = self._oldest_kept_day()
        if oldest <= 1:
            return
        self.daily_summaries = {
            day: ds for day, ds in self.daily_summaries.items() if day >= oldest
        }
        self.state.daily_summaries = self.get_daily_summaries()
        if self.repository is not None:
            in_use = [m.id for owned in self.memories.values() for m in owned]
            self.repository.forget_before(oldest, in_use)

    def _backfill_missing_daily_summaries(self) -> None:
        """Genera resúmenes base retroactivos para días anteriores sin crónica guardada."""
        created_any = False
        for past_day in range(self._oldest_kept_day(), self.state.clock.day):
            if past_day in self.daily_summaries:
                continue
            day_events = self._collect_events_for_day(past_day)
            if not day_events:
                continue
            ds = self._generate_base_daily_summary(past_day)
            self.daily_summaries[past_day] = ds
            if self.repository is not None:
                self.repository.save_daily_summary(ds)
            created_any = True
        self.state.daily_summaries = self.get_daily_summaries()
        if created_any:
            self.save()

    # ------------------------------------------------------------------
    # Intervenciones de administrador ("Modo Dios") y entorno climático
    # ------------------------------------------------------------------

    def apply_admin_intervention(self, req: AdminInterventionRequest) -> WorldEvent:
        """Aplica una intervención del administrador con efectos reales, recuerdos y persistencia."""
        tick = self.state.clock.tick
        kind = req.kind

        if kind == "festival":
            self.state.environment.active_banner = "Festival en la Plaza del Sol"
            self._banner_expires_tick = tick + 60
            desc = "Se celebra un gran festival en la Plaza del Sol. Todos los habitantes comparten alegría y música."
            for v in self.state.villagers:
                v.needs.social = round(_clamp(v.needs.social + 25.0), 2)
                v.needs.energy = round(_clamp(v.needs.energy + 10.0), 2)
                self._add_memory(v.id, [v.id], 8, desc)
            ev = self._record_event(
                "system", None, "plaza-central", desc, metadata={"intervention": kind}
            )

        elif kind == "merchant_visit":
            self.state.environment.active_banner = "Visita de mercaderes ambulantes"
            self._banner_expires_tick = tick + 50
            desc = "Unos mercaderes ambulantes visitan Aldea Aether y reparten suministros y artesanías."
            for idx, v in enumerate(self.state.villagers):
                if idx % 2 == 0:
                    v.inventory["food"] = v.inventory.get("food", 0) + 1
                    v.inventory["craft"] = v.inventory.get("craft", 0) + 1
                else:
                    v.inventory["wood"] = v.inventory.get("wood", 0) + 1
                    v.inventory["herbs"] = v.inventory.get("herbs", 0) + 1
                self._add_memory(v.id, [v.id], 7, desc)
            self._recompute_global_resources()
            self._update_scarcity_level()
            ev = self._record_event(
                "system", None, "work-market", desc, metadata={"intervention": kind}
            )

        elif kind == "storm":
            self.state.environment.weather = "storm"
            self.state.environment.active_banner = "Tormenta sobre Aldea Aether"
            self._banner_expires_tick = tick + 45
            self._update_temperature()
            desc = "Una tormenta repentina cubre Aldea Aether; los vecinos buscan refugio en casas y talleres."
            for v in self.state.villagers:
                self._add_memory(v.id, [v.id], 7, desc)
            ev = self._record_event(
                "system", None, None, desc, metadata={"intervention": kind, "weather": "storm"}
            )

        elif kind == "bountiful_harvest":
            for node in self.state.world_map.resource_nodes:
                if node.resource_type in ("food", "herbs"):
                    node.amount = node.max_amount
            if self.state.environment.weather in ("storm", "heatwave"):
                self.state.environment.weather = "sunny"
            self.state.environment.active_banner = "Cosecha abundante en los huertos"
            self._banner_expires_tick = tick + 60
            self._update_temperature()
            self._update_scarcity_level()
            desc = "Una cosecha extraordinaria llena de alimentos y hierbas todos los huertos de la aldea."
            for v in self.state.villagers:
                self._add_memory(v.id, [v.id], 7, desc)
            ev = self._record_event(
                "system", None, "farm-east", desc, metadata={"intervention": kind}
            )

        elif kind == "whisper":
            if not req.target_villager_id:
                raise ValueError("La intervención 'whisper' requiere target_villager_id.")
            target = self.get_villager(req.target_villager_id)
            if target is None:
                raise KeyError(f"Habitante no encontrado: {req.target_villager_id}")
            msg = (req.message or "").strip()
            if not msg:
                raise ValueError("La intervención 'whisper' requiere un mensaje.")
            self._add_memory(
                target.id,
                [target.id],
                9,
                f"Una corazonada interior te susurra: «{msg}»",
                is_private=True,
            )
            target.next_decision_tick = min(target.next_decision_tick, tick)
            ev = self._record_event(
                "system",
                None,
                target.id,
                f"El administrador envió un susurro privado a {target.name}.",
                metadata={"intervention": kind, "private": True},
            )

        elif kind == "announcement":
            msg = (req.message or "").strip()
            if not msg:
                raise ValueError("La intervención 'announcement' requiere un mensaje.")
            self.state.environment.active_banner = msg[:120]
            self._banner_expires_tick = tick + 60
            desc = f"Anuncio global en Aldea Aether: «{msg}»"
            for v in self.state.villagers:
                self._add_memory(v.id, [v.id], 8, desc)
            ev = self._record_event(
                "system", None, None, desc, speech=msg, metadata={"intervention": kind}
            )

        elif kind == "trigger_election":
            ev = politics.start_election(self, forced=True)
        else:
            raise ValueError(f"Intervención no soportada: {kind}")

        self.save()
        return ev

    def build_interview_context(self, villager_id: str, question: str) -> dict:
        """Construye el contexto completo para entrevistar en personaje a un habitante."""
        villager = self.get_villager(villager_id)
        if villager is None:
            raise KeyError(f"Habitante no encontrado: {villager_id}")

        name_by_id = {v.id: v.name for v in self.state.villagers}
        rels = [
            {
                "target_id": r.target_id,
                "target_name": name_by_id.get(r.target_id, r.target_id),
                "affinity": r.affinity,
                "trust": r.trust,
                "summary": r.summary,
            }
            for r in self.get_relationships(villager_id)[:5]
        ]
        mems = [
            f"[Día {m.day} {m.time_str}] {m.description}"
            for m in self.get_memories(
                villager_id, limit=8, include_private=True, query=question
            )
        ]
        recent_evs = [
            f"[Día {e.day} {e.time_str}] {e.description}"
            for e in self.events
            if e.actor_id == villager_id or e.target_id == villager_id
        ][-5:]

        pol = self.state.politics
        return {
            "question": question,
            "villager": {
                "id": villager.id,
                "name": villager.name,
                "role": villager.role,
                "personality": villager.personality,
                "dynamic_traits": villager.dynamic_traits,
                "backstory": villager.backstory,
                "mood": villager.mood,
                "mood_label": villager.mood_label,
                "needs": villager.needs.model_dump(),
                "coins": villager.coins,
                "inventory": villager.inventory,
                "current_activity": villager.current_activity,
                "last_intention": villager.last_intention,
                "goals": villager.goals,
                "social": autonomy.build_context(self, villager),
                "last_reflection": villager.last_reflection,
            },
            "clock": {
                "day": self.state.clock.day,
                "time_str": self.state.clock.time_str,
                "day_phase": self.state.clock.day_phase,
            },
            "environment": self.state.environment.model_dump(),
            "politics": {
                "regime": pol.regime,
                "mayor_name": pol.mayor_name,
                "election_active": pol.election_active,
                "next_election_day": pol.next_election_day,
                "laws": [law.title for law in pol.laws[-5:]],
                "open_proposals": [p.title for p in pol.proposals if p.status == "open"][-5:],
                "active_construction": (
                    pol.active_construction.name if pol.active_construction else None
                ),
            },
            "memories": mems,
            "relationships": rels,
            "recent_events": recent_evs,
        }

    def _update_mood_and_traits(self, villager: Villager) -> None:
        avg_need = (
            villager.needs.hunger + villager.needs.energy + villager.needs.social
        ) / 3.0
        delta = 0.0
        if avg_need < 35:
            delta -= 0.8
        elif avg_need > 72:
            delta += 0.45

        if self.state.environment.weather == "storm":
            delta -= 0.25
        elif self.state.environment.weather == "sunny":
            delta += 0.15
        if self.state.environment.scarcity_level == "scarce":
            delta -= 0.35
        if (
            self.state.politics.regime == "dictatorship"
            and villager.id != self.state.politics.mayor_id
        ):
            delta -= 0.25

        villager.mood = round(_clamp(villager.mood + delta), 2)
        if villager.mood >= 80:
            villager.mood_label = "eufórico"
        elif villager.mood >= 60:
            villager.mood_label = "sereno"
        elif villager.mood >= 40:
            villager.mood_label = "inquieto"
        elif villager.mood >= 20:
            villager.mood_label = "tenso"
        else:
            villager.mood_label = "agotado"

        if villager.inventory.get("weapons", 0) >= 1:
            self._grant_trait(villager, "armado")
        if villager.coins >= 25:
            self._grant_trait(villager, "ambicioso")
        if villager.mood < 28:
            self._grant_trait(villager, "desconfiado")

    def _grant_trait(self, villager: Villager, trait: str) -> None:
        if trait not in villager.dynamic_traits:
            villager.dynamic_traits.append(trait)
            if len(villager.dynamic_traits) > 5:
                villager.dynamic_traits = villager.dynamic_traits[-5:]

    def _advance_environment_for_new_day(self) -> WorldEvent | None:
        day = self.state.clock.day
        new_season = SEASONS[((day - 1) // 3) % len(SEASONS)]
        season_changed = new_season != self.state.environment.season
        self.state.environment.season = new_season

        weights = _SEASON_WEATHER_WEIGHTS[new_season]
        weathers = [w for w, _ in weights]
        probs = [p for _, p in weights]
        new_weather = self._rng.choices(weathers, weights=probs, k=1)[0]
        self.state.environment.weather = new_weather
        self.state.environment.active_banner = None
        self._banner_expires_tick = None
        self._update_temperature()
        self._update_scarcity_level()

        if season_changed:
            return self._record_event(
                "world",
                None,
                None,
                f"Comienza {SEASON_NAMES[new_season]} en Aldea Aether ({WEATHER_NAMES[new_weather]}, {self.state.environment.temperature_c} °C).",
                metadata={"season": new_season, "weather": new_weather},
            )
        return self._record_event(
            "world",
            None,
            None,
            f"Amanece el Día {day} con {WEATHER_NAMES[new_weather]} ({self.state.environment.temperature_c} °C, {SCARCITY_NAMES[self.state.environment.scarcity_level]}).",
            metadata={"season": new_season, "weather": new_weather},
        )

    def _update_temperature(self) -> None:
        env = self.state.environment
        base = _SEASON_BASE_TEMP[env.season] + _WEATHER_TEMP_OFFSET[env.weather]
        phase = self.state.clock.day_phase
        phase_offset = {"dawn": -2, "morning": 0, "afternoon": 3, "evening": -1, "night": -4}[phase]
        env.temperature_c = base + phase_offset

    def _update_scarcity_level(self) -> None:
        food_nodes = [
            n for n in self.state.world_map.resource_nodes if n.resource_type == "food"
        ]
        total_node_food = sum(n.amount for n in food_nodes)
        max_node_food = max(1, sum(n.max_amount for n in food_nodes))
        ratio = total_node_food / max_node_food
        village_food = int(self.state.global_resources.get("food", 0))

        if ratio < 0.25 or village_food < 12:
            self.state.environment.scarcity_level = "scarce"
        elif ratio < 0.55 or village_food < 22:
            self.state.environment.scarcity_level = "low"
        else:
            self.state.environment.scarcity_level = "normal"

    def _is_sheltered(self, villager: Villager) -> bool:
        if self._is_at_own_home(villager):
            return True
        tile = self.state.world_map.tiles[villager.position.y][villager.position.x]
        return tile in ("house", "work_zone")

    def _recompute_global_resources(self) -> None:
        totals: dict[ResourceType, int] = {r: 0 for r in ALL_RESOURCES}
        for v in self.state.villagers:
            for r in ALL_RESOURCES:
                totals[r] += int(v.inventory.get(r, 0))
        self.state.global_resources = totals

    def _describe_activity(self, villager: Villager, act: ActiveAction) -> str:
        if act.action == "eat":
            return "Comiendo"
        if act.action == "sleep":
            return "Yendo a descansar a casa" if act.path else "Durmiendo en casa"
        if act.action == "gather":
            return "Recolectando recursos"
        if act.action == "work":
            return "Trabajando en el taller"
        if act.action == "talk":
            target = self.get_villager(act.target_id) if act.target_id else None
            return f"Conversando con {target.name}" if target else "Conversando"
        if act.action == "trade":
            target = self.get_villager(act.target_id) if act.target_id else None
            return f"Intercambiando con {target.name}" if target else "Intercambiando"
        if act.action == "walk":
            return "Caminando por la aldea"
        if act.action == "build":
            return "Construyendo edificio comunal"
        if act.action == "run_for_mayor":
            return "Postulándose a la alcaldía"
        if act.action == "vote":
            return "Votando en la plaza"
        if act.action == "propose_law":
            return "Publicando propuesta en el tablón"
        if act.action == "decree":
            return "Promulgando decreto"
        if act.action in primitives.PRIMITIVES:
            return primitives.describe(self, act)
        return "Observando la aldea"

"""Decisor basado en reglas para el modo demostración y respaldo determinista."""

from __future__ import annotations

import random

from app.schemas import (
    EnvironmentState,
    LLMDecision,
    PoliticsState,
    ResourceNode,
    ResourceType,
    Villager,
    WorldClock,
    WorldMap,
)
from app.simulation.economy import RESOURCE_NAMES
from app.simulation.world_map import get_zone_by_id


# Distancia a la que un recurso del bosque entra en la rutina
WILD_REACH = 14

_GREETINGS = [
    "¡Buenos días, {target}! ¿Cómo va tu jornada?",
    "Hola {target}, ¿has visto cómo está la aldea hoy?",
    "Qué bien encontrarte, {target}. ¿Te apetece charlar un momento?",
    "¿Todo bien por tu zona, {target}? Yo sigo con mis tareas.",
    "{target}, estaba pensando en organizar mejor los recursos de la aldea.",
]

_REPLIES = [
    "Totalmente de acuerdo, {target}. Así nos irá mejor a todos.",
    "Me alegra oír eso, {target}. Yo también pienso colaborar hoy.",
    "Qué interesante lo que cuentas, {target}. Estaré atento.",
    "Buena idea, {target}. Si necesitas ayuda, cuenta conmigo.",
]


class RuleBasedDecider:
    """Modo demostración / respaldo por reglas, claramente etiquetado como rules_demo."""

    def __init__(self, seed: int = 42) -> None:
        self._rng = random.Random(seed)

    def decide(
        self,
        villager: Villager,
        all_villagers: list[Villager],
        world_map: WorldMap,
        clock: WorldClock,
        environment: EnvironmentState | None = None,
        politics: PoliticsState | None = None,
        civic: bool = True,
    ) -> LLMDecision:
        # -1. Participación electoral en modo demo/reglas si hay elección activa
        if civic and politics is not None and politics.election_active:
            if (
                villager.id not in politics.candidates
                and len(politics.candidates) < 3
                and (
                    "ambiciosa" in villager.personality
                    or "orgulloso" in villager.personality
                    or "líder" in villager.dynamic_traits
                    or self._rng.random() < 0.25
                )
            ):
                return LLMDecision(
                    action="run_for_mayor",
                    speech="Me presento a la alcaldía para guiar a Aldea Aether.",
                    intention="Quiero postularme como candidato a alcalde.",
                )
            if politics.candidates and villager.id not in politics.votes:
                choice = self._rng.choice(politics.candidates)
                return LLMDecision(
                    action="vote",
                    target_id=choice,
                    intention="Voy a emitir mi voto en las elecciones de la aldea.",
                )

        # -0.5. Colaborar en construcción activa si tiene madera o piedra
        if (
            politics is not None
            and politics.active_construction is not None
            and not politics.active_construction.completed
            and villager.needs.hunger >= 42  # primero se come
            and (
                (
                    politics.active_construction.wood_have
                    < politics.active_construction.wood_needed
                    and villager.inventory.get("wood", 0) >= 1
                )
                or (
                    politics.active_construction.stone_have
                    < politics.active_construction.stone_needed
                    and villager.inventory.get("stone", 0) >= 1
                )
            )
            and self._rng.random() < 0.45
        ):
            return LLMDecision(
                action="build",
                building_type=politics.active_construction.building_type,
                intention=f"Aportaré materiales para construir {politics.active_construction.name}.",
            )

        # 0. Responder si está en una conversación multi-turno activa
        if villager.active_conversation_with and villager.conversation_turns_left > 0:
            partner = next(
                (v for v in all_villagers if v.id == villager.active_conversation_with),
                None,
            )
            if partner is not None and villager.position.distance_to(partner.position) <= 6:
                reply = self._rng.choice(_REPLIES).format(
                    target=partner.name.split()[0]
                )
                return LLMDecision(
                    action="talk",
                    target_id=partner.id,
                    target_position=partner.position,
                    speech=reply,
                    intention=f"Respondo a {partner.name} para continuar nuestra conversación.",
                )

        # 1. Hambre urgente
        if villager.needs.hunger < 42:
            if (
                villager.inventory.get("bread", 0) > 0
                or villager.inventory.get("food", 0) > 0
            ):
                return LLMDecision(
                    action="eat",
                    intention="Tengo hambre y voy a comer algo de mi inventario (modo reglas).",
                )
            food_node = self._find_best_resource_node(world_map, villager, {"food"})
            if food_node is not None:
                return LLMDecision(
                    action="gather",
                    target_id=food_node.id,
                    target_position=food_node.position,
                    intention=f"Necesito comida, iré a recolectar en {food_node.name}.",
                )

        # 2. Energía baja, noche avanzada o refugio bajo tormenta/lluvia
        if villager.needs.energy < 35 or (
            clock.day_phase == "night" and villager.needs.energy < 75
        ):
            return LLMDecision(
                action="sleep",
                target_id=villager.home_id,
                target_position=villager.home_position,
                intention="Estoy cansado y voy a descansar a mi casa.",
            )

        if environment is not None and environment.weather in ("storm", "rain"):
            if environment.weather == "storm" and villager.needs.energy < 65:
                return LLMDecision(
                    action="sleep",
                    target_id=villager.home_id,
                    target_position=villager.home_position,
                    intention="Hay tormenta fuera, prefiero refugiarme en casa.",
                )
            work_zones = [z for z in world_map.zones if z.zone_type == "work_zone"]
            if work_zones and self._rng.random() < 0.65:
                zone = self._rng.choice(work_zones)
                return LLMDecision(
                    action="work",
                    target_id=zone.id,
                    target_position=zone.center,
                    intention=f"Con este clima prefiero trabajar a cubierto en {zone.name}.",
                )

        # 3. Necesidad social baja -> priorizar 1:1 con vecino libre o zona social no saturada
        other_villagers = [v for v in all_villagers if v.id != villager.id]
        nearby = [
            v
            for v in other_villagers
            if villager.position.distance_to(v.position) <= 8
        ]
        free_nearby = [v for v in nearby if not v.active_conversation_with]
        if villager.needs.social < 55:
            talk_candidates = free_nearby or [
                v for v in nearby if len(v.conversation_participants) < 4
            ]
            if talk_candidates:
                target = self._rng.choice(talk_candidates)
                line = self._rng.choice(_GREETINGS).format(target=target.name.split()[0])
                return LLMDecision(
                    action="talk",
                    target_id=target.id,
                    target_position=target.position,
                    speech=line,
                    intention=f"Quiero conversar con {target.name} para mantener el ánimo.",
                )
            social_zone = self._pick_uncrowded_zone(world_map, all_villagers, villager)
            if social_zone is not None:
                return LLMDecision(
                    action="walk",
                    target_id=social_zone.id,
                    target_position=social_zone.center,
                    intention=f"Voy hacia {social_zone.name} para despejarme y ver vecinos.",
                )

        # 4. Oportunidad de trueque con vecino cercano
        trade_decision = self._try_find_trade(villager, nearby)
        if trade_decision is not None and self._rng.random() < 0.35:
            return trade_decision

        # 5. Trabajar si tiene materias primas o es su preferencia
        raw_materials = sum(
            villager.inventory.get(res, 0) for res in ("wood", "stone", "herbs")
        )
        if raw_materials >= 2 and self._rng.random() < 0.45:
            work_zones = [z for z in world_map.zones if z.zone_type == "work_zone"]
            if work_zones:
                zone = self._rng.choice(work_zones)
                return LLMDecision(
                    action="work",
                    target_id=zone.id,
                    target_position=zone.center,
                    intention=f"Voy a trabajar en {zone.name} para elaborar productos.",
                )

        # 6. Recolectar recurso preferido o comida
        preferred_resources: set[ResourceType] = {
            r for r in villager.preferences if r in ("food", "wood", "stone", "herbs")  # type: ignore[misc]
        }
        if villager.inventory.get("food", 0) < 2:
            preferred_resources.add("food")
        node = self._find_best_resource_node(
            world_map, villager, preferred_resources or {"food", "wood", "stone", "herbs"}
        )
        if node is not None and self._rng.random() < 0.65:
            return LLMDecision(
                action="gather",
                target_id=node.id,
                target_position=node.position,
                intention=f"Recolectaré recursos en {node.name}.",
            )

        # 7. Conversar si hay alguien libre cerca (evitando saturar corrillos)
        if free_nearby and self._rng.random() < 0.45:
            target = self._rng.choice(free_nearby)
            line = self._rng.choice(_GREETINGS).format(target=target.name.split()[0])
            return LLMDecision(
                action="talk",
                target_id=target.id,
                target_position=target.position,
                speech=line,
                intention=f"Voy a charlar a solas con {target.name}.",
            )

        # 8. Paseo diversificado por zonas poco concurridas o descanso breve
        stroll_zone = self._pick_uncrowded_zone(world_map, all_villagers, villager)
        if stroll_zone is not None and self._rng.random() < 0.6:
            return LLMDecision(
                action="walk",
                target_id=stroll_zone.id,
                target_position=stroll_zone.center,
                intention=f"Daré un paseo por {stroll_zone.name}.",
            )

        return LLMDecision(
            action="wait",
            intention="Observaré un momento cómo transcurre la jornada.",
        )

    def _pick_uncrowded_zone(
        self,
        world_map: WorldMap,
        all_villagers: list[Villager],
        villager: Villager,
    ):
        candidates = [
            z
            for z in world_map.zones
            if z.zone_type in ("plaza", "work_zone", "food_source", "resource_source")
            # Los claros del bosque quedan lejos para un paseo
            and not z.id.startswith("wild-")
        ]
        if not candidates:
            return None
        scored = []
        for z in candidates:
            crowd = sum(
                1
                for other in all_villagers
                if other.id != villager.id
                and other.position.distance_to(z.center) <= 4
            )
            scored.append((crowd, self._rng.random(), z))
        scored.sort(key=lambda item: (item[0], item[1]))
        top_pool = [item[2] for item in scored[:3]]
        return self._rng.choice(top_pool)

    def _find_best_resource_node(
        self,
        world_map: WorldMap,
        villager: Villager,
        allowed_types: set[ResourceType],
    ) -> ResourceNode | None:
        candidates = [
            n
            for n in world_map.resource_nodes
            if n.resource_type in allowed_types and n.amount > 0
            # Con hambre no compensa cruzar el bosque: los claros, solo si pillan cerca
            and not (
                n.id.startswith("node-wild-")
                and villager.position.distance_to(n.position) > WILD_REACH
            )
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda n: villager.position.distance_to(n.position))
        return candidates[0]

    def _try_find_trade(
        self,
        villager: Villager,
        nearby: list[Villager],
    ) -> LLMDecision | None:
        surplus = [
            res
            for res in ("wood", "stone", "herbs", "craft", "food")
            if villager.inventory.get(res, 0) >= 3
        ]
        if not surplus:
            return None
        give_res: ResourceType = surplus[0]  # type: ignore[assignment]
        for other in nearby:
            for want_res in ("food", "wood", "stone", "herbs", "craft"):
                if want_res == give_res:
                    continue
                if other.inventory.get(want_res, 0) >= 2:
                    return LLMDecision(
                        action="trade",
                        target_id=other.id,
                        target_position=other.position,
                        trade_give_resource=give_res,
                        trade_give_amount=1,
                        trade_receive_resource=want_res,  # type: ignore[arg-type]
                        trade_receive_amount=1,
                        speech=f"¿Te parece si cambiamos 1 de {RESOURCE_NAMES[give_res]} por 1 de {RESOURCE_NAMES[want_res]}, {other.name.split()[0]}?",
                        intention=f"Quiero intercambiar {RESOURCE_NAMES[give_res]} por {RESOURCE_NAMES[want_res]} con {other.name}.",
                    )
        return None

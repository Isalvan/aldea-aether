"""Vida social sin modelo: responder, cumplir, votar, robar por hambre o inventar.

También resume la situación social de un habitante para el prompt del modelo.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.schemas import LLMDecision, Proposal, SkillType, SocialRequest, Villager
from app.simulation import (
    combat,
    economy,
    forestry,
    planning,
    relationships,
    pressure,
    society,
    wildlife,
)
from app.simulation.rules_decider import WILD_REACH

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

ROLE_SKILLS: dict[str, dict[SkillType, int]] = {
    "Panadera": {"baking": 3},
    "Carpintero": {"crafting": 3},
    "Herbolaria": {"healing": 3, "gathering": 1},
    "Herrero": {"smithing": 3},
    "Agricultora": {"gathering": 3},
    "Leñador": {"gathering": 2, "crafting": 1},
    "Comerciante": {"crafting": 1},
    "Cantero": {"gathering": 2, "smithing": 1},
    "Explorador": {"gathering": 2},
}

SKILL_FOR_RESOURCE: dict[str, SkillType] = {
    "bread": "baking",
    "remedy": "healing",
    "tools": "smithing",
    "weapons": "smithing",
    "craft": "crafting",
}

_IDEAS = [
    "Organizar una cena con pan para {friend}",
    "Hacer una colecta de comida",
    "Regalar una artesanía a {friend} y hablar con {friend}",
    "Enseñar mi oficio a {friend}",
    "Recoger hierbas y preparar un remedio para regalarlo a {friend}",
    "Convencer a {friend} y levantar una atalaya",
    "Seguir a {friend} para ver en qué anda",
    "Volar sobre el bosque",
    "Hacer que mañana no salga el sol",
]


def seed_skills(engine: SimulationEngine) -> None:
    """Da a cada habitante, también en partidas antiguas, lo que ya sabía por oficio."""
    for villager in engine.state.villagers:
        if not villager.skills:
            villager.skills = dict(ROLE_SKILLS.get(villager.role, {}))


def work_speedup(villager: Villager, resource: str | None) -> int:
    """Ticks que ahorra saber hacer algo. Nunca regala materiales."""
    skill = SKILL_FOR_RESOURCE.get(resource or "")
    level = villager.skills.get(skill, 0) if skill else 0
    return 2 if level >= 3 else 1 if level >= 1 else 0


# Con menos raciones que estas se sale a por más
PANTRY_LOW = 2


def _bond(engine: SimulationEngine, a: str, b: str) -> float:
    rel = engine.relationships.get((a, b))
    villager = engine.get_villager(a)
    # La pareja va por delante
    extra = 25.0 if villager is not None and villager.partner_id == b else 0.0
    return (rel.affinity + rel.trust) / 2 + extra if rel else extra


def _prey_for(engine: SimulationEngine, villager: Villager) -> str | None:
    """Animal que este vecino puede intentar cazar sin jugarse el pellejo."""
    if villager.health < 60:
        return None
    options = []
    for animal in engine.state.animals:
        distance = villager.position.distance_to(animal.position)
        bite = wildlife.SPECIES[animal.species].damage
        helped = any(
            v.current_action and v.current_action.action == "hunt"
            and v.current_action.target_id == animal.id
            for v in engine.state.villagers
        )
        if distance > wildlife.HUNT_RANGE:
            continue
        if bite <= 4 or (
            combat.is_armed(villager) and (animal.species != "bear" or helped)
        ) or (helped and bite <= 10):
            options.append((distance, animal.id))
    return min(options)[1] if options else None


def _hunt(engine: SimulationEngine, villager: Villager, chance: float) -> LLMDecision | None:
    prey = _prey_for(engine, villager)
    if prey is None or engine._autonomy_rng.random() >= chance:
        return None
    return LLMDecision(action="hunt", target_id=prey, intention="Hay caza cerca y nos vendrá bien.")


def _heal(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    if not villager.inventory.get("remedy", 0):
        return None
    if villager.health < 75:
        return LLMDecision(action="heal", intention="Me curaré estas heridas.")
    patients = [
        v for v in engine.state.villagers
        if v.id != villager.id and v.health < 70
        and villager.position.distance_to(v.position) <= 15
        and _bond(engine, villager.id, v.id) >= 10
    ]
    if not patients:
        return None
    patient = max(patients, key=lambda v: _bond(engine, villager.id, v.id))
    return LLMDecision(
        action="heal", target_id=patient.id, intention=f"Voy a curar a {patient.name.split()[0]}."
    )


def _quarrel(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    """Pegarse es raro y siempre por algo."""
    if villager.health < 60:
        return None
    traits = {*villager.personality, *villager.dynamic_traits}
    hot = bool(traits & {"rencoroso", "rebelde", "orgulloso", "burlón", "directo"})
    today = engine.state.clock.day
    memories = engine.memories.get(villager.id, [])
    if any("se lanzó a pegar" in m.description and today - m.day <= 2 for m in memories):
        return None
    robbers = {
        m.about_id for m in memories
        if m.about_id and m.valence <= -3 and today - m.day <= 3 and "robó" in m.description
    }
    for other in engine.state.villagers:
        if (
            other.id == villager.id or combat.is_recovering(other)
            or villager.partner_id == other.id
            or villager.position.distance_to(other.position) > 8
        ):
            continue
        rel = engine.relationships.get((villager.id, other.id))
        affinity = rel.affinity if rel else 0.0
        if other.id in robbers:
            chance = 0.12 if hot else 0.04
        elif affinity < -35:
            chance = 0.08 if hot else 0.02
        elif hot and affinity < 15:
            # El genio basta cuando no hay ningún cariño de por medio
            chance = 0.05
        else:
            continue
        if engine._autonomy_rng.random() < chance:
            return LLMDecision(
                action="attack", target_id=other.id,
                speech=f"¡{other.name.split()[0]}, esto lo arreglamos ahora!",
                intention=f"Estoy harto de {other.name.split()[0]}.",
            )
    return None


def _romance(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    """Declararse a quien más quiere, o pasar a ver a la pareja."""
    rng = engine._autonomy_rng
    partner = engine.get_villager(villager.partner_id) if villager.partner_id else None
    if partner is not None:
        if (
            not combat.is_recovering(partner) and not partner.active_conversation_with
            and villager.position.distance_to(partner.position) <= 15
            and rng.random() < 0.03
        ):
            return LLMDecision(
                action="talk", target_id=partner.id,
                speech=f"{partner.name.split()[0]}, me apetecía verte un rato.",
                intention=f"Quiero estar con {partner.name.split()[0]}.",
            )
        return None
    for rel in sorted(engine.get_relationships(villager.id), key=lambda r: -r.affinity):
        other = engine.get_villager(rel.target_id)
        if rel.affinity < 45 or other is None or engine.llm_active():
            break
        if (
            combat.is_recovering(other)
            or villager.position.distance_to(other.position) > 10
            or relationships.court_problem(engine, villager, other)
        ):
            continue
        if rng.random() < 0.012:
            return LLMDecision(
                action="court", target_id=other.id,
                speech=f"{other.name.split()[0]}, me gustas mucho. ¿Quieres ser mi pareja?",
                intention=f"Voy a decirle a {other.name.split()[0]} lo que siento.",
            )
        return None
    return None


def _town_work(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    """Echar un rato con el hacha, o cumplir un derribo ya aprobado."""
    if villager.needs.energy < 50 or villager.health < 60:
        return None
    rng = engine._autonomy_rng
    for site in forestry.demolishable(engine):
        if forestry.is_approved(engine, site.id) and rng.random() < 0.25:
            return LLMDecision(
                action="demolish", target_id=site.id,
                intention=f"Se ha decidido derribar {site.name} y voy a ayudar.",
            )
    food = villager.inventory.get("food", 0) + villager.inventory.get("bread", 0)
    if not food or villager.needs.hunger < 50 or villager.inventory.get("wood", 0) >= 10:
        return None
    keen = "wood" in villager.preferences or villager.role in ("Leñador", "Carpintero", "Explorador")
    if rng.random() >= (0.6 if keen else 0.3):
        return None
    if forestry.fell_block(engine, villager.id):
        return None
    return LLMDecision(action="fell_tree", intention="Voy a ganarle un poco de sitio al bosque.")


def decide(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    """Decisión social por reglas, o None para seguir con la rutina.

    Con el modelo al mando no vota, pelea, se declara, roba ni entra en grupos.
    """
    if (
        villager.active_conversation_with
        or engine.state.politics.election_active
        or villager.needs.energy < 35
        or engine.state.clock.day_phase == "night" and villager.needs.energy < 75
    ):
        return None
    cure = _heal(engine, villager)
    if cure is not None:
        return cure
    food = villager.inventory.get("food", 0) + villager.inventory.get("bread", 0)
    if villager.needs.hunger < 42:
        return (_hunt(engine, villager, 0.6) if not food else None) or _find_food(engine, villager)
    supply = restock(engine, villager)
    if supply is not None:
        return supply
    if villager.side_plan is not None:
        return None

    for request in society.open_requests_for(engine, villager.id):
        answer = _answer_request(engine, villager, request)
        if answer is not None:
            return answer
    for promise in society.open_promises_of(engine, villager.id):
        has_goods = promise.resource is None or villager.inventory.get(promise.resource, 0) >= promise.amount
        creditor = engine.get_villager(promise.to_id)
        if creditor is not None and combat.is_recovering(creditor) and promise.coins:
            continue
        if has_goods and villager.coins >= promise.coins:
            return LLMDecision(
                action="give", target_id=promise.to_id, resource=promise.resource,
                amount=promise.amount, coins=promise.coins,
                intention="Di mi palabra y voy a cumplirla.", speech="Aquí tienes lo que te debía.",
            )
        if promise.resource is not None and promise.due_day - engine.state.clock.day <= 1:
            step = planning._obtain(engine, villager, promise.resource, "Tengo una promesa por cumplir")
            if isinstance(step, LLMDecision):
                return step
    rules_rule = not engine.llm_active()
    vote = _vote_on_norms(engine, villager) if rules_rule else None
    if vote is not None:
        return vote

    town = _town_work(engine, villager)
    if town is not None:
        return town

    scarce = engine.state.environment.scarcity_level != "normal"
    danger = (
        _hunt(engine, villager, 0.3 if food < 3 or scarce else 0.1)
        or (_quarrel(engine, villager) if rules_rule else None)
        or _romance(engine, villager)
    )
    if danger is not None:
        return danger

    rng = engine._autonomy_rng
    if rng.random() < 0.02:
        friends = [r for r in engine.get_relationships(villager.id) if r.affinity > 0]
        friend = engine.get_villager(friends[0].target_id) if friends else None
        if friend is not None:
            idea = rng.choice(_IDEAS).format(friend=friend.name.split()[0])
            return LLMDecision(
                action="invent", attempt=idea, intention="Se me ha ocurrido algo distinto."
            )
    return None


def restock(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    """Rellenar la despensa de día, antes de que apriete el hambre."""
    pantry = villager.inventory.get("food", 0) + 2 * villager.inventory.get("bread", 0)
    if pantry >= PANTRY_LOW or engine.state.clock.day_phase == "night":
        return None
    nodes = [
        n for n in engine.state.world_map.resource_nodes
        if n.resource_type == "food" and n.amount >= 4
        and (
            not n.id.startswith("node-wild-")
            or villager.position.distance_to(n.position) <= WILD_REACH
        )
    ]
    if not nodes:
        return None
    node = min(nodes, key=lambda n: villager.position.distance_to(n.position))
    return LLMDecision(
        action="gather", target_id=node.id,
        intention=f"Me queda poca comida; voy a por más a {node.name}.",
    )


def _find_food(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    """Con hambre y sin comida: comprar, pedir o, ya desesperado, robar."""
    if villager.inventory.get("food", 0) or villager.inventory.get("bread", 0):
        return None
    nearby = [
        v for v in engine.state.villagers
        if v.id != villager.id and villager.position.distance_to(v.position) <= 8
        and not combat.is_recovering(v)
    ]
    for owner in nearby:
        sells = any(
            g.kind == "business" and g.founder_id == owner.id and g.resource == "bread"
            for g in society.groups_of(engine, owner.id)
        )
        price = engine.state.market_prices.get("bread", 5)
        if (
            sells and owner.inventory.get("bread", 0) >= 1 and villager.coins >= price
            and not society.is_refusing(owner, "trade", villager.id)
        ):
            return LLMDecision(
                action="trade", target_id=owner.id, trade_receive_resource="bread",
                trade_receive_amount=1, trade_coins=price,
                intention=f"Compraré pan en el negocio de {owner.name.split()[0]}.",
            )
    stocked = [v for v in nearby if v.inventory.get("food", 0) >= 2]
    kind = [v for v in stocked if _bond(engine, villager.id, v.id) >= 5]
    asked = {
        r.to_id for r in engine.state.society.requests
        if r.from_id == villager.id and r.created_day >= engine.state.clock.day - 1
    }
    pick = next((v for v in kind if v.id not in asked), None)
    if pick is not None and len(society.open_requests_for(engine, pick.id)) < 4:
        return LLMDecision(
            action="ask", target_id=pick.id, resource="food", amount=1, due_days=2,
            speech=f"{pick.name.split()[0]}, ¿me prestas algo de comer? Te lo devuelvo.",
            intention="No tengo qué comer y confío en que me ayude.",
        )
    honest = {"leal", "empática", "generosa", "protector", "solidario"} & {
        *villager.personality, *villager.dynamic_traits
    }
    if stocked and villager.needs.hunger < (10 if honest else 28) and not engine.llm_active():
        victim = min(stocked, key=lambda v: _bond(engine, villager.id, v.id))
        return LLMDecision(
            action="take", target_id=victim.id, resource="food", amount=1,
            intention="No aguanto más el hambre.",
        )
    return None


def _answer_request(
    engine: SimulationEngine, villager: Villager, request: SocialRequest
) -> LLMDecision | None:
    asker = engine.get_villager(request.from_id)
    if asker is None:
        request.status = "expired"
        return None
    name = asker.name.split()[0]
    if request.group_id is not None and engine.llm_active():
        return None  # Entrar en un grupo, o no, lo contesta el modelo
    if combat.is_recovering(asker):
        return None
    bond = _bond(engine, villager.id, asker.id)
    generous = bool(
        {"generosa", "generoso", "cálida", "empática", "solidario", "amigable"}
        & {*villager.personality, *villager.dynamic_traits}
    )
    willing = bond + (15 if generous else 0) + (10 if request.repay_days else 0) >= 5

    if willing and request.group_id is not None:
        if society.get_group(engine, request.group_id) is not None:
            return LLMDecision(
                action="join_group", target_id=request.group_id, speech="Contad conmigo.",
                intention=f"{name} me ha invitado y me apetece.",
            )
    elif willing and request.skill is not None:
        if villager.skills.get(request.skill, 0) > asker.skills.get(request.skill, 0):
            return LLMDecision(
                action="teach", target_id=asker.id, skill=request.skill,
                speech=f"Claro, {name}. Fíjate bien.", intention=f"Enseñaré a {name} lo que sé.",
            )
    elif willing:
        resource, amount = request.resource, request.amount
        spare = 1 if resource == "food" else 0
        if (
            (resource is None or villager.inventory.get(resource, 0) >= amount + spare)
            and villager.coins >= request.coins
        ):
            return LLMDecision(
                action="give", target_id=asker.id, resource=resource, amount=amount,
                coins=request.coins, speech=f"Toma, {name}.", intention=f"Ayudaré a {name}.",
            )
    return LLMDecision(
        action="refuse", target_id=asker.id, speech=f"Lo siento, {name}, no puede ser.",
        intention=f"No voy a darle a {name} lo que me pide.",
    )


def votable_proposals(engine: SimulationEngine, villager: Villager) -> list[Proposal]:
    return [
        p for p in engine.state.politics.proposals
        if p.status == "open"
        and villager.id not in p.votes_for
        and villager.id not in p.votes_against
        and villager.id in society.norm_voters(engine, p.norm)
    ]


def _vote_on_norms(engine: SimulationEngine, villager: Villager) -> LLMDecision | None:
    proposal = next((p for p in votable_proposals(engine, villager) if p.norm is not None), None)
    if proposal is None or proposal.norm is None:
        return None
    traits = {*villager.personality, *villager.dynamic_traits}
    lean = _bond(engine, villager.id, proposal.author_id) / 20
    if {"independiente", "rebelde"} & traits:
        lean -= 2.0
    if {"protector", "leal", "empática", "prudente", "desconfiado"} & traits:
        lean += 1.5
    if proposal.norm.trigger == "carry_weapons" and villager.inventory.get("weapons", 0):
        lean -= 4.0
    if proposal.norm.trigger in ("assault", "vandalism"):
        lean += 1.0
    if proposal.norm.trigger == "steal" and any(
        m.valence <= -3 for m in engine.memories.get(villager.id, [])
    ):
        lean += 3.0
    support = lean + engine._autonomy_rng.uniform(-1.5, 2.0) >= 0
    return LLMDecision(
        action="vote", target_id=proposal.id, support=support,
        intention=f"Votaré {'a favor' if support else 'en contra'} de «{proposal.title}».",
    )


def build_context(engine: SimulationEngine, villager: Villager) -> dict[str, Any]:
    """Lo que este habitante sabe de su propia situación social. Nada de otros."""
    names = {v.id: v.name for v in engine.state.villagers}

    def plan_text(plan: Any) -> str | None:
        step = planning.current_step(plan)
        return f"{plan.title} (ahora: {step.description})" if step else None

    return {
        **pressure.context_for(engine, villager),
        "goal": plan_text(villager.current_goal),
        "improvising": plan_text(villager.side_plan),
        "opinions": [
            {"target_id": o.target_id, "text": o.text} for o in villager.opinions[-4:]
        ],
        "requests": [
            {
                "from_id": r.from_id,
                "text": f"{names.get(r.from_id)} te pide "
                + (
                    "que te unas a su grupo " + r.group_id if r.group_id
                    else "que le enseñes a " + society.SKILL_NAMES[r.skill] if r.skill
                    else society.goods_text(r.resource, r.amount, r.coins)
                ),
            }
            for r in society.open_requests_for(engine, villager.id)[:3]
        ],
        "promises": [
            f"debes {society.goods_text(p.resource, p.amount, p.coins)} a {p.to_id} antes del D{p.due_day}"
            for p in society.open_promises_of(engine, villager.id)[:3]
        ],
        "groups": [
            {"id": g.id, "name": g.name, "member": villager.id in g.members}
            for g in engine.state.society.groups if g.active
        ][:5],
        "norms": [
            society.describe_norm(law.norm)
            for law in engine.state.politics.laws
            if law.active and law.norm is not None
        ][-4:],
        "board": society.board_lines(engine),
        "skills": {society.SKILL_NAMES[s]: level for s, level in villager.skills.items()},
        "refusing": [r.what for r in villager.refusals],
    }


def memory_query(engine: SimulationEngine, villager: Villager, nearby: list[str]) -> str:
    """La situación del momento, en texto, para buscar recuerdos que vengan al caso."""
    parts = [villager.last_heard_speech or "", *nearby]
    for plan in (villager.side_plan, villager.current_goal):
        step = planning.current_step(plan)
        if plan is not None and step is not None:
            parts += [plan.title, step.description]
            if step.resource is not None:
                parts.append(economy.RESOURCE_NAMES[step.resource])
    if villager.needs.hunger < 45:
        parts.append("hambre comida")
    parts += [r.text for r in society.open_requests_for(engine, villager.id)]
    return " ".join(p for p in parts if p)

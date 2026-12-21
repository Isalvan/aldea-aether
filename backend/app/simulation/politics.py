"""Elecciones, propuestas y efectos de las leyes."""

from __future__ import annotations

from typing import TYPE_CHECKING
from collections import Counter
import uuid

from app.schemas import (
    ActiveAction,
    BuildingType,
    ConstructionProject,
    Law,
    LawKind,
    Proposal,
    Villager,
    WorldEvent,
)
from app.simulation.world_map import find_buildable_plot
from app.simulation import construction
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine


def complete_political_action(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    tick = engine.state.clock.tick
    day = engine.state.clock.day
    if act.action == "run_for_mayor":
        pol = engine.state.politics
        if not pol.election_active and pol.regime == "democracy":
            pol.election_active = True
        if villager.id not in pol.candidates:
            pol.candidates.append(villager.id)
        engine._grant_trait(villager, "ambicioso")
        desc = f"{villager.name} presentó su candidatura a la alcaldía de Aldea Aether."
        villager.current_activity = "En campaña electoral"
        for v in engine.state.villagers:
            engine._add_memory(v.id, [v.id, villager.id], 6, desc)
        engine.save()
        return engine._record_event("world", villager.id, None, desc, speech=act.speech)

    if act.action == "vote":
        pol = engine.state.politics
        if pol.election_active and pol.candidates and act.target_id in pol.candidates:
            pol.votes[villager.id] = act.target_id
            cand = engine.get_villager(act.target_id)
            cand_name = cand.name if cand else act.target_id
            desc = f"{villager.name} votó por {cand_name} en las elecciones municipales."
            villager.current_activity = f"Votó por {cand_name}"
            engine._add_memory(villager.id, [villager.id, act.target_id], 6, desc)
            ev = engine._record_event("world", villager.id, act.target_id, desc)
            if len(pol.votes) >= 7:
                close_election(engine)
            engine.save()
            return ev

        prop = next(
            (p for p in pol.proposals if p.id == act.target_id and p.status == "open"),
            None,
        )
        if prop is not None:
            if villager.id not in prop.votes_for:
                prop.votes_for.append(villager.id)
            desc = f"{villager.name} apoyó en el tablón la propuesta «{prop.title}» ({len(prop.votes_for)}/5)."
            villager.current_activity = "Votó en el tablón"
            if len(prop.votes_for) >= 5:
                prop.status = "passed"
                law = Law(
                    id=f"law-{tick}-{uuid.uuid4().hex[:5]}",
                    title=prop.title,
                    description=prop.description,
                    kind=prop.kind,
                    enacted_day=day,
                    enacted_by=prop.author_id,
                )
                pol.laws.append(law)
                enact_law_effects(engine, law, villager)
                desc = f"¡Propuesta aprobada en el tablón! Se promulga la ley «{law.title}»."
            engine.save()
            return engine._record_event("world", villager.id, prop.id, desc)
        return None

    if act.action == "propose_law":
        pol = engine.state.politics
        title = act.law_title or "Propuesta vecinal"
        kind: LawKind = act.law_kind or "custom"
        prop = Proposal(
            id=f"prop-{tick}-{uuid.uuid4().hex[:5]}",
            title=title,
            description=act.speech or act.intention or title,
            kind=kind,
            author_id=villager.id,
            author_name=villager.name,
            created_day=day,
            votes_for=[villager.id],
        )
        pol.proposals.append(prop)
        pol.proposals = pol.proposals[-15:]
        desc = f"{villager.name} publicó en el tablón de la plaza la propuesta «{title}»."
        villager.current_activity = "Publicó una propuesta"
        for v in engine.state.villagers:
            engine._add_memory(v.id, [v.id, villager.id], 6, desc)
        engine.save()
        return engine._record_event("world", villager.id, prop.id, desc, speech=act.speech)

    if act.action == "decree":
        pol = engine.state.politics
        title = act.law_title or "Decreto municipal"
        kind = act.law_kind or "custom"
        law = Law(
            id=f"law-{tick}-{uuid.uuid4().hex[:5]}",
            title=title,
            description=act.speech or act.intention or title,
            kind=kind,
            enacted_day=day,
            enacted_by=villager.id,
        )
        pol.laws.append(law)
        pol.laws = pol.laws[-20:]
        effect_desc = enact_law_effects(engine, law, villager)
        desc = f"{villager.name} promulgó el decreto «{title}». {effect_desc}"
        villager.current_activity = f"Decretó: {title}"
        for v in engine.state.villagers:
            engine._add_memory(v.id, [v.id, villager.id], 8, desc)
        engine.save()
        return engine._record_event("world", villager.id, law.id, desc, speech=act.speech)


def advance_politics_for_new_day(engine: SimulationEngine) -> WorldEvent | None:
    pol = engine.state.politics
    day = engine.state.clock.day
    if pol.election_active:
        return close_election(engine)
    if (
        pol.regime == "democracy"
        and pol.next_election_day is not None
        and day >= pol.next_election_day
    ):
        return start_election(engine, forced=False)
    return None


def start_election(engine: SimulationEngine, forced: bool = False) -> WorldEvent:
    pol = engine.state.politics
    pol.election_active = True
    pol.candidates = []
    pol.votes = {}
    engine.state.environment.active_banner = "Elecciones a la alcaldía abiertas"
    engine._banner_expires_tick = engine.state.clock.tick + 120
    desc = (
        "Se han convocado elecciones extraordinarias a la alcaldía de Aldea Aether."
        if forced
        else f"Día {engine.state.clock.day}: se abren las elecciones periódicas a la alcaldía de Aldea Aether."
    )
    for v in engine.state.villagers:
        engine._add_memory(v.id, [v.id], 8, desc)
        v.next_decision_tick = min(v.next_decision_tick, engine.state.clock.tick + 1)
    return engine._record_event("system" if forced else "world", None, None, desc, metadata={"election_started": True})


def close_election(engine: SimulationEngine) -> WorldEvent:
    pol = engine.state.politics
    pol.election_active = False
    day = engine.state.clock.day
    if not pol.candidates or not pol.votes:
        pol.next_election_day = day + 14 if pol.regime == "democracy" else None
        desc = "Las elecciones se cerraron sin votos suficientes; la alcaldía queda vacante."
        return engine._record_event("world", None, None, desc)

    tally = Counter(pol.votes.values())
    winner_id, winner_votes = tally.most_common(1)[0]
    winner = engine.get_villager(winner_id)
    pol.mayor_id = winner_id
    pol.mayor_name = winner.name if winner else winner_id
    pol.regime = "democracy"
    pol.next_election_day = day + 14
    if winner is not None:
        engine._grant_trait(winner, "líder")
        winner.mood = round(_clamp(winner.mood + 20.0), 2)
    engine.state.environment.active_banner = f"{pol.mayor_name} es el nuevo alcalde"
    engine._banner_expires_tick = engine.state.clock.tick + 60
    desc = (
        f"¡Elecciones concluidas! {pol.mayor_name} ha sido elegido alcalde de "
        f"Aldea Aether con {winner_votes} votos (próximas elecciones: Día {pol.next_election_day})."
    )
    for v in engine.state.villagers:
        engine._add_memory(v.id, [v.id, winner_id], 9, desc)
    return engine._record_event("world", winner_id, None, desc, metadata={"votes": dict(tally)})


def enact_law_effects(engine: SimulationEngine, law: Law, actor: Villager) -> str:
    pol = engine.state.politics
    text = f"{law.title} {law.description}".lower()
    if (
        law.kind == "regime_change"
        or "dictadura" in text
        or "abolir" in text
        or "autocracia" in text
        or "democracia" in text
        or "restaurar" in text
        or "rebel" in text
    ):
        is_dictatorship = (
            "dictadura" in text or "abolir" in text or "autocracia" in text
        )
        if not is_dictatorship and (
            "democracia" in text or "restaurar" in text or "elecciones" in text or "rebel" in text
        ):
            pol.regime = "democracy"
            pol.next_election_day = engine.state.clock.day + 1
            pol.election_active = False
            engine.state.environment.active_banner = "Democracia restaurada en Aldea Aether"
            engine._banner_expires_tick = engine.state.clock.tick + 80
            for v in engine.state.villagers:
                v.mood = round(_clamp(v.mood + 12.0), 2)
            return "Se ha restaurado la democracia y se convocan nuevas elecciones."
        # Declaración de dictadura / abolición de elecciones
        pol.regime = "dictatorship"
        pol.mayor_id = actor.id
        pol.mayor_name = actor.name
        pol.next_election_day = None
        pol.election_active = False
        engine._grant_trait(actor, "autoritario")
        engine.state.environment.active_banner = f"Régimen autoritario bajo {actor.name}"
        engine._banner_expires_tick = engine.state.clock.tick + 100
        for v in engine.state.villagers:
            if v.id != actor.id:
                v.mood = round(_clamp(v.mood - 12.0), 2)
        return f"¡Se han abolido las elecciones! {actor.name} instaura una dictadura."

    if law.kind == "tax" or "impuesto" in text:
        pol.tax_rate = min(3, pol.tax_rate + 1)
        collected = 0
        for v in engine.state.villagers:
            if v.id != actor.id and v.coins >= pol.tax_rate:
                v.coins -= pol.tax_rate
                collected += pol.tax_rate
        actor.coins += collected
        return f"Impuesto municipal fijado en {pol.tax_rate} monedas (recaudadas {collected})."

    if law.kind == "rationing" or "racionamiento" in text:
        pol.rationing_active = True
        return "Entra en vigor el racionamiento de víveres."

    if law.kind == "construction" or "constru" in text:
        if pol.active_construction is None:
            btype: BuildingType = "town_hall"
            if "taberna" in text:
                btype = "tavern"
            elif "granero" in text:
                btype = "granary"
            elif "atalaya" in text or "torre" in text:
                btype = "watchtower"
            spec = construction.BUILDING_SPECS[btype]
            plot = find_buildable_plot(
                engine.state.world_map, width=spec["width"], height=spec["height"]
            )
            if plot is not None:
                bx, by = plot
                pol.active_construction = ConstructionProject(
                    id=f"proj-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
                    building_type=btype,
                    name=spec["name"],
                    x=bx,
                    y=by,
                    width=spec["width"],
                    height=spec["height"],
                    wood_needed=spec["wood"],
                    stone_needed=spec["stone"],
                    started_by=actor.id,
                )
                for ty in range(by, by + spec["height"]):
                    for tx in range(bx, bx + spec["width"]):
                        engine.state.world_map.tiles[ty][tx] = "construction"
                return f"Se aprueba la obra de {spec['name']}."
        return "Se impulsa la construcción comunal."

    if law.kind == "welfare":
        for v in engine.state.villagers:
            v.mood = round(_clamp(v.mood + 8.0), 2)
        return "El ánimo de la aldea mejora con la medida social."

    return "La norma entra en vigor de inmediato."

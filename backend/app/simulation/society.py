"""Normas creadas por los habitantes, grupos, peticiones y promesas."""

from __future__ import annotations

from typing import TYPE_CHECKING
import unicodedata
import uuid

from app.schemas import (
    Group,
    Incident,
    Law,
    NormRule,
    NormTrigger,
    Proposal,
    ResourceType,
    SocialPromise,
    SocialRequest,
    Villager,
    WorldEvent,
)
from app.simulation import economy, pressure, relationships
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine

SKILL_NAMES = {
    "gathering": "recolectar",
    "crafting": "hacer artesanía",
    "baking": "hornear",
    "healing": "preparar remedios",
    "smithing": "forjar",
}

GROUP_KIND_NAMES = {
    "guild": "gremio",
    "family": "familia",
    "faction": "facción",
    "business": "negocio",
}

TRIGGER_NAMES: dict[str, str] = {
    "steal": "robe",
    "break_promise": "rompa una promesa",
    "refuse_help": "niegue ayuda a quien se la pide",
    "refuse_work": "se niegue a trabajar",
    "carry_weapons": "lleve armas",
    "help": "ayude a un vecino",
    "assault": "pegue a un vecino",
    "vandalism": "derribe un edificio sin permiso",
}

MAX_GROUPS = 8
MAX_LAWS = 20


def coins_text(coins: int) -> str:
    return f"{coins} moneda" if coins == 1 else f"{coins} monedas"


def goods_text(resource: ResourceType | None, amount: int, coins: int = 0) -> str:
    parts = []
    if resource is not None and amount > 0:
        parts.append(f"{amount} de {economy.RESOURCE_NAMES[resource]}")
    if coins > 0:
        parts.append(coins_text(coins))
    return " y ".join(parts) or "un favor"


def describe_norm(norm: NormRule) -> str:
    effect = {
        "fine": f"pagará {coins_text(norm.amount)} al fondo común",
        "compensate": f"devolverá lo quitado y pagará {coins_text(norm.amount)} a la víctima",
        "shame": "será señalado ante sus vecinos",
        "expel": "será expulsado de sus grupos",
        "reward": f"recibirá {coins_text(norm.amount)} del fondo común",
    }[norm.effect]
    return f"Quien {TRIGGER_NAMES[norm.trigger]} {effect}."


# ----------------------------------------------------------------------
# Grupos
# ----------------------------------------------------------------------


def get_group(engine: SimulationEngine, group_id: str | None) -> Group | None:
    return next(
        (g for g in engine.state.society.groups if g.id == group_id and g.active), None
    )


def find_group(engine: SimulationEngine, reference: str | None) -> Group | None:
    """Busca un grupo activo por ID o por nombre."""
    wanted = (reference or "").strip().lower()
    return next(
        (
            g
            for g in engine.state.society.groups
            if g.active and wanted and wanted in (g.id.lower(), g.name.lower())
        ),
        None,
    )


def groups_of(engine: SimulationEngine, villager_id: str) -> list[Group]:
    return [
        g for g in engine.state.society.groups if g.active and villager_id in g.members
    ]


def leave_group(engine: SimulationEngine, group: Group, villager: Villager) -> None:
    """Saca a alguien del grupo. El último en irse se lleva la caja: nada se pierde."""
    group.members = [m for m in group.members if m != villager.id]
    if not group.members:
        villager.coins += group.treasury
        group.treasury = 0
        group.active = False
        for law in engine.state.politics.laws:
            if law.norm is not None and law.norm.scope_group_id == group.id:
                law.active = False
    elif group.founder_id == villager.id:
        group.founder_id = group.members[0]


# ----------------------------------------------------------------------
# Normas
# ----------------------------------------------------------------------


def norm_voters(engine: SimulationEngine, norm: NormRule | None) -> list[str]:
    group = get_group(engine, norm.scope_group_id) if norm is not None else None
    if group is not None:
        return list(group.members)
    return [v.id for v in engine.state.villagers]


def votes_needed(engine: SimulationEngine, norm: NormRule | None) -> int:
    """Cinco apoyos en la aldea; mayoría de miembros dentro de un grupo."""
    if norm is None or norm.scope_group_id is None:
        return 5
    return len(norm_voters(engine, norm)) // 2 + 1


def enact_norm(engine: SimulationEngine, law: Law) -> str:
    """Una norma nueva sobre lo mismo sustituye a la anterior."""
    assert law.norm is not None
    for other in engine.state.politics.laws:
        if (
            other.id != law.id
            and other.active
            and other.norm is not None
            and other.norm.trigger == law.norm.trigger
            and other.norm.scope_group_id == law.norm.scope_group_id
        ):
            other.active = False
    return describe_norm(law.norm)


# ----------------------------------------------------------------------
# El tablón
# ----------------------------------------------------------------------

# Días que deben pasar para repetir algo propio que se rechazó
REPEAT_AFTER_DAYS = 3


def _plain_title(title: str) -> str:
    text = unicodedata.normalize("NFD", title.lower())
    return " ".join("".join(c if c.isalnum() else " " for c in text if unicodedata.category(c) != "Mn").split())


def _same_matter(title: str, norm: NormRule | None, other_title: str, other: NormRule | None) -> bool:
    """Con regla, misma causa y ámbito. Sin regla, mismo título."""
    if norm is None:
        return _plain_title(title) == _plain_title(other_title)
    return other is not None and (other.trigger, other.scope_group_id) == (norm.trigger, norm.scope_group_id)


def law_on(engine: SimulationEngine, norm: NormRule) -> Law | None:
    """La ley vigente sobre la misma causa y ámbito, si la hay."""
    return next(
        (law for law in reversed(engine.state.politics.laws)
         if law.active and _same_matter("", norm, "", law.norm)),
        None,
    )


def proposal_problem(
    engine: SimulationEngine, author_id: str, title: str, norm: NormRule | None
) -> tuple[str | None, Proposal | None]:
    """Único filtro del tablón: por qué no se puede publicar y, si la hay, la que ya espera votos."""
    pol = engine.state.politics
    for proposal in pol.proposals:
        if proposal.status == "open" and _same_matter(title, norm, proposal.title, proposal.norm):
            return f"Ya hay una propuesta sobre eso en el tablón: «{proposal.title}».", proposal
    for law in pol.laws:
        if not law.active:
            continue
        # Otro castigo para la misma causa sí se admite: es una reforma
        if (
            _same_matter(title, norm, law.title, law.norm) and describe_norm(law.norm) == describe_norm(norm)
            if norm is not None
            else _plain_title(title) == _plain_title(law.title)
        ):
            return f"Eso ya es ley: «{law.title}».", None
    day = engine.state.clock.day
    for proposal in pol.proposals:
        if (
            proposal.status == "rejected" and proposal.author_id == author_id
            and day - (proposal.closed_day or proposal.created_day) < REPEAT_AFTER_DAYS
            and _same_matter(title, norm, proposal.title, proposal.norm)
        ):
            return f"Me rechazaron «{proposal.title}» hace nada; es pronto para insistir.", None
    return None, None


def board_lines(engine: SimulationEngine) -> list[str]:
    """Lo que cualquiera puede leer en la plaza antes de proponer algo."""
    pol = engine.state.politics
    day = engine.state.clock.day

    def text(item: Proposal | Law) -> str:
        return f"«{item.title}»: {describe_norm(item.norm) if item.norm else item.description[:100]}"

    opened = [
        f"{text(p)} ({len(p.votes_for)} a favor, {len(p.votes_against)} en contra)"
        for p in pol.proposals if p.status == "open"
    ][-5:]
    laws = [text(law) for law in pol.laws if law.active][-7:]
    rejected = [
        text(p) for p in pol.proposals
        if p.status == "rejected" and day - (p.closed_day or p.created_day) < REPEAT_AFTER_DAYS
    ][-3:]
    return [
        f"Propuestas abiertas en el tablón: {' | '.join(opened) or 'ninguna'}.",
        f"Leyes vigentes: {' | '.join(laws) or 'ninguna'}.",
        f"Rechazadas hace poco: {' | '.join(rejected) or 'ninguna'}.",
    ]


def _pay(payer: Villager, coins: int) -> int:
    paid = min(payer.coins, coins)
    payer.coins -= paid
    return paid


def _apply_norm(
    engine: SimulationEngine,
    law: Law,
    actor: Villager,
    victim: Villager | None,
    witnesses: list[Villager],
    resource: ResourceType | None,
    amount: int,
) -> str:
    norm = law.norm
    assert norm is not None
    fund = get_group(engine, norm.scope_group_id) or engine.state.society

    if norm.effect == "reward":
        key = f"{law.id}:{actor.id}"
        if key in engine.state.society.rewarded_today:
            return ""
        paid = min(fund.treasury, norm.amount)
        if paid <= 0:
            return f"«{law.title}» le premiaría, pero el fondo está vacío"
        engine.state.society.rewarded_today.append(key)
        fund.treasury -= paid
        actor.coins += paid
        return f"recibió {coins_text(paid)} por «{law.title}»"

    if norm.effect == "compensate" and victim is not None:
        returned = 0
        if resource is not None and norm.trigger == "steal":
            returned = min(amount, actor.inventory.get(resource, 0))
            actor.inventory[resource] = actor.inventory.get(resource, 0) - returned
            victim.inventory[resource] = victim.inventory.get(resource, 0) + returned
        paid = _pay(actor, norm.amount)
        victim.coins += paid
        return (
            f"tuvo que entregar {goods_text(resource, returned, paid)} "
            f"a {victim.name} por «{law.title}»"
        )

    if norm.effect == "expel":
        for group in groups_of(engine, actor.id):
            if norm.scope_group_id in (None, group.id):
                leave_group(engine, group, actor)
        actor.mood = round(_clamp(actor.mood - 12.0), 2)
        return f"quedó fuera de sus grupos por «{law.title}»"

    if norm.effect in ("fine", "compensate"):
        paid = _pay(actor, norm.amount)
        fund.treasury += paid
        pressure.add(engine, actor, 6, f"te multaron por «{law.title}»")
        if paid >= norm.amount:
            return f"pagó {coins_text(paid)} de multa por «{law.title}»"

    # Señalamiento, y también lo que le espera a quien no puede pagar
    pressure.add(engine, actor, 10, f"te señalaron ante todos por «{law.title}»")
    actor.mood = round(_clamp(actor.mood - 10.0), 2)
    for witness in witnesses:
        relationships.adjust(engine, witness.id, actor.id, -6.0, -6.0)
    return f"fue señalado ante sus vecinos por «{law.title}»"


def judge(
    engine: SimulationEngine,
    trigger: NormTrigger,
    actor: Villager,
    victim: Villager | None = None,
    witnesses: list[Villager] | None = None,
    resource: ResourceType | None = None,
    amount: int = 0,
) -> Incident:
    """Aplica las normas vigentes a un hecho. Sin testigos no hay consecuencia."""
    witnesses = witnesses or []
    outcomes: list[str] = []
    norm_id: str | None = None
    if not witnesses:
        outcomes.append("nadie lo vio")
    else:
        for law in engine.state.politics.laws:
            norm = law.norm
            if not law.active or norm is None or norm.trigger != trigger:
                continue
            if norm.scope_group_id is not None:
                group = get_group(engine, norm.scope_group_id)
                if group is None or actor.id not in group.members:
                    continue
            text = _apply_norm(engine, law, actor, victim, witnesses, resource, amount)
            if text:
                outcomes.append(text)
                norm_id = law.id
        if not outcomes:
            outcomes.append("ninguna norma lo contemplaba")

    clock = engine.state.clock
    incident = Incident(
        id=f"inc-{clock.tick}-{uuid.uuid4().hex[:5]}",
        day=clock.day,
        time_str=clock.time_str,
        trigger=trigger,
        actor_id=actor.id,
        victim_id=victim.id if victim else None,
        witnesses=[w.id for w in witnesses],
        norm_id=norm_id,
        outcome="; ".join(outcomes),
    )
    # Ayudar sin norma que lo premie es la vida normal, no un suceso que juzgar
    if trigger != "help" or norm_id is not None:
        engine.state.society.incidents = [*engine.state.society.incidents, incident][-30:]
    return incident


# ----------------------------------------------------------------------
# Peticiones y promesas
# ----------------------------------------------------------------------


def open_requests_for(engine: SimulationEngine, villager_id: str) -> list[SocialRequest]:
    return [
        r
        for r in engine.state.society.requests
        if r.to_id == villager_id and r.status == "open"
    ]


def open_promises_of(engine: SimulationEngine, villager_id: str) -> list[SocialPromise]:
    return [
        p
        for p in engine.state.society.promises
        if p.from_id == villager_id and p.status == "open"
    ]


def add_promise(
    engine: SimulationEngine,
    debtor: Villager,
    creditor: Villager,
    resource: ResourceType | None,
    amount: int,
    coins: int,
    days: int,
    text: str = "",
) -> SocialPromise:
    promise = SocialPromise(
        id=f"prom-{engine.state.clock.tick}-{uuid.uuid4().hex[:5]}",
        from_id=debtor.id,
        to_id=creditor.id,
        resource=resource if amount > 0 else None,
        amount=amount if resource else 0,
        coins=coins,
        due_day=engine.state.clock.day + max(1, days),
        text=text,
    )
    engine.state.society.promises.append(promise)
    return promise


def settle_promises(
    engine: SimulationEngine,
    debtor: Villager,
    creditor: Villager,
    resource: ResourceType | None,
    amount: int,
    coins: int,
) -> list[SocialPromise]:
    """Descuenta una entrega de lo prometido y devuelve las promesas saldadas."""
    kept: list[SocialPromise] = []
    for promise in open_promises_of(engine, debtor.id):
        if promise.to_id != creditor.id:
            continue
        if resource is not None and promise.resource == resource:
            used = min(promise.amount, amount)
            promise.amount -= used
            amount -= used
        used_coins = min(promise.coins, coins)
        promise.coins -= used_coins
        coins -= used_coins
        if promise.amount == 0 and promise.coins == 0:
            promise.status = "kept"
            kept.append(promise)
    return kept


def advance_society_for_new_day(engine: SimulationEngine) -> list[WorldEvent]:
    """Vence promesas y peticiones, y aplica las normas que se miran a diario."""
    society = engine.state.society
    day = engine.state.clock.day
    events: list[WorldEvent] = []
    society.rewarded_today = []

    for promise in society.promises:
        if promise.status != "open" or day <= promise.due_day:
            continue
        debtor = engine.get_villager(promise.from_id)
        if debtor is not None and debtor.recovering_until_tick is not None:
            promise.due_day = day  # Desde la cama no se puede cumplir
            continue
        promise.status = "broken"
        creditor = engine.get_villager(promise.to_id)
        if debtor is None or creditor is None:
            continue
        what = promise.text or f"entregar {goods_text(promise.resource, promise.amount, promise.coins)}"
        desc = f"{debtor.name} no cumplió su promesa a {creditor.name}: {what}."
        relationships.adjust(engine, creditor.id, debtor.id, -12.0, -22.0, "Le falló una promesa.")
        ev = engine._record_event("social", debtor.id, creditor.id, desc)
        engine._add_memory(
            creditor.id, [creditor.id, debtor.id], 8, desc,
            about_id=debtor.id, valence=-2, origin_id=ev.id,
        )
        engine._add_memory(debtor.id, [creditor.id, debtor.id], 7, desc, is_private=True)
        incident = judge(
            engine, "break_promise", debtor, creditor, [creditor],
            promise.resource, promise.amount,
        )
        ev.metadata = {"primitive": "break_promise", "outcome": incident.outcome}
        creditor.needs_reflection = True
        pressure.add(engine, creditor, 20, f"{debtor.name} te falló una promesa")
        pressure.add(engine, debtor, 10, f"no cumpliste tu palabra con {creditor.name}")
        events.append(ev)

    for request in society.requests:
        if request.status == "open" and day > request.created_day + 1:
            request.status = "expired"

    for villager in engine.state.villagers:
        villager.refusals = [r for r in villager.refusals if r.until_day >= day]
        if villager.inventory.get("weapons", 0) > 0 and any(
            law.active and law.norm is not None and law.norm.trigger == "carry_weapons"
            for law in engine.state.politics.laws
        ):
            witnesses = [v for v in engine.state.villagers if v.id != villager.id]
            incident = judge(engine, "carry_weapons", villager, None, witnesses)
            if incident.norm_id is not None:
                events.append(
                    engine._record_event(
                        "social", villager.id, None,
                        f"{villager.name} llevaba armas: {incident.outcome}.",
                    )
                )

    # Las propuestas de norma no se quedan abiertas para siempre
    for proposal in engine.state.politics.proposals:
        if (
            proposal.norm is not None
            and proposal.status == "open"
            and day > proposal.created_day + 3
        ):
            proposal.status, proposal.closed_day = "rejected", day
            author = engine.get_villager(proposal.author_id)
            if author is not None:
                pressure.add(engine, author, 8, f"nadie quiso tu propuesta «{proposal.title}»")

    # Conservar lo vivo y solo un historial corto de lo cerrado
    society.promises = [p for p in society.promises if p.status == "open"] + [
        p for p in society.promises if p.status != "open"
    ][-20:]
    society.requests = [r for r in society.requests if r.status == "open"] + [
        r for r in society.requests if r.status != "open"
    ][-15:]
    society.groups = [g for g in society.groups if g.active] + [
        g for g in society.groups if not g.active
    ][-5:]
    return events


def is_refusing(villager: Villager, what: str, target_id: str | None = None) -> bool:
    return any(
        r.what == what and (r.target_id is None or r.target_id == target_id)
        for r in villager.refusals
    )

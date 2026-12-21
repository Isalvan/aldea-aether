"""Intercambios, monedas y precios de mercado."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.schemas import ActiveAction, Villager, WorldEvent
from app.simulation import relationships
from app.simulation.limits import _clamp

if TYPE_CHECKING:
    from app.simulation.engine import SimulationEngine


RESOURCE_NAMES = {
    "food": "comida", "wood": "madera", "stone": "piedra", "herbs": "hierbas",
    "craft": "artesanía", "bread": "pan", "remedy": "remedio",
    "tools": "herramientas", "weapons": "armas",
}


def harvest_size(villager: Villager, resource: str) -> int:
    """Unidades por viaje. La comida cunde más: cada vecino gasta unas cinco al día."""
    size = 4 if resource == "food" else 2
    if resource == "food" and villager.role == "Agricultora":
        size += 1
    return size + (1 if villager.inventory.get("tools", 0) >= 1 else 0)


def complete_trade(
    engine: SimulationEngine, villager: Villager, act: ActiveAction
) -> WorldEvent | None:
    day = engine.state.clock.day
    target = engine.get_villager(act.target_id) if act.target_id else None
    give_res = act.trade_give_resource
    give_amt = act.trade_give_amount
    recv_res = act.trade_receive_resource
    recv_amt = act.trade_receive_amount
    coins_amt = act.trade_coins
    is_coin_trade = (
        target is not None
        and coins_amt > 0
        and recv_res is not None
        and recv_amt > 0
        and villager.position.distance_to(target.position) <= 4
        and villager.coins >= coins_amt
        and target.inventory.get(recv_res, 0) >= recv_amt
    )
    is_barter_trade = (
        target is not None
        and give_res is not None
        and recv_res is not None
        and give_amt > 0
        and recv_amt > 0
        and villager.position.distance_to(target.position) <= 4
        and villager.inventory.get(give_res, 0) >= give_amt
        and target.inventory.get(recv_res, 0) >= recv_amt
    )
    if not (is_coin_trade or is_barter_trade):
        villager.current_activity = "El intercambio no se concretó"
        return engine._record_event(
            "trade",
            villager.id,
            act.target_id,
            f"El intercambio de {villager.name} no pudo completarse por falta de cercanía o recursos.",
        )

    assert target is not None and recv_res is not None
    if is_coin_trade:
        villager.coins -= coins_amt
        target.coins += coins_amt
        target.inventory[recv_res] -= recv_amt
        villager.inventory[recv_res] = (
            villager.inventory.get(recv_res, 0) + recv_amt
        )
        desc = (
            f"{villager.name} compró {recv_amt} de {RESOURCE_NAMES[recv_res]} a {target.name} "
            f"por {coins_amt} monedas."
        )
    else:
        assert give_res is not None
        villager.inventory[give_res] -= give_amt
        target.inventory[give_res] = target.inventory.get(give_res, 0) + give_amt
        target.inventory[recv_res] -= recv_amt
        villager.inventory[recv_res] = (
            villager.inventory.get(recv_res, 0) + recv_amt
        )
        desc = (
            f"{villager.name} intercambió {give_amt} de {RESOURCE_NAMES[give_res]} por "
            f"{recv_amt} de {RESOURCE_NAMES[recv_res]} con {target.name}."
        )

    villager.needs.social = round(_clamp(villager.needs.social + 10.0), 2)
    target.needs.social = round(_clamp(target.needs.social + 10.0), 2)
    villager.current_activity = f"Intercambió con {target.name}"

    rel_ab, rel_ba = relationships.update_pair(
        engine,
        villager,
        target,
        affinity_delta=6.0,
        trust_delta=7.0,
        summary=f"Comerciaron el día {day}.",
    )
    mem_a = engine._add_memory(villager.id, [villager.id, target.id], 7, desc)
    mem_b = engine._add_memory(target.id, [villager.id, target.id], 7, desc)
    ev = engine._record_event(
        "trade",
        villager.id,
        target.id,
        desc,
        speech=act.speech,
        metadata={
            "give_resource": give_res,
            "give_amount": give_amt,
            "receive_resource": recv_res,
            "receive_amount": recv_amt,
            "trade_coins": coins_amt,
        },
    )
    if engine.repository is not None:
        engine.repository.record_trade_transaction(
            villager_a=villager,
            villager_b=target,
            rel_ab=rel_ab,
            rel_ba=rel_ba,
            mem_a=mem_a,
            mem_b=mem_b,
            event=ev,
        )
    return ev


def update_market_prices(engine: SimulationEngine) -> None:
    scarcity_mult = {"normal": 1.0, "low": 1.35, "scarce": 1.8}[
        engine.state.environment.scarcity_level
    ]
    g = engine.state.global_resources
    engine.state.market_prices = {
        "food": max(2, int(round(3 * scarcity_mult))),
        "wood": 3 if g.get("wood", 0) < 10 else 2,
        "stone": 4 if g.get("stone", 0) < 10 else 3,
        "herbs": max(2, int(round(3 * scarcity_mult))),
        "craft": 6 if g.get("craft", 0) < 5 else 5,
        "bread": max(4, int(round(5 * scarcity_mult))),
        "remedy": max(5, int(round(6 * scarcity_mult))),
        "tools": 9 if g.get("tools", 0) < 3 else 7,
        "weapons": 12 if engine.state.politics.regime != "democracy" else 10,
    }

"""Se duerme hasta descansar y la cola cuenta las consultas simultáneas."""

from app.config import Settings
from app.inference.service import InferenceService
from app.schemas import LLMDecision
from app.simulation.engine import ACTION_DURATIONS, SLEEP_UNTIL_ENERGY, SimulationEngine


def _sleeper(tmp_path, energy: float, hunger: float):
    engine = SimulationEngine(Settings(database_path=str(tmp_path / "w.db"), inference_mode="demo"))
    villager = engine.state.villagers[0]
    villager.position = engine._resolve_home_tile(villager)
    villager.needs.energy, villager.needs.hunger = energy, hunger
    engine.apply_decision(
        villager.id,
        LLMDecision(action="sleep", intention="Dormir"),
        source="ollama",
        requested_tick=engine.state.clock.tick,
    )
    for _ in range(ACTION_DURATIONS["sleep"]):
        engine.step(auto_decide_with_rules=False)
    return engine, villager


def test_sleeps_until_rested(tmp_path):
    engine, villager = _sleeper(tmp_path, energy=10, hunger=100)
    assert villager.current_action.action == "sleep"
    for _ in range(40):
        engine.step(auto_decide_with_rules=False)
    assert villager.current_action is None
    assert villager.needs.energy >= SLEEP_UNTIL_ENERGY


def test_hunger_gets_you_out_of_bed(tmp_path):
    _, villager = _sleeper(tmp_path, energy=10, hunger=15)
    assert villager.current_action is None


def test_parallel_slots_make_room_in_the_queue():
    class Busy:
        def done(self):
            return False

    def has_room(slots: int) -> bool:
        service = InferenceService(Settings(ollama_max_concurrent=slots))
        service._tasks = {str(i): Busy() for i in range(3)}
        service._decision_seconds = 2.0
        return service.has_room(0.5)

    assert not has_room(1)
    assert has_room(3)

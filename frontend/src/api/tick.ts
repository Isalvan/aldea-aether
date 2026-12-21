import type { TickUpdatePayload, Villager, WorldEvent, WorldState } from '../types/world';

export function mergeEvents(existing: WorldEvent[], incoming: WorldEvent[]): WorldEvent[] {
  if (incoming.length === 0) return existing;
  const map = new Map<string, WorldEvent>();
  for (const ev of existing) map.set(ev.id, ev);
  for (const ev of incoming) map.set(ev.id, ev);
  return Array.from(map.values())
    .sort((a, b) => b.tick - a.tick)
    .slice(0, 120);
}

/** Aplica un delta sin mutar: lo que no cambia conserva su referencia. */
export function applyTickUpdate(prev: WorldState, update: TickUpdatePayload): WorldState {
  const {
    villagers: incoming,
    villagers_full: full,
    resource_nodes: nodes,
    world_map: map,
    new_events: events,
    ...changed
  } = update;

  let villagers = prev.villagers;
  if (incoming && full) {
    villagers = incoming as Villager[];
  } else if (incoming) {
    const patches = new Map(incoming.map((patch) => [patch.id, patch]));
    villagers = prev.villagers.map((v) => {
      const patch = patches.get(v.id);
      return patch ? { ...v, ...patch } : v;
    });
  }

  let worldMap = map ?? prev.world_map;
  if (nodes) worldMap = { ...worldMap, resource_nodes: nodes };

  return {
    ...prev,
    ...changed,
    villagers,
    world_map: worldMap,
    recent_events: mergeEvents(prev.recent_events, events),
  };
}

import { useMemo, useState } from 'react';
import { Search, X } from 'lucide-react';
import {
  EVENT_TYPE_LABELS,
  type EventType,
  type Villager,
  type WorldEvent,
} from '../types/world';

interface TimelinePanelProps {
  events: WorldEvent[];
  villagers: Villager[];
  onSelectVillager: (villagerId: string) => void;
}

type FilterKey = 'all' | 'conversation' | 'decision' | 'trade' | 'action';

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: 'all', label: 'Todos' },
  { key: 'conversation', label: 'Conversaciones' },
  { key: 'decision', label: 'Decisiones' },
  { key: 'trade', label: 'Intercambios' },
  { key: 'action', label: 'Acciones' },
];

function eventStyleClass(type: EventType): string {
  switch (type) {
    case 'conversation':
    case 'social':
      return 'event-item type-talk';
    case 'decision':
      return 'event-item type-decision';
    case 'trade':
      return 'event-item type-trade';
    default:
      return 'event-item type-system';
  }
}

export function TimelinePanel({
  events,
  villagers,
  onSelectVillager,
}: TimelinePanelProps) {
  const [filter, setFilter] = useState<FilterKey>('all');
  const [query, setQuery] = useState('');
  const [villagerFilter, setVillagerFilter] = useState<string>('all');

  const villagerNames = useMemo(
    () => new Map(villagers.map((v) => [v.id, v.name])),
    [villagers]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const ordered = [...events].sort((a, b) => b.tick - a.tick);
    return ordered
      .filter((e) => {
        if (filter === 'conversation') {
          if (e.event_type !== 'conversation' && e.event_type !== 'social') return false;
        } else if (filter !== 'all' && e.event_type !== filter) {
          return false;
        }

        if (villagerFilter !== 'all') {
          if (e.actor_id !== villagerFilter && e.target_id !== villagerFilter) return false;
        }

        if (q) {
          const actorName = e.actor_id ? villagerNames.get(e.actor_id) ?? '' : '';
          const targetName = e.target_id ? villagerNames.get(e.target_id) ?? '' : '';
          const haystack = `${e.description} ${e.speech ?? ''} ${actorName} ${targetName}`.toLowerCase();
          if (!haystack.includes(q)) return false;
        }
        return true;
      })
      .slice(0, 80);
  }, [events, filter, query, villagerFilter, villagerNames]);

  return (
    <>
      <div className="search-controls">
        <div className="search-input-wrap">
          <Search size={13} color="var(--text-muted)" />
          <input
            type="text"
            className="search-input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar suceso, diálogo o palabra..."
            aria-label="Buscar en cronología"
          />
          {query && (
            <button
              type="button"
              className="search-clear"
              onClick={() => setQuery('')}
              aria-label="Limpiar búsqueda"
            >
              <X size={12} />
            </button>
          )}
        </div>

        <select
          className="select-input"
          value={villagerFilter}
          onChange={(e) => setVillagerFilter(e.target.value)}
          aria-label="Filtrar por habitante"
        >
          <option value="all">Todos los habitantes</option>
          {villagers.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </select>
      </div>

      <div className="filter-row" role="tablist" aria-label="Filtrar cronología">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            className={`filter-chip ${filter === f.key ? 'active' : ''}`}
            onClick={() => setFilter(f.key)}
          >
            {f.label}
          </button>
        ))}
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state">
          {query || villagerFilter !== 'all'
            ? 'No hay sucesos que coincidan con el filtro actual.'
            : 'Aún no hay sucesos en esta categoría. La aldea está comenzando su día.'}
        </div>
      ) : (
        <div className="timeline-list">
          {filtered.map((ev) => {
            const actorName = ev.actor_id ? villagerNames.get(ev.actor_id) : null;
            return (
              <article key={ev.id} className={eventStyleClass(ev.event_type)}>
                <div className="event-header">
                  <span className="event-badge">
                    {EVENT_TYPE_LABELS[ev.event_type] ?? ev.event_type}
                  </span>
                  <span style={{ fontFamily: 'var(--font-mono)' }}>
                    Día {ev.day} · {ev.time_str}
                  </span>
                </div>
                <div className="event-desc">{ev.description}</div>
                {ev.speech && (
                  <div
                    style={{
                      fontSize: '12px',
                      color: '#b9dcfa',
                      fontStyle: 'italic',
                    }}
                  >
                    “{ev.speech}”
                  </div>
                )}
                {ev.actor_id && actorName && (
                  <div>
                    <button
                      type="button"
                      onClick={() => onSelectVillager(ev.actor_id!)}
                      style={{
                        background: 'none',
                        border: 'none',
                        padding: 0,
                        color: 'var(--accent-amber)',
                        fontSize: '11px',
                      }}
                    >
                      Ver a {actorName} →
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

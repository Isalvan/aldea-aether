import { Eye, UsersRound } from 'lucide-react';
import {
  GROUP_KIND_LABELS,
  TRIGGER_LABELS,
  type SocietyState,
  type Villager,
} from '../types/world';

interface SocietyCardsProps {
  society?: SocietyState;
  villagers: Villager[];
  onSelectVillager: (villagerId: string) => void;
}

export function SocietyCards({ society, villagers, onSelectVillager }: SocietyCardsProps) {
  if (!society) return null;
  const nameOf = (id: string) => villagers.find((v) => v.id === id)?.name ?? id;
  const groups = society.groups.filter((g) => g.active);
  const incidents = [...society.incidents].reverse().slice(0, 8);

  return (
    <>
      <div className="card">
        <div className="card-title">
          <span className="card-title-label"><UsersRound size={13} />Grupos ({groups.length})</span>
          <span>Fondo común: {society.treasury}</span>
        </div>
        {groups.length === 0 ? (
          <div className="card-empty">Nadie ha fundado todavía un grupo.</div>
        ) : (
          <div className="memory-list">
            {groups.map((g) => (
              <div key={g.id} className="memory-item">
                <div className="memory-meta">
                  <strong>{g.name}</strong>
                  <span>{GROUP_KIND_LABELS[g.kind]} · caja {g.treasury}</span>
                </div>
                <div className="tag-list">
                  {g.members.map((id) => (
                    <button key={id} type="button" className="tag" onClick={() => onSelectVillager(id)}>
                      {nameOf(id)}{id === g.founder_id && ' (al frente)'}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-title">
          <span className="card-title-label"><Eye size={13} />Lo que ha pasado</span>
        </div>
        {incidents.length === 0 ? (
          <div className="card-empty">Sin robos, plantones ni promesas rotas por ahora.</div>
        ) : (
          <div className="memory-list">
            {incidents.map((i) => (
              <div key={i.id} className="memory-item">
                <div className="memory-meta">
                  <strong>
                    {nameOf(i.actor_id)} {TRIGGER_LABELS[i.trigger]}
                    {i.victim_id && ` (${nameOf(i.victim_id)})`}
                  </strong>
                  <span>Día {i.day}</span>
                </div>
                <div className="opinion-text">
                  {i.outcome.charAt(0).toUpperCase() + i.outcome.slice(1)}.
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

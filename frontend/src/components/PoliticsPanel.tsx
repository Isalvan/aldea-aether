import {
  Coins,
  Crown,
  Hammer,
  Landmark,
  Scale,
  ScrollText,
  Vote,
} from 'lucide-react';
import {
  BUILDING_LABELS,
  REGIME_LABELS,
  RESOURCE_LABELS,
  type PoliticsState,
  type RegimeType,
  type ResourceType,
  type SocietyState,
  type Villager,
} from '../types/world';
import { ResourceIcon } from './ResourceIcon';
import { SocietyCards } from './SocietyCards';

interface PoliticsPanelProps {
  politics: PoliticsState | undefined;
  society: SocietyState | undefined;
  marketPrices: Record<string, number> | undefined;
  villagers: Villager[];
  currentDay: number;
  onSelectVillager: (villagerId: string) => void;
}

function regimeBadgeClass(regime: RegimeType): string {
  switch (regime) {
    case 'democracy':
      return 'tag regime-democracy';
    case 'dictatorship':
      return 'tag regime-dictatorship';
    case 'oligarchy':
      return 'tag regime-oligarchy';
    case 'anarchy':
      return 'tag regime-anarchy';
  }
}

export function PoliticsPanel({
  politics,
  society,
  marketPrices,
  villagers,
  currentDay,
  onSelectVillager,
}: PoliticsPanelProps) {
  const villagerById = new Map(villagers.map((v) => [v.id, v]));

  if (!politics) {
    return (
      <div className="empty-state">
        Cargando estado político y económico de la aldea...
      </div>
    );
  }

  // Tally votes per candidate
  const voteCounts = new Map<string, number>();
  for (const cid of politics.candidates) voteCounts.set(cid, 0);
  for (const votedFor of Object.values(politics.votes)) {
    voteCounts.set(votedFor, (voteCounts.get(votedFor) ?? 0) + 1);
  }
  const sortedCandidates = [...politics.candidates].sort(
    (a, b) => (voteCounts.get(b) ?? 0) - (voteCounts.get(a) ?? 0)
  );

  const daysUntilElection =
    politics.next_election_day !== null
      ? Math.max(0, politics.next_election_day - currentDay)
      : null;

  const activeLaws = politics.laws.filter((l) => l.active);
  const project = politics.active_construction && !politics.active_construction.completed
    ? politics.active_construction
    : null;

  const priceEntries = Object.entries(marketPrices ?? {}) as [ResourceType, number][];

  return (
    <>
      {/* Gobierno y régimen */}
      <div className="card">
        <div className="card-title">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <Landmark size={13} />
            Gobierno de la aldea
          </span>
          <span className={regimeBadgeClass(politics.regime)}>
            {REGIME_LABELS[politics.regime]}
          </span>
        </div>

        <div className="politics-row">
          <span className="politics-label">
            <Crown size={14} color="#ffca62" />
            Alcalde actual
          </span>
          {politics.mayor_id ? (
            <button
              type="button"
              className="link-btn"
              onClick={() => onSelectVillager(politics.mayor_id!)}
            >
              {politics.mayor_name ?? villagerById.get(politics.mayor_id)?.name ?? politics.mayor_id} →
            </button>
          ) : (
            <span style={{ color: 'var(--text-muted)' }}>Sin alcalde electo</span>
          )}
        </div>

        <div className="politics-row">
          <span className="politics-label">
            <Vote size={14} color="#5aa9e6" />
            Elecciones
          </span>
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12px' }}>
            {politics.election_active
              ? 'En curso ahora'
              : politics.next_election_day === null
              ? 'Elecciones abolidas'
              : `Día ${politics.next_election_day} (${daysUntilElection === 0 ? 'hoy' : `en ${daysUntilElection}d`})`}
          </span>
        </div>

        {(politics.tax_rate > 0 || politics.rationing_active) && (
          <div className="tag-list">
            {politics.tax_rate > 0 && (
              <span className="tag accent">
                Impuesto: {politics.tax_rate} moneda(s)
              </span>
            )}
            {politics.rationing_active && (
              <span className="tag regime-dictatorship">Racionamiento activo</span>
            )}
          </div>
        )}
      </div>

      {/* Elecciones en curso */}
      {politics.election_active && (
        <div className="card election-card">
          <div className="card-title">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, color: 'var(--accent-amber)' }}>
              <Vote size={13} />
              Votación a la alcaldía
            </span>
            <span>{Object.keys(politics.votes).length} votos</span>
          </div>

          {sortedCandidates.length === 0 ? (
            <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
              Aún no se ha presentado ningún candidato.
            </div>
          ) : (
            <div className="rel-list">
              {sortedCandidates.map((cid) => {
                const candidate = villagerById.get(cid);
                const votes = voteCounts.get(cid) ?? 0;
                return (
                  <div key={cid} className="rel-row">
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => onSelectVillager(cid)}
                    >
                      {candidate?.name ?? cid}
                    </button>
                    <span className="rel-score pos">
                      {votes} {votes === 1 ? 'voto' : 'votos'}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Proyecto de construcción activo */}
      {project && (
        <div className="card">
          <div className="card-title">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
              <Hammer size={13} />
              Obra en construcción
            </span>
            <span className="tag accent">
              {BUILDING_LABELS[project.building_type] ?? project.building_type}
            </span>
          </div>

          <div style={{ fontWeight: 600, fontSize: '13px' }}>{project.name}</div>

          <div className="needs-list">
            <div className="need-row">
              <div className="need-label-row">
                <span>
                  <ResourceIcon type="wood" /> Madera
                </span>
                <span style={{ fontFamily: 'var(--font-mono)' }}>
                  {project.wood_have} / {project.wood_needed}
                </span>
              </div>
              <div className="need-track">
                <div
                  className="need-fill"
                  style={{
                    width: `${Math.min(100, (project.wood_have / Math.max(1, project.wood_needed)) * 100)}%`,
                    backgroundColor: '#efaa56',
                  }}
                />
              </div>
            </div>

            {project.stone_needed > 0 && (
              <div className="need-row">
                <div className="need-label-row">
                  <span>
                    <ResourceIcon type="stone" /> Piedra
                  </span>
                  <span style={{ fontFamily: 'var(--font-mono)' }}>
                    {project.stone_have} / {project.stone_needed}
                  </span>
                </div>
                <div className="need-track">
                  <div
                    className="need-fill"
                    style={{
                      width: `${Math.min(100, (project.stone_have / Math.max(1, project.stone_needed)) * 100)}%`,
                      backgroundColor: '#94a6bf',
                    }}
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Leyes vigentes */}
      <div className="card">
        <div className="card-title">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <Scale size={13} />
            Leyes vigentes ({activeLaws.length})
          </span>
        </div>
        {activeLaws.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
            La aldea se rige por costumbre; aún no hay leyes promulgadas.
          </div>
        ) : (
          <div className="memory-list">
            {activeLaws.map((law) => (
              <div key={law.id} className="memory-item">
                <div className="memory-meta">
                  <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>
                    {law.title}
                  </span>
                  <span>Día {law.enacted_day}</span>
                </div>
                <div style={{ fontSize: '12px', color: 'var(--text-secondary)' }}>
                  {law.description}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Tablón de propuestas */}
      <div className="card">
        <div className="card-title">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <ScrollText size={13} />
            Tablón de la plaza ({politics.proposals.length})
          </span>
        </div>
        {politics.proposals.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
            No hay propuestas publicadas en el tablón todavía.
          </div>
        ) : (
          <div className="memory-list">
            {[...politics.proposals].reverse().slice(0, 8).map((prop) => (
              <div key={prop.id} className="memory-item">
                <div className="memory-meta">
                  <span style={{ color: 'var(--text-primary)', fontWeight: 600 }}>
                    {prop.title}
                  </span>
                  <span>
                    +{prop.votes_for.length} / -{prop.votes_against.length}
                  </span>
                </div>
                <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)' }}>
                  {prop.description}
                </div>
                <div className="memory-meta">
                  <span>Por {prop.author_name}</span>
                  <span>
                    {prop.status === 'open'
                      ? 'Abierta'
                      : prop.status === 'passed'
                      ? 'Aprobada'
                      : 'Rechazada'}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <SocietyCards society={society} villagers={villagers} onSelectVillager={onSelectVillager} />

      {/* Precios de mercado */}
      {priceEntries.length > 0 && (
        <div className="card">
          <div className="card-title">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
              <Coins size={13} color="#ffca62" />
              Precios de mercado
            </span>
            <span>Monedas</span>
          </div>
          <div className="market-grid">
            {priceEntries.map(([res, price]) => (
              <div key={res} className="market-item">
                <span className="market-res">
                  <ResourceIcon type={res} />
                  <span>{RESOURCE_LABELS[res]?.label ?? res}</span>
                </span>
                <span className="market-price">
                  <Coins size={12} color="#ffca62" />
                  {price}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  );
}

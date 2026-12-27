import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  Axe, Pickaxe, Activity, Apple, ArrowLeft, ArrowLeftRight, Bandage, Bed, ChevronRight, HeartCrack, Swords, Coins, Compass, Crosshair, Crown,
  Eye, Flag, Footprints, Gift, GraduationCap, Hammer, Hand, Handshake, HandHelping, Lightbulb, Heart, HeartPulse, Hourglass, Landmark, Megaphone, MessageSquare, Moon,
  ScrollText, Send, Smile, Sparkles, Sprout, Target, UsersRound, Utensils, Vote, Zap,
} from 'lucide-react';
import { useAdmin, worldApi } from '../api/client';
import { drawVillager, paletteForVillager } from '../world/pixelArt';
import { FaunaCard } from './FaunaCard';
import { InnerLifeCards } from './InnerLifeCards';
import { ResourceIcon } from './ResourceIcon';
import {
  ACTION_LABELS,
  DECISION_SOURCE_LABELS,
  MEMORY_KIND_LABELS,
  RESOURCE_LABELS,
  type Animal,
  type InterviewResponse,
  type PoliticsState,
  type ResourceType,
  type SocietyState,
  type Villager,
  type VillagerDetail,
} from '../types/world';

interface VillagerPanelProps {
  villagers: Villager[];
  selectedVillagerId: string | null;
  followSelected: boolean;
  politics?: PoliticsState;
  society?: SocietyState;
  animals?: Animal[];
  /** Tick actual, para contar lo que falta de una recuperación. */
  tick: number;
  detail: VillagerDetail | null;
  detailLoading: boolean;
  detailError: boolean;
  onRetryDetail: () => void;
  onSelectVillager: (villagerId: string | null) => void;
  onFocusVillager: (villagerId: string) => void;
  onToggleFollow: () => void;
}

function Portrait({ villager, large = false }: { villager: Villager; large?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const { id, appearance } = villager;
  const { shirt_color, skin_tone, hair_color, pants_color, accessory } = appearance;
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, 20, 20);
    ctx.save();
    ctx.translate(0, 1);
    drawVillager(ctx, paletteForVillager(id, 0, {
      shirt_color, skin_tone, hair_color, pants_color, accessory,
    }));
    ctx.restore();
  }, [id, shirt_color, skin_tone, hair_color, pants_color, accessory]);
  return <canvas aria-hidden ref={ref} width={20} height={20}
    className={large ? 'portrait large' : 'portrait'} style={{ color: shirt_color }} />;
}

const activityIcons: Record<string, typeof Hammer> = {
  walk: Footprints, eat: Utensils, sleep: Moon, work: Hammer, gather: Sprout,
  talk: MessageSquare, trade: ArrowLeftRight, wait: Hourglass, build: Hammer,
  run_for_mayor: Megaphone, vote: Vote, propose_law: ScrollText, decree: Landmark,
  give: Gift, ask: HandHelping, promise: Handshake, take: Hand, teach: GraduationCap,
  follow: Eye, refuse: Hand, found_group: Flag, join_group: Flag, leave_group: Flag,
  invent: Lightbulb,
  attack: Swords, hunt: Crosshair, heal: Bandage, court: Heart, break_up: HeartCrack,
  fell_tree: Axe, demolish: Pickaxe,
};

// El motor avanza 5 minutos simulados por tick (minutes_per_tick); el estado no lo envía.
const MINUTES_PER_TICK = 5;

function remainingText(ticks: number): string {
  const minutes = ticks * MINUTES_PER_TICK;
  const hours = Math.floor(minutes / 60);
  if (hours === 0) return `${minutes} min simulados`;
  return `${hours} h${minutes % 60 ? ` ${minutes % 60} min` : ''} simuladas`;
}

function bondLabel(affinity: number, partner: boolean): string {
  if (partner) return 'Pareja';
  if (affinity >= 35) return 'Amistad';
  if (affinity > -15) return 'Conocidos';
  if (affinity > -50) return 'Tensión';
  return 'Enemistad';
}

const needs = [
  { key: 'hunger', label: 'Saciedad', icon: Apple },
  { key: 'energy', label: 'Energía', icon: Zap },
  { key: 'social', label: 'Socialización', icon: UsersRound },
] as const;

function needColor(value: number): string {
  if (value >= 60) return '#76d9a3';
  if (value >= 30) return '#f0b24b';
  return '#ff8b89';
}

function relationClass(affinity: number): string {
  if (affinity >= 15) return 'rel-score pos';
  if (affinity <= -15) return 'rel-score neg';
  return 'rel-score neu';
}

export function VillagerPanel({
  villagers,
  selectedVillagerId,
  followSelected,
  politics,
  society,
  animals,
  tick,
  detail,
  detailLoading,
  detailError,
  onRetryDetail,
  onSelectVillager,
  onFocusVillager,
  onToggleFollow,
}: VillagerPanelProps) {
  const admin = useAdmin();
  const [showNeeds, setShowNeeds] = useState(false);
  const [question, setQuestion] = useState('');
  const [interviewBusy, setInterviewBusy] = useState(false);
  const [interviewError, setInterviewError] = useState<string | null>(null);
  const [interviewLogs, setInterviewLogs] = useState<Record<string, InterviewResponse[]>>({});

  useEffect(() => {
    setQuestion('');
    setInterviewError(null);
  }, [selectedVillagerId]);
  const villagerById = new Map(villagers.map((v) => [v.id, v]));
  const selected = selectedVillagerId ? villagerById.get(selectedVillagerId) ?? detail?.villager ?? null : null;

  if (!selected) {
    return (
      <section className="roster">
        <div className="roster-head">
          <h2>Habitantes <span>{villagers.length}</span></h2>
          <div className="view-switch" role="group" aria-label="Vista de población">
            <button type="button" aria-label="Actividades" title="Actividades"
              aria-pressed={!showNeeds} onClick={() => setShowNeeds(false)}>
              <Activity size={17} />
            </button>
            <button type="button" aria-label="Necesidades" title="Necesidades"
              aria-pressed={showNeeds} onClick={() => setShowNeeds(true)}>
              <HeartPulse size={17} />
            </button>
          </div>
        </div>
        <FaunaCard animals={animals ?? []} />
        <div className="villager-roster">
          {villagers.map(v => {
            const action = v.current_action?.action ?? (v.active_conversation_with ? 'talk' : null);
            const ActivityIcon = action ? activityIcons[action] ?? Hourglass : v.pending_decision ? Sparkles : Hourglass;
            const label = action ? ACTION_LABELS[action]?.label ?? v.current_activity
              : v.pending_decision ? 'Pensando' : 'En reposo';
            return (
              <button key={v.id} type="button" className="roster-item"
                title={v.current_activity} onClick={() => onSelectVillager(v.id)}>
                <Portrait villager={v} />
                <span className="roster-info">
                  <strong>
                    {v.name}
                    {politics?.mayor_id === v.id && (
                      <Crown size={13} color="#ffca62" style={{ marginLeft: 5, verticalAlign: '-2px' }} />
                    )}
                    {v.recovering_until_tick != null ? (
                      <span className="hurt-mark" title="Recuperándose en casa">
                        <Bed size={13} role="img" aria-label="Recuperándose en casa" />
                      </span>
                    ) : (v.health ?? 100) < 100 && (
                      <span className="hurt-mark" title={`Vida ${Math.round(v.health ?? 100)} de 100`}>
                        <Bandage size={13} role="img" aria-label="Con heridas" />
                      </span>
                    )}
                  </strong>
                  <span>{v.role}</span>
                </span>
                {showNeeds ? (
                  <span className="needs-summary">
                    {needs.map(({ key, label, icon: Icon }) => (
                      <span key={key} title={label} aria-label={`${label} ${Math.round(v.needs[key])}%`}
                        style={{ color: needColor(v.needs[key]) }}>
                        <Icon size={14} />{Math.round(v.needs[key])}
                      </span>
                    ))}
                  </span>
                ) : (
                  <span className={`roster-action ${action ?? 'wait'}`}>
                    <ActivityIcon size={14} /><span>{label}</span>
                  </span>
                )}
                <ChevronRight className="row-arrow" size={15} />
              </button>
            );
          })}
        </div>
      </section>
    );
  }

  const activeDetail = detail && detail.villager.id === selected.id ? detail : null;
  const actionMeta = selected.current_action?.action
    ? ACTION_LABELS[selected.current_action.action]
    : selected.active_conversation_with ? ACTION_LABELS.talk : null;
  const inventoryEntries = (Object.entries(selected.inventory) as [ResourceType, number][]).filter(
    ([, qty]) => qty > 0
  );
  const relationships = activeDetail?.relationships ?? [];
  const memories = activeDetail?.memories ?? [];
  const isMayor = politics?.mayor_id === selected.id;
  const villagerHistory = interviewLogs[selected.id] ?? [];
  const health = selected.health ?? 100;
  const recoveryTicks = selected.recovering_until_tick != null
    ? selected.recovering_until_tick - tick : 0;
  const partner = selected.partner_id ? villagerById.get(selected.partner_id) : null;

  const handleInterviewSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q || interviewBusy) return;
    setInterviewBusy(true);
    setInterviewError(null);
    try {
      const res = await worldApi.interviewVillager(selected.id, q);
      setInterviewLogs((prev) => ({
        ...prev,
        [selected.id]: [res, ...(prev[selected.id] ?? [])].slice(0, 6),
      }));
      setQuestion('');
    } catch (err) {
      setInterviewError(
        err instanceof Error ? err.message : 'No se pudo completar la entrevista.'
      );
    } finally {
      setInterviewBusy(false);
    }
  };

  return (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
        <button
          type="button"
          className="ctrl-btn"
          onClick={() => onSelectVillager(null)}
          style={{ paddingLeft: 4 }}
        >
          <ArrowLeft size={14} />
          <span>Todos</span>
        </button>

        <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
          <button
            type="button"
            className="ctrl-btn"
            onClick={() => onFocusVillager(selected.id)}
            title="Centrar cámara en este habitante"
          >
            <Compass size={14} />
            <span>Ubicar</span>
          </button>
          <button
            type="button"
            className={`ctrl-btn ${followSelected ? 'active' : ''}`}
            onClick={onToggleFollow}
            title={followSelected ? 'Dejar de seguir cámara' : 'Seguir con la cámara'}
          >
            <Crosshair size={14} />
            <span>{followSelected ? 'Siguiendo' : 'Seguir'}</span>
          </button>
        </div>
      </div>

      {/* Identidad y personalidad */}
      <div className="card profile-card">
        <div className="villager-header">
          <Portrait villager={selected} large />
          <div className="villager-meta">
            <h2 className="villager-name" style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <span>{selected.name}</span>
              {isMayor && (
                <span className="mayor-badge" title="Alcalde actual de la aldea">
                  <Crown size={12} />
                  Alcalde
                </span>
              )}
            </h2>
            <div className="villager-name-row">
              <div className="villager-role">{selected.role}</div>
              <span className="tag accent">
                {DECISION_SOURCE_LABELS[selected.decision_source]}
              </span>
            </div>
          </div>
        </div>

        <div className="tag-list">
          {selected.personality.map((trait) => (
            <span key={trait} className="tag">
              {trait}
            </span>
          ))}
          {(selected.dynamic_traits ?? []).map((trait) => (
            <span key={`dyn-${trait}`} className="tag dynamic-trait" title="Rasgo adquirido por sus vivencias">
              <Sparkles size={10} style={{ marginRight: 3 }} />
              {trait}
            </span>
          ))}
        </div>

        {partner && (
          <div className="partner-line">
            <Heart size={13} aria-hidden />
            <span>
              Pareja de{' '}
              <button type="button" className="link-btn" onClick={() => onSelectVillager(partner.id)}>
                {partner.name}
              </button>
              {selected.partner_since_day != null && ` desde el día ${selected.partner_since_day}`}
            </span>
          </div>
        )}

        <p className="backstory">
          {selected.backstory}
        </p>
      </div>

      {admin && (
      <div className="card">
        <div className="card-title">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <MessageSquare size={12} />
            Entrevistar a {selected.name}
          </span>
          <span>En personaje</span>
        </div>
        <form className="save-input-row" onSubmit={handleInterviewSubmit}>
          <input
            type="text"
            className="text-input"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={`Pregúntale a ${selected.name}...`}
            maxLength={300}
            disabled={interviewBusy}
            aria-label={`Preguntar a ${selected.name}`}
          />
          <button
            type="submit"
            className="ctrl-btn active"
            style={{ height: 34, padding: '0 10px' }}
            disabled={interviewBusy || !question.trim()}
            title="Enviar pregunta"
          >
            <Send size={13} />
          </button>
        </form>
        {interviewError && (
          <div style={{ fontSize: '11.5px', color: 'var(--accent-red)' }}>{interviewError}</div>
        )}
        {villagerHistory.length > 0 && (
          <div className="interview-log">
            {villagerHistory.map((item, idx) => (
              <div key={idx} className="interview-entry">
                <div className="interview-q">Tú: {item.question}</div>
                <div className="interview-a">“{item.answer}”</div>
                <div className="interview-meta">
                  <span>Ánimo: {item.mood_label}</span>
                  <span>{DECISION_SOURCE_LABELS[item.source]}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      )}

      {recoveryTicks > 0 && (
        <div className="recovery-notice">
          <Bed size={18} aria-hidden />
          <div>
            <strong>Recuperándose en casa</strong>
            <span>Faltan {remainingText(recoveryTicks)}.</span>
          </div>
        </div>
      )}

      {/* Necesidades y Ánimo */}
      <div className="card">
        <div className="card-title">
          <span>Vida, necesidades y ánimo</span>
          <span>De 0 a 100</span>
        </div>
        <div className="needs-list">
          <div className="need-row">
            <div className="need-label-row">
              <span><HeartPulse size={14} />Vida{health < 30 ? ' (grave)' : health < 100 ? ' (con heridas)' : ''}</span>
              <span style={{ fontFamily: 'var(--font-mono)' }}>{Math.round(health)}%</span>
            </div>
            <div className="need-track">
              <div
                className="need-fill"
                style={{ width: `${Math.max(0, Math.min(100, health))}%`, backgroundColor: needColor(health) }}
              />
            </div>
          </div>
          {needs.map(({ key, label, icon: Icon }) => (
            <div key={key} className="need-row">
              <div className="need-label-row">
                <span><Icon size={14} />{label}</span>
                <span style={{ fontFamily: 'var(--font-mono)' }}>
                  {Math.round(selected.needs[key])}%
                </span>
              </div>
              <div className="need-track">
                <div
                  className="need-fill"
                  style={{
                    width: `${Math.max(0, Math.min(100, selected.needs[key]))}%`,
                    backgroundColor: needColor(selected.needs[key]),
                  }}
                />
              </div>
            </div>
          ))}
          {selected.mania && (
            <p className="goal-reason">
              🌀 Ha perdido el norte hasta el día {selected.mania.until_day}: {selected.mania.text}
            </p>
          )}
          {!!selected.pressure && (
            <div className="need-row">
              <div className="need-label-row">
                <span>Presión acumulada</span>
                <span style={{ fontFamily: 'var(--font-mono)' }}>{Math.round(selected.pressure)}%</span>
              </div>
              <div className="need-track">
                <div
                  className="need-fill"
                  style={{ width: `${selected.pressure}%`, backgroundColor: needColor(100 - selected.pressure) }}
                />
              </div>
            </div>
          )}
          {typeof selected.mood === 'number' && (
            <div className="need-row">
              <div className="need-label-row">
                <span>
                  <Smile size={14} /> Ánimo ({selected.mood_label ?? 'sereno'})
                </span>
                <span style={{ fontFamily: 'var(--font-mono)' }}>
                  {Math.round(selected.mood)}%
                </span>
              </div>
              <div className="need-track">
                <div
                  className="need-fill"
                  style={{
                    width: `${Math.max(0, Math.min(100, selected.mood))}%`,
                    backgroundColor: needColor(selected.mood),
                  }}
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Actividad e intención */}
      <div className="card">
        <div className="card-title">
          <span>Actividad actual</span>
          <span>
            {actionMeta ? actionMeta.label : selected.pending_decision ? 'Pensando' : 'En reposo'}
          </span>
        </div>
        <div style={{ fontSize: '12.5px', color: 'var(--text-primary)' }}>
          {selected.current_activity}
        </div>
        {selected.active_conversation_with && (
          <div className="conversation-box">
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontWeight: 600, color: '#93c5fd' }}>
                <MessageSquare size={12} />
                {selected.conversation_type === 'group' ? 'Charla grupal con ' : 'En conversación con '}
                {villagerById.get(selected.active_conversation_with)?.name ??
                  selected.active_conversation_with}
              </span>
              {typeof selected.conversation_turns_left === 'number' &&
                selected.conversation_turns_left > 0 && (
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: '10.5px', color: 'var(--text-muted)' }}>
                    {selected.conversation_turns_left} turno(s)
                  </span>
                )}
            </div>
            {selected.last_heard_speech && (
              <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)', fontStyle: 'italic' }}>
                Escuchó: “{selected.last_heard_speech}”
              </div>
            )}
          </div>
        )}
        {selected.last_intention && (
          <div className="intention-box">
            <Sparkles size={12} style={{ marginRight: 5, verticalAlign: '-1px' }} />
            “{selected.last_intention}”
          </div>
        )}
        {selected.goals.length > 0 && (
          <div className="tag-list">
            {selected.goals.map((goal) => (
              <span key={goal} className="tag" style={{ gap: 4 }}>
                <Target size={11} color="#f0b24b" />
                <span>{goal}</span>
              </span>
            ))}
          </div>
        )}
      </div>

      <InnerLifeCards villager={selected} villagers={villagers} society={society}
        onSelectVillager={onSelectVillager} />

      {/* Inventario y Monedas */}
      <div className="card">
        <div className="card-title">
          <span>Inventario</span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            {typeof selected.coins === 'number' && (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#ffca62', fontWeight: 700 }}>
                <Coins size={12} />
                {selected.coins} monedas
              </span>
            )}
            <span>({selected.position.x}, {selected.position.y})</span>
          </span>
        </div>
        {inventoryEntries.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
            Sin recursos en el inventario.
          </div>
        ) : (
          <div className="inventory-grid">
            {inventoryEntries.map(([res, qty]) => {
              const meta = RESOURCE_LABELS[res];
              return (
                <span key={res} className="inv-item">
                  <ResourceIcon type={res} />
                  <span>{meta?.label ?? res}</span>
                  <span className="inv-qty">×{qty}</span>
                </span>
              );
            })}
          </div>
        )}
      </div>

      {detailError && (
        <div className="modal-feedback err" role="alert">
          {activeDetail
            ? 'No se pudieron actualizar las relaciones y los recuerdos. Se muestran los últimos datos recibidos. '
            : 'No se pudieron cargar las relaciones y los recuerdos. '}
          <button type="button" className="link-btn" disabled={detailLoading} onClick={onRetryDetail}>
            Reintentar
          </button>
        </div>
      )}

      {/* Relaciones */}
      <div className="card">
        <div className="card-title">
          <span>
            <Heart size={12} style={{ verticalAlign: '-1px', marginRight: 4 }} />
            Relaciones{activeDetail && ` (${relationships.length})`}
          </span>
          {detailLoading && <span>Actualizando...</span>}
        </div>
        {relationships.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
            {activeDetail ? 'Aún no hay vínculos destacados.' : detailError ? 'No disponibles.' : 'Cargando...'}
          </div>
        ) : (
          <div className="rel-list">
            {relationships.slice(0, 8).map((rel) => {
              const target = villagerById.get(rel.target_id);
              return (
                <div key={rel.target_id} className="rel-row">
                  <div>
                    <button
                      type="button"
                      onClick={() => onSelectVillager(rel.target_id)}
                      style={{
                        background: 'none',
                        border: 'none',
                        padding: 0,
                        textAlign: 'left',
                      }}
                    >
                      <span className="rel-name">{target?.name ?? rel.target_id}</span>
                    </button>
                    {rel.summary && (
                      <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                        {rel.summary}
                      </div>
                    )}
                  </div>
                  <span className="rel-bond">
                    <span>{bondLabel(rel.affinity, rel.target_id === selected.partner_id)}</span>
                    <span className={relationClass(rel.affinity)}>
                      {rel.affinity >= 0 ? `+${Math.round(rel.affinity)}` : Math.round(rel.affinity)}
                    </span>
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Recuerdos */}
      <div className="card">
        <div className="card-title">
          <span>Recuerdos visibles{activeDetail && ` (${memories.length})`}</span>
        </div>
        {memories.length === 0 ? (
          <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
            {activeDetail ? 'Sin recuerdos registrados todavía.' : detailError ? 'No disponibles.' : 'Cargando...'}
          </div>
        ) : (
          <div className="memory-list">
            {memories.slice(0, 12).map((mem) => (
              <div key={mem.id} className="memory-item">
                <div className="memory-meta">
                  <span>
                    Día {mem.day} · {mem.time_str}
                  </span>
                  <span>
                    {MEMORY_KIND_LABELS[mem.kind] && `${MEMORY_KIND_LABELS[mem.kind]} · `}
                    Importancia {mem.importance}/10
                  </span>
                </div>
                <div style={{ fontSize: '12px', color: 'var(--text-primary)' }}>
                  {mem.description}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

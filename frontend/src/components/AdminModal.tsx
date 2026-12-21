import { useEffect, useState } from 'react';
import {
  CloudLightning,
  Megaphone,
  MessageCircleHeart,
  PartyPopper,
  Sprout,
  Store,
  Vote,
  Wand2,
  X,
} from 'lucide-react';
import { worldApi } from '../api/client';
import type { AdminInterventionKind, Villager } from '../types/world';

interface AdminModalProps {
  open: boolean;
  villagers: Villager[];
  selectedVillagerId: string | null;
  onClose: () => void;
  onAfterIntervention: () => Promise<void>;
}

const WORLD_ACTIONS: {
  kind: AdminInterventionKind;
  title: string;
  desc: string;
  icon: 'festival' | 'merchant' | 'harvest' | 'storm' | 'election';
}[] = [
  {
    kind: 'festival',
    title: 'Festival en la plaza',
    desc: 'Reúne a la aldea, mejora la socialización y el ánimo general.',
    icon: 'festival',
  },
  {
    kind: 'merchant_visit',
    title: 'Visita de mercader',
    desc: 'Aporta suministros a la aldea y estimula los intercambios.',
    icon: 'merchant',
  },
  {
    kind: 'bountiful_harvest',
    title: 'Cosecha abundante',
    desc: 'Regenera los huertos y nodos de alimento y hierbas.',
    icon: 'harvest',
  },
  {
    kind: 'storm',
    title: 'Desatar tormenta',
    desc: 'Cambia el clima a tormenta intensa y empuja a buscar refugio.',
    icon: 'storm',
  },
  {
    kind: 'trigger_election',
    title: 'Convocar elecciones ahora',
    desc: 'Abre una votación inmediata para elegir alcalde en la plaza.',
    icon: 'election',
  },
];

function ActionIcon({ icon }: { icon: 'festival' | 'merchant' | 'harvest' | 'storm' | 'election' }) {
  switch (icon) {
    case 'festival':
      return <PartyPopper size={16} color="#f0b24b" />;
    case 'merchant':
      return <Store size={16} color="#5aa9e6" />;
    case 'harvest':
      return <Sprout size={16} color="#58c07a" />;
    case 'storm':
      return <CloudLightning size={16} color="#b388eb" />;
    case 'election':
      return <Vote size={16} color="#ffca62" />;
  }
}

export function AdminModal({
  open,
  villagers,
  selectedVillagerId,
  onClose,
  onAfterIntervention,
}: AdminModalProps) {
  const [busy, setBusy] = useState(false);
  const [announcement, setAnnouncement] = useState('');
  const [whisperTarget, setWhisperTarget] = useState('');
  const [whisperText, setWhisperText] = useState('');
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  const firstId = villagers[0]?.id;
  useEffect(() => {
    if (!open) return;
    setFeedback(null);
    if (selectedVillagerId) {
      setWhisperTarget(selectedVillagerId);
    } else if (firstId) {
      setWhisperTarget(firstId);
    }
  }, [open, selectedVillagerId, firstId]);

  if (!open) return null;

  const runIntervention = async (
    kind: AdminInterventionKind,
    label: string,
    extra?: { target_villager_id?: string | null; message?: string | null }
  ) => {
    setBusy(true);
    setFeedback(null);
    try {
      await worldApi.sendAdminIntervention({
        kind,
        target_villager_id: extra?.target_villager_id ?? null,
        message: extra?.message ?? null,
      });
      await onAfterIntervention();
      setFeedback({ kind: 'ok', text: `${label} aplicado en la aldea.` });
    } catch (err) {
      setFeedback({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Error al aplicar la intervención.',
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Intervenciones de administrador (Modo Dios)"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="modal-dialog">
        <div className="modal-header">
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, fontWeight: 600 }}>
            <Wand2 size={16} color="#f0b24b" />
            <span>Modo Dios</span>
          </div>
          <button
            type="button"
            className="ctrl-btn"
            onClick={onClose}
            disabled={busy}
            aria-label="Cerrar ventana"
          >
            <X size={16} />
          </button>
        </div>

        <div className="modal-body">
          {feedback && (
            <div className={`modal-feedback ${feedback.kind}`}>{feedback.text}</div>
          )}

          <div className="card-title">Sucesos globales inmediatos</div>
          <div className="admin-grid">
            {WORLD_ACTIONS.map((item) => (
              <button
                key={item.kind}
                type="button"
                className="admin-action-card"
                disabled={busy}
                onClick={() => void runIntervention(item.kind, item.title)}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontWeight: 600 }}>
                  <ActionIcon icon={item.icon} />
                  <span>{item.title}</span>
                </div>
                <div style={{ fontSize: '11.5px', color: 'var(--text-secondary)', textAlign: 'left' }}>
                  {item.desc}
                </div>
              </button>
            ))}
          </div>

          <form
            className="save-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!announcement.trim()) return;
              void runIntervention('announcement', 'Anuncio a la aldea', {
                message: announcement.trim(),
              }).then(() => setAnnouncement(''));
            }}
          >
            <label className="field-label" htmlFor="admin-announcement">
              <Megaphone size={12} style={{ verticalAlign: '-1px', marginRight: 5 }} />
              Anuncio público a toda la aldea
            </label>
            <div className="save-input-row">
              <input
                id="admin-announcement"
                type="text"
                className="text-input"
                value={announcement}
                onChange={(e) => setAnnouncement(e.target.value)}
                placeholder="Mensaje a la aldea"
                maxLength={180}
                disabled={busy}
              />
              <button
                type="submit"
                className="ctrl-btn active"
                style={{ height: 34, padding: '0 12px' }}
                disabled={busy || !announcement.trim()}
              >
                Anunciar
              </button>
            </div>
          </form>

          <form
            className="save-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!whisperTarget || !whisperText.trim()) return;
              void runIntervention('whisper', 'Susurro privado', {
                target_villager_id: whisperTarget,
                message: whisperText.trim(),
              }).then(() => setWhisperText(''));
            }}
          >
            <label className="field-label" htmlFor="admin-whisper-target">
              <MessageCircleHeart size={12} style={{ verticalAlign: '-1px', marginRight: 5 }} />
              Susurro privado a un habitante (recuerdo privado)
            </label>
            <select
              id="admin-whisper-target"
              className="select-input"
              value={whisperTarget}
              onChange={(e) => setWhisperTarget(e.target.value)}
              disabled={busy}
            >
              {villagers.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name} ({v.role})
                </option>
              ))}
            </select>
            <div className="save-input-row">
              <input
                type="text"
                className="text-input"
                value={whisperText}
                onChange={(e) => setWhisperText(e.target.value)}
                placeholder="Mensaje privado"
                maxLength={180}
                disabled={busy}
              />
              <button
                type="submit"
                className="ctrl-btn primary"
                style={{ height: 34, padding: '0 12px' }}
                disabled={busy || !whisperTarget || !whisperText.trim()}
              >
                Susurrar
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

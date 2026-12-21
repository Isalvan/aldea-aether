import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Dices,
  FolderOpen,
  RotateCcw,
  Save,
  Trash2,
  X,
} from 'lucide-react';
import { worldApi } from '../api/client';
import type { SaveSlot, WorldState } from '../types/world';

export type SavesModalTab = 'saves' | 'reset';

interface SavesModalProps {
  open: boolean;
  initialTab: SavesModalTab;
  world: WorldState | null;
  onClose: () => void;
  onWorldReplaced: () => Promise<void>;
}

function formatSavedAt(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleString('es-ES', {
      day: '2-digit',
      month: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

export function SavesModal({
  open,
  initialTab,
  world,
  onClose,
  onWorldReplaced,
}: SavesModalProps) {
  const [tab, setTab] = useState<SavesModalTab>(initialTab);
  const [saves, setSaves] = useState<SaveSlot[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saveName, setSaveName] = useState('');
  const [seedInput, setSeedInput] = useState('');
  const [confirmLoadId, setConfirmLoadId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    setTab(initialTab);
    setConfirmLoadId(null);
    setConfirmDeleteId(null);
    setConfirmReset(false);
    setFeedback(null);
    if (world) {
      setSaveName(`Día ${world.clock.day} (${world.clock.time_str})`);
      setSeedInput(String(world.seed));
    }
    void refreshSaves();
  }, [open, initialTab, world?.seed]);

  const refreshSaves = async () => {
    setLoadingList(true);
    try {
      const list = await worldApi.listSaves();
      setSaves(list);
    } catch (err) {
      setFeedback({
        kind: 'err',
        text: err instanceof Error ? err.message : 'No se pudieron cargar las partidas.',
      });
    } finally {
      setLoadingList(false);
    }
  };

  if (!open) return null;

  const handleCreateSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = saveName.trim();
    if (!trimmed) return;
    setBusy(true);
    setFeedback(null);
    try {
      const created = await worldApi.createSave(trimmed);
      setFeedback({ kind: 'ok', text: `Partida «${created.name}» guardada correctamente.` });
      await refreshSaves();
    } catch (err) {
      setFeedback({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Error al guardar la partida.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleLoadSave = async (slot: SaveSlot) => {
    setBusy(true);
    setFeedback(null);
    try {
      await worldApi.loadSave(slot.id);
      await onWorldReplaced();
      setConfirmLoadId(null);
      onClose();
    } catch (err) {
      setFeedback({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Error al cargar la partida.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteSave = async (slot: SaveSlot) => {
    setBusy(true);
    setFeedback(null);
    try {
      await worldApi.deleteSave(slot.id);
      setConfirmDeleteId(null);
      setFeedback({ kind: 'ok', text: `Partida «${slot.name}» eliminada.` });
      await refreshSaves();
    } catch (err) {
      setFeedback({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Error al eliminar la partida.',
      });
    } finally {
      setBusy(false);
    }
  };

  const handleResetWorld = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const parsedSeed = seedInput.trim() ? Number.parseInt(seedInput.trim(), 10) : null;
      const seed = Number.isFinite(parsedSeed) ? parsedSeed : null;
      await worldApi.sendControl({ action: 'reset_world', seed });
      await onWorldReplaced();
      setConfirmReset(false);
      onClose();
    } catch (err) {
      setFeedback({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Error al reiniciar el mundo.',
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
      aria-label="Partidas guardadas y reinicio"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div className="modal-dialog">
        <div className="modal-header">
          <div className="modal-tabs">
            <button
              type="button"
              className={`ctrl-btn ${tab === 'saves' ? 'active' : ''}`}
              onClick={() => {
                setTab('saves');
                setConfirmReset(false);
              }}
            >
              <Save size={14} />
              <span>Partidas guardadas</span>
            </button>
            <button
              type="button"
              className={`ctrl-btn ${tab === 'reset' ? 'paused' : ''}`}
              onClick={() => {
                setTab('reset');
                setConfirmLoadId(null);
                setConfirmDeleteId(null);
              }}
            >
              <RotateCcw size={14} />
              <span>Reiniciar aldea</span>
            </button>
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
            <div className={`modal-feedback ${feedback.kind}`}>
              {feedback.text}
            </div>
          )}

          {tab === 'saves' && (
            <>
              <form className="save-form" onSubmit={handleCreateSave}>
                <label className="field-label" htmlFor="save-name-input">
                  Guardar estado actual
                  {world ? ` (Día ${world.clock.day} · ${world.clock.time_str})` : ''}
                </label>
                <div className="save-input-row">
                  <input
                    id="save-name-input"
                    type="text"
                    className="text-input"
                    value={saveName}
                    onChange={(e) => setSaveName(e.target.value)}
                    placeholder="Nombre de la partida..."
                    maxLength={60}
                    disabled={busy}
                    required
                  />
                  <button
                    type="submit"
                    className="ctrl-btn primary"
                    disabled={busy || !saveName.trim()}
                    style={{ height: 34, padding: '0 12px' }}
                  >
                    <Save size={14} />
                    <span>Guardar</span>
                  </button>
                </div>
              </form>

              <div className="card-title" style={{ marginTop: 4 }}>
                <span>Archivos guardados ({saves.length})</span>
                {loadingList && <span>Cargando...</span>}
              </div>

              {saves.length === 0 ? (
                <div className="empty-state" style={{ padding: '18px 8px' }}>
                  No hay partidas guardadas todavía. Guarda una copia antes de experimentar o reiniciar.
                </div>
              ) : (
                <div className="saves-list">
                  {saves.map((slot) => (
                    <div key={slot.id} className="save-slot-row">
                      <div className="save-slot-info">
                        <div className="save-slot-name">{slot.name}</div>
                        <div className="save-slot-meta">
                          <span>
                            Día {slot.day} · {slot.time_str}
                          </span>
                          <span>Semilla {slot.seed}</span>
                          <span>{formatSavedAt(slot.saved_at)}</span>
                          <span>{formatSize(slot.size_bytes)}</span>
                        </div>
                      </div>

                      <div className="save-slot-actions">
                        {confirmLoadId === slot.id ? (
                          <>
                            <button
                              type="button"
                              className="ctrl-btn primary"
                              disabled={busy}
                              onClick={() => void handleLoadSave(slot)}
                            >
                              Confirmar carga
                            </button>
                            <button
                              type="button"
                              className="ctrl-btn"
                              disabled={busy}
                              onClick={() => setConfirmLoadId(null)}
                            >
                              Cancelar
                            </button>
                          </>
                        ) : confirmDeleteId === slot.id ? (
                          <>
                            <button
                              type="button"
                              className="ctrl-btn paused"
                              disabled={busy}
                              onClick={() => void handleDeleteSave(slot)}
                            >
                              Confirmar borrado
                            </button>
                            <button
                              type="button"
                              className="ctrl-btn"
                              disabled={busy}
                              onClick={() => setConfirmDeleteId(null)}
                            >
                              Cancelar
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              type="button"
                              className="ctrl-btn active"
                              disabled={busy}
                              onClick={() => {
                                setConfirmLoadId(slot.id);
                                setConfirmDeleteId(null);
                              }}
                              title="Cargar esta partida"
                            >
                              <FolderOpen size={13} />
                              <span>Cargar</span>
                            </button>
                            <button
                              type="button"
                              className="ctrl-btn"
                              disabled={busy}
                              onClick={() => {
                                setConfirmDeleteId(slot.id);
                                setConfirmLoadId(null);
                              }}
                              title="Eliminar esta partida"
                              aria-label={`Eliminar ${slot.name}`}
                            >
                              <Trash2 size={13} />
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}

          {tab === 'reset' && (
            <div className="reset-panel">
              <div className="reset-warning">
                <AlertTriangle size={18} color="#e56b6f" style={{ flexShrink: 0 }} />
                <div>
                  <strong>Esta acción reiniciará la aldea desde el Día 1.</strong>
                  <div style={{ marginTop: 3, color: 'var(--text-secondary)', fontSize: '12px' }}>
                    Se borrarán los recuerdos, relaciones, cronología y crónicas diarias de la partida activa.
                    Tus partidas guardadas en <em>Partidas guardadas</em> permanecerán intactas.
                  </div>
                </div>
              </div>

              <div className="save-form">
                <label className="field-label" htmlFor="reset-seed-input">
                  Semilla del mundo (opcional)
                </label>
                <div className="save-input-row">
                  <input
                    id="reset-seed-input"
                    type="number"
                    className="text-input"
                    value={seedInput}
                    onChange={(e) => setSeedInput(e.target.value)}
                    placeholder="Semilla numérica"
                    disabled={busy}
                  />
                  <button
                    type="button"
                    className="ctrl-btn"
                    style={{ height: 34, border: '1px solid var(--border-subtle)' }}
                    disabled={busy}
                    onClick={() => setSeedInput(String(Math.floor(Math.random() * 900000) + 100000))}
                    title="Generar nueva semilla aleatoria"
                  >
                    <Dices size={14} />
                    <span>Aleatoria</span>
                  </button>
                </div>
              </div>

              <div className="reset-actions">
                {!confirmReset ? (
                  <button
                    type="button"
                    className="ctrl-btn paused"
                    style={{ height: 36, padding: '0 14px' }}
                    disabled={busy}
                    onClick={() => setConfirmReset(true)}
                  >
                    <RotateCcw size={14} />
                    <span>Reiniciar aldea...</span>
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className="ctrl-btn paused"
                      style={{ height: 36, padding: '0 14px', fontWeight: 600 }}
                      disabled={busy}
                      onClick={() => void handleResetWorld()}
                    >
                      <AlertTriangle size={14} />
                      <span>Sí, confirmar reinicio definitivo</span>
                    </button>
                    <button
                      type="button"
                      className="ctrl-btn"
                      style={{ height: 36 }}
                      disabled={busy}
                      onClick={() => setConfirmReset(false)}
                    >
                      Cancelar
                    </button>
                  </>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

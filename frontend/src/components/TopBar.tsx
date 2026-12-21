import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Cpu, Lock, LogOut, RotateCcw, Save, UsersRound, WandSparkles } from 'lucide-react';
import { RESOURCE_LABELS, type ResourceType, type WorldState } from '../types/world';
import { login, logout, useAdmin, type WSConnectionState } from '../api/client';
import { SPECTATOR } from '../api/mode';
import { ResourceIcon } from './ResourceIcon';

interface TopBarProps {
  world: WorldState | null;
  wsStatus: WSConnectionState;
  controlBusy: boolean;
  onOpenMetrics: () => void;
  onOpenSaves: () => void;
  onOpenReset: () => void;
  onOpenAdmin: () => void;
}

const connectionLabels: Record<WSConnectionState, string> = {
  connected: 'En vivo',
  connecting: 'Conectando…',
  reconnecting: 'Reconectando…',
  offline: 'Sin conexión',
};

const supplies: ResourceType[] = ['food', 'wood', 'stone', 'herbs', 'craft'];

export function TopBar({
  world, wsStatus, controlBusy, onOpenMetrics, onOpenSaves, onOpenReset, onOpenAdmin,
}: TopBarProps) {
  const admin = useAdmin();
  const dialog = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [inventoryOpen, setInventoryOpen] = useState(false);
  const inventory = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!inventoryOpen) return;
    const dismiss = (event: Event) => {
      if (!inventory.current?.contains(event.target as Node)) setInventoryOpen(false);
    };
    const close = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setInventoryOpen(false);
    };
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
      document.removeEventListener('keydown', close);
    };
  }, [inventoryOpen]);

  // Otros paneles piden aquí el diálogo de acceso
  useEffect(() => {
    const open = () => dialog.current?.showModal();
    window.addEventListener('aldea:login', open);
    return () => window.removeEventListener('aldea:login', open);
  }, []);

  const metrics = world?.inference_metrics;
  const demo = metrics?.mode === 'demo' || metrics?.status === 'demo_mode';
  const model = !metrics ? 'Conectando…' : demo ? 'Modo demo' :
    metrics.status === 'connected' ? 'Ollama' : 'Sin Ollama';
  const modelDetail = demo ? 'Modo demo basado en reglas' : model + ' · ' + (metrics?.model ?? '');

  return (
    <header className="top-bar">
      <div className="brand">
        <img src="/aldea.svg" alt="" width="44" height="42" />
        <div>
          <h1 className="brand-title">{world?.name || 'Aldea Aether'}</h1>
          <span className={`connection ${wsStatus}`} role="status">{connectionLabels[wsStatus]}</span>
        </div>
      </div>
      {world && (
        <div className="stock" ref={inventory}>
          <button type="button" className="supplies" onClick={() => setInventoryOpen(open => !open)}
            title="Ver todos los recursos" aria-expanded={inventoryOpen} aria-label="Población y recursos globales">
            <span title="Habitantes"><UsersRound size={19} aria-hidden />{world.villagers.length}</span>
            {supplies.map((key) => (
              <span key={key} title={RESOURCE_LABELS[key].label}>
                <ResourceIcon type={key} />{world.global_resources[key] ?? 0}
              </span>
            ))}
            <ChevronDown size={15} aria-hidden />
          </button>
          {inventoryOpen && (
            <section className="stock-details">
              <h2>Recursos de la aldea</h2>
              <p>{world.villagers.length} habitantes</p>
              <dl>
                {(Object.keys(RESOURCE_LABELS) as ResourceType[]).map(key => (
                  <div key={key}>
                    <dt><ResourceIcon type={key} />{RESOURCE_LABELS[key].label}</dt>
                    <dd>{world.global_resources[key] ?? 0}</dd>
                  </div>
                ))}
              </dl>
            </section>
          )}
        </div>
      )}
      <div className="world-actions" role="group" aria-label="Herramientas de la aldea">
        <button type="button" className={`model-state ${demo ? 'demo' : metrics?.status ?? ''}`}
          onClick={onOpenMetrics} title={modelDetail + ' · Ver métricas de inferencia'}>
          <Cpu size={17} /><span>{model}</span>
        </button>
        {admin && <>
        <button type="button" className="admin-btn" disabled={controlBusy} onClick={onOpenAdmin}
          aria-label="Modo Dios" title="Modo Dios">
          <WandSparkles size={17} /><span>Modo Dios</span>
        </button>
        <button type="button" disabled={controlBusy} onClick={onOpenSaves}
          aria-label="Partidas" title="Guardar o cargar partidas">
          <Save size={17} /><span>Partidas</span>
        </button>
        <button type="button" disabled={controlBusy} onClick={onOpenReset}
          aria-label="Reiniciar aldea" title="Reiniciar aldea">
          <RotateCcw size={17} />
        </button>
        </>}
        {!SPECTATOR && (
          <button type="button" onClick={() => admin ? logout() : dialog.current?.showModal()}
            aria-label={admin ? 'Cerrar sesión' : 'Administrar aldea'}
            title={admin ? 'Cerrar sesión' : 'Administrar aldea'}>
            {admin ? <LogOut size={17} /> : <Lock size={17} />}
          </button>
        )}
      </div>
      <dialog ref={dialog} className="access-dialog" aria-labelledby="access-title"
        onCancel={event => { if (pending) event.preventDefault(); }}
        onClose={() => { dialog.current?.querySelector('form')?.reset(); setError(''); }}>
        <form onSubmit={async event => {
          event.preventDefault();
          const token = String(new FormData(event.currentTarget).get('token')).trim();
          if (!token || pending) return;
          setPending(true);
          try {
            await login(token);
            dialog.current?.close();
          } catch (err) {
            setError(err instanceof Error ? err.message : 'No se pudo acceder.');
          } finally {
            setPending(false);
          }
        }}>
          <h2 id="access-title">Administrar aldea</h2>
          <p>Estás en modo espectador. Introduce la clave del servidor para controlar el tiempo, gestionar partidas y entrevistar a los habitantes.</p>
          <label>Clave de administración
            <input name="token" className="text-input" type="password" autoComplete="off" required />
          </label>
          {error && <p role="alert">{error}</p>}
          <div>
            <button type="button" className="ctrl-btn" disabled={pending}
              onClick={() => dialog.current?.close()}>Cancelar</button>
            <button type="submit" className="ctrl-btn active" disabled={pending}>Entrar</button>
          </div>
        </form>
      </dialog>
    </header>
  );
}

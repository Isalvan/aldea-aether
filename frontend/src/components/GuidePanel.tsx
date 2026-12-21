import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { createPortal } from 'react-dom';
import { Lock, MessageCircleQuestion, RotateCcw, Send, X } from 'lucide-react';
import { useAdmin } from '../api/client';
import { SPECTATOR } from '../api/mode';
import { askGuide, type GuideMention, type GuideResponse, type GuideTurn } from '../api/guide';
import './GuidePanel.css';

const EXAMPLES = [
  '¿Cómo va el pueblo?',
  '¿Quién lo está pasando peor?',
  '¿Qué ha pasado hoy?',
  '¿Qué son las normas?',
];

interface Turn extends GuideTurn {
  source?: GuideResponse['source'];
  mentions?: GuideMention[];
}

// En pantallas estrechas el chat ocupa todo y sale del mapa
const narrow = () => window.matchMedia('(max-width: 900px)');

function useNarrow(): boolean {
  return useSyncExternalStore(
    (notify) => {
      const query = narrow();
      query.addEventListener('change', notify);
      return () => query.removeEventListener('change', notify);
    },
    () => narrow().matches
  );
}

interface GuidePanelProps {
  onSelectVillager: (id: string) => void;
}

// Preguntar exige administrador: en la web pública no se ofrece
export function GuidePanel(props: GuidePanelProps) {
  return SPECTATOR ? null : <GuideChat {...props} />;
}

function GuideChat({ onSelectVillager }: GuidePanelProps) {
  const admin = useAdmin();
  const fullScreen = useNarrow();
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ question: string; message: string } | null>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const restoreFocus = useRef(false);

  useEffect(() => {
    if (open) {
      (panel.current?.querySelector<HTMLElement>('[data-autofocus]') ?? panel.current)?.focus();
    } else if (restoreFocus.current) {
      restoreFocus.current = false;
      launcher.current?.focus();
    }
  }, [open, admin, fullScreen]);

  useEffect(() => {
    log.current?.scrollTo(0, log.current.scrollHeight);
  }, [turns, pending, failed, open]);

  const close = () => {
    restoreFocus.current = true;
    setOpen(false);
  };

  const ask = async (text: string) => {
    const question = text.trim();
    if (!question || pending) return;
    const history = turns;
    setPending(question);
    setFailed(null);
    setDraft('');
    try {
      const res = await askGuide(question, history);
      setTurns([
        ...history,
        { role: 'user', text: question },
        { role: 'guide', text: res.answer, source: res.source, mentions: res.mentions },
      ]);
    } catch (err) {
      setFailed({
        question,
        message: err instanceof TypeError
          ? 'No se pudo conectar con el servidor.'
          : err instanceof Error ? err.message : 'No se pudo contestar.',
      });
    } finally {
      setPending(null);
    }
  };

  const select = (id: string) => {
    if (fullScreen) setOpen(false);
    onSelectVillager(id);
  };

  if (!open) {
    return (
      <button ref={launcher} type="button" className="map-chip guide-launch"
        aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <MessageCircleQuestion size={18} aria-hidden />
        <span>Pregunta al pueblo</span>
      </button>
    );
  }

  const chat = (
    <div ref={panel} className="guide-panel" role="dialog" aria-modal={fullScreen}
      aria-labelledby="guide-title" tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation();
          close();
        }
      }}>
      <header>
        <h2 id="guide-title">Pregunta al pueblo</h2>
        <button type="button" className="ctrl-btn" onClick={close} aria-label="Cerrar el chat">
          <X size={16} />
        </button>
      </header>

      <div ref={log} className="guide-log" role="log" aria-live="polite">
        {turns.length === 0 && !pending && admin && (
          <div className="guide-examples">
            <p>Qué es cada cosa, cómo va todo, qué ha pasado o quién es quién.</p>
            {EXAMPLES.map((example) => (
              <button key={example} type="button" className="ctrl-btn" onClick={() => void ask(example)}>
                {example}
              </button>
            ))}
          </div>
        )}
        {turns.map((turn, index) => (
          <div key={index} className={`guide-turn ${turn.role}`}>
            <p>{turn.text}</p>
            {turn.mentions?.some((m) => m.kind === 'villager') && (
              <div className="tag-list">
                {turn.mentions.filter((m) => m.kind === 'villager').map((m) => (
                  <button key={m.id} type="button" className="tag accent"
                    title={`Ver a ${m.name}`} onClick={() => select(m.id)}>
                    {m.name}
                  </button>
                ))}
              </div>
            )}
            {turn.source && (
              <small>{turn.source === 'ollama' ? 'Contestó la IA' : 'Contestaron las reglas'}</small>
            )}
          </div>
        ))}
        {pending && (
          <>
            <div className="guide-turn user"><p>{pending}</p></div>
            <div className="guide-turn guide waiting"><p>Mirando cómo va el pueblo…</p></div>
          </>
        )}
        {failed && (
          <div className="guide-error">
            <p>No he podido contestar «{failed.question}». {failed.message}</p>
            {admin && (
              <button type="button" className="ctrl-btn" onClick={() => void ask(failed.question)}>
                <RotateCcw size={13} aria-hidden /> Reintentar
              </button>
            )}
          </div>
        )}
      </div>

      {admin ? (
        <form onSubmit={(event) => {
          event.preventDefault();
          void ask(draft);
        }}>
          <input data-autofocus type="text" className="text-input" value={draft} maxLength={300}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Escribe tu pregunta…" aria-label="Tu pregunta sobre el pueblo" />
          <button type="submit" className="ctrl-btn active" disabled={Boolean(pending) || !draft.trim()}
            aria-label="Enviar pregunta">
            <Send size={15} />
          </button>
        </form>
      ) : (
        <div className="guide-login">
          <p>Para preguntar hay que iniciar sesión como administrador, porque cada pregunta usa el modelo.</p>
          <button data-autofocus type="button" className="ctrl-btn active"
            onClick={() => window.dispatchEvent(new Event('aldea:login'))}>
            <Lock size={14} aria-hidden /> Iniciar sesión
          </button>
        </div>
      )}
    </div>
  );

  return fullScreen ? createPortal(chat, document.body) : chat;
}

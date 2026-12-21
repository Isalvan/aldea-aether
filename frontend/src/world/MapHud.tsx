import { Cloud, CloudLightning, CloudRain, Flame, Moon, Pause, Play, Sun, Sunrise, Sunset } from 'lucide-react';
import {
  DAY_PHASE_LABELS, SCARCITY_LABELS, SEASON_LABELS, WEATHER_LABELS, type WorldState,
} from '../types/world';

import { useAdmin } from '../api/client';

interface MapHudProps {
  world: WorldState;
  controlBusy: boolean;
  onTogglePause: () => void;
  onSetSpeed: (speed: number) => void;
}

const weatherIcons = { sunny: Sun, cloudy: Cloud, rain: CloudRain, storm: CloudLightning, heatwave: Flame };
const phaseIcons = { morning: Sun, afternoon: Sun, night: Moon, dawn: Sunrise, evening: Sunset };

export function MapHud({ world, controlBusy, onTogglePause, onSetSpeed }: MapHudProps) {
  const admin = useAdmin();
  const { clock, environment: env } = world;
  const Phase = phaseIcons[clock.day_phase];
  const Weather = env && weatherIcons[env.weather];
  const toggleLabel = clock.waiting_for_ai ? 'En pausa hasta que vuelva la IA' : clock.paused ? 'Reanudar simulación' : 'Pausar simulación';

  return (
    <>
      <div className="map-clock map-chip">
        <div className={`phase ${clock.day_phase}`} title={DAY_PHASE_LABELS[clock.day_phase]}>
          <Phase size={26} strokeWidth={2.25} />
        </div>
        <div>
          <div className="day-time">Día {clock.day}<span>{clock.time_str}</span></div>
          {env && Weather && (
            <div className="weather" title={WEATHER_LABELS[env.weather]}>
              {SEASON_LABELS[env.season]} <Weather size={13} aria-label={WEATHER_LABELS[env.weather]} />
              {env.temperature_c} °C
            </div>
          )}
        </div>
        {env && env.scarcity_level !== 'normal' && (
          <span className={`shortage ${env.scarcity_level}`}>{SCARCITY_LABELS[env.scarcity_level]}</span>
        )}
      </div>
      {admin && <div className="playback map-chip" role="group" aria-label="Controles de simulación">
        <button type="button" className="play-toggle" disabled={controlBusy || clock.waiting_for_ai}
          aria-label={toggleLabel} title={toggleLabel} onClick={onTogglePause}>
          {clock.paused ? <Play fill="currentColor" size={18} /> : <Pause fill="currentColor" size={18} />}
        </button>
        {[0.5, 1, 2, 4].map((speed) => (
          <button key={speed} type="button" aria-pressed={clock.speed === speed}
            disabled={controlBusy} onClick={() => onSetSpeed(speed)} title={`Velocidad ${speed}×`}>
            {String(speed).replace('.', ',')}×
          </button>
        ))}
      </div>}
      {clock.paused && <div role="status" className={`paused-flag ${clock.waiting_for_ai ? 'waiting' : ''}`}>
        {clock.waiting_for_ai ? <>
          <strong>En pausa: la IA está apagada</strong>
          <span>Los vecinos piensan con ella. Cuando vuelva, seguirán donde lo dejaron.</span>
        </> : 'En pausa'}
      </div>}
    </>
  );
}

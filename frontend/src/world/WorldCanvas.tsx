import { useEffect, useRef, useState, type ReactNode } from 'react';
import Phaser from 'phaser';
import { Crosshair, Focus, Heart, Maximize, Minimize, Minus, Network, Plus, Tags } from 'lucide-react';
import type { Relationship, WorldState } from '../types/world';
import { VillageScene } from './VillageScene';

interface WorldCanvasProps {
  children: ReactNode;
  wideMap: boolean;
  onToggleWideMap: () => void;
  world: WorldState | null;
  selectedVillagerId: string | null;
  followSelected: boolean;
  focusRequestNonce: number;
  showRelationships: boolean;
  relationships: Relationship[];
  onSelectVillager: (villagerId: string | null) => void;
  onFollowChanged: (following: boolean) => void;
  onToggleFollow: () => void;
  onToggleRelationships: () => void;
}

export function WorldCanvas({
  children,
  wideMap,
  onToggleWideMap,
  world,
  selectedVillagerId,
  followSelected,
  focusRequestNonce,
  showRelationships,
  relationships,
  onSelectVillager,
  onFollowChanged,
  onToggleFollow,
  onToggleRelationships,
}: WorldCanvasProps) {
  const [showLabels, setShowLabels] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const sceneRef = useRef<VillageScene | null>(null);
  const onSelectRef = useRef(onSelectVillager);
  const onFollowChangedRef = useRef(onFollowChanged);
  onSelectRef.current = onSelectVillager;
  onFollowChangedRef.current = onFollowChanged;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const scene = new VillageScene({
      onSelectVillager: (id) => onSelectRef.current(id),
      onFollowChanged: (following) => onFollowChangedRef.current(following),
    });
    sceneRef.current = scene;

    // Don't allocate a WebGL context for a provisional mount or zero-size element.
    let game: Phaser.Game | undefined;
    const ro = new ResizeObserver(([entry]) => {
      const w = Math.floor(entry.contentRect.width);
      const h = Math.floor(entry.contentRect.height);
      if (!w || !h) return;
      if (!game) {
        game = new Phaser.Game({
          type: Phaser.AUTO,
          parent: el,
          width: w,
          height: h,
          backgroundColor: '#305446',
          scene: [scene],
          audio: { noAudio: true },
          scale: { mode: Phaser.Scale.NONE, autoCenter: Phaser.Scale.NO_CENTER },
        });
      } else if (game.isBooted && (game.scale.width !== w || game.scale.height !== h)) {
        game.scale.resize(w, h);
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      game?.destroy(true);
      sceneRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (world && sceneRef.current) {
      sceneRef.current.setWorldState(world);
    }
  }, [world]);

  useEffect(() => {
    if (sceneRef.current) {
      sceneRef.current.setSelectedVillager(selectedVillagerId);
    }
  }, [selectedVillagerId]);

  useEffect(() => {
    if (sceneRef.current) {
      sceneRef.current.setFollowSelected(followSelected);
    }
  }, [followSelected]);

  useEffect(() => {
    if (focusRequestNonce > 0 && selectedVillagerId && sceneRef.current) {
      sceneRef.current.centerOnVillager(selectedVillagerId);
    }
  }, [focusRequestNonce, selectedVillagerId]);

  useEffect(() => {
    if (sceneRef.current) {
      sceneRef.current.setRelationshipsOverlay(showRelationships, relationships);
    }
  }, [showRelationships, relationships]);

  useEffect(() => {
    sceneRef.current?.setShowLabels(showLabels);
  }, [showLabels]);

  const wideLabel = wideMap ? 'Mostrar panel' : 'Ampliar mapa';
  return (
    <div className="world-stage">
      <div
        ref={containerRef}
        className="phaser-container"
        aria-label="Mapa 2D interactivo de la aldea"
      />

      {children}
      {world && (
        <>
          <div className="map-options">
            <div className="map-chip">
              <button type="button" onClick={() => setShowLabels(prev => !prev)}
                title="Etiquetas de lugares y recursos" aria-label="Etiquetas de lugares y recursos"
                aria-pressed={showLabels}>
                <Tags size={17} />
              </button>
              <button type="button" onClick={onToggleRelationships}
                title="Mostrar vínculos" aria-label="Mostrar vínculos" aria-pressed={showRelationships}>
                <Network size={17} /><span>Vínculos</span>
              </button>
              {selectedVillagerId && (
                <button type="button" onClick={onToggleFollow} title="Seguir habitante"
                  aria-label="Seguir habitante" aria-pressed={followSelected}>
                  <Crosshair size={17} /><span>{followSelected ? 'Siguiendo' : 'Seguir'}</span>
                </button>
              )}
            </div>
            {showRelationships && (
              <div className="map-chip legend">
                <span className="friend">Amistad</span>
                <span className="tension">Tensión</span>
                <span className="partner"><Heart size={11} fill="currentColor" aria-hidden />Pareja</span>
              </div>
            )}
          </div>
          <div className="map-chip zoom-controls" role="group" aria-label="Cámara">
            <button type="button" onClick={() => sceneRef.current?.adjustZoom(0.2)}
              title="Acercar cámara" aria-label="Acercar cámara"><Plus size={19} /></button>
            <button type="button" onClick={() => sceneRef.current?.adjustZoom(-0.2)}
              title="Alejar cámara" aria-label="Alejar cámara"><Minus size={19} /></button>
            <button type="button" onClick={() => sceneRef.current?.recenterMap()}
              title="Centrar aldea" aria-label="Centrar aldea"><Focus size={18} /></button>
          </div>
          <div className="map-chip expand-control">
            <button type="button" onClick={onToggleWideMap} title={wideLabel} aria-label={wideLabel}>
              {wideMap ? <Minimize size={18} /> : <Maximize size={18} />}
            </button>
          </div>
        </>
      )}
    </div>
  );
}

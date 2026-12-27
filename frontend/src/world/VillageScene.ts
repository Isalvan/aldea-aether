import Phaser from 'phaser';
import {
  FOREST_MARGIN, paintLandscape, paintStump, paintTree, STUMP_SIZE, TREE_FOOT, TREE_SIZE, type TreePlacement,
} from './landscape';
import {
  ACTION_LABELS,
  SPECIES_LABELS,
  type Animal,
  type AnimalSpecies,
  type ConstructionProject,
  type Relationship,
  type SeasonType,
  type Villager,
  type WeatherType,
  type WorldClock,
  type WorldMap,
  type WorldState,
} from '../types/world';
import {
  ensureConstructionTexture,
  ensureVillagerTextures,
  ensureZoneBuildingTexture,
  generateWorldTextures,
  TILE_SIZE,
} from './pixelArt';
import { animalSize, ensureAnimalTextures, ensureCombatTextures } from './animals';
import { DAY_MINUTES, lightAt } from './daylight';

/** Lo que comparten vecinos y animales: caminar, recibir golpes y mostrar la vida. */
interface Mover {
  container: Phaser.GameObjects.Container;
  /** Name, activity and speech: drawn above buildings and night lighting. */
  overlay: Phaser.GameObjects.Container;
  sprite: Phaser.GameObjects.Image;
  frameKeys: string[];
  targetX: number;
  targetY: number;
  /** Pixels per millisecond. */
  walkSpeed: number;
  health: number;
  healthRatio: number;
  healthBar: Phaser.GameObjects.Graphics;
  /** Milisegundos que quedan de destello y sacudida tras un golpe. */
  hurtMs: number;
}

interface AnimalVisual extends Mover {
  species: AnimalSpecies;
  nameText: Phaser.GameObjects.Text;
  danger: Phaser.GameObjects.Image;
  leaving: boolean;
}

interface DamageNumber {
  text: Phaser.GameObjects.Text;
  tick: number;
  total: number;
  age: number;
  y: number;
}

interface VillagerVisual extends Mover {
  weapon: Phaser.GameObjects.Image;
  armed: boolean;
  recovering: boolean;
  selectRing: Phaser.GameObjects.Image;
  nameText: Phaser.GameObjects.Text;
  activityText: Phaser.GameObjects.Text;
  badge: Phaser.GameObjects.Text;
  onTheWay: boolean;
  speechContainer: Phaser.GameObjects.Container;
  speechBg: Phaser.GameObjects.Graphics;
  speechText: Phaser.GameObjects.Text;
  indoors: boolean;
  lastSpeechShown: string;
  speechStartedAt: number;
  speechExpiresAt: number;
  bubbleWidth: number;
  bubbleHeight: number;
}

/** Cuánto tarda en notarse un cambio de tiempo o de estación. */
const WEATHER_FADE_MS = 1400;

const MAX_VISIBLE_SPEECH_BUBBLES = 2;
const HURT_MS = 320;
const DAMAGE_MS = 1100;
/** Zoom a partir del cual los animales llevan nombre sin pasar el ratón. */
const ANIMAL_NAME_ZOOM = 2.2;
/** Los pies de una figura quedan estos píxeles por debajo de su posición. */
const FEET_Y = 10;
/** Golpes para derribar un edificio (DEMOLISH_WORK en el motor). */
const DEMOLISH_WORK = 12;
/** Lado del pueblo original: el encuadre inicial no se aleja para enseñar todo el bosque. */
const TOWN_WIDTH = 48;
const TOWN_HEIGHT = 36;
const SPRITE_SCALE = 1.45;

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

// Farther than this is a loaded save or a tab waking up, not a walk.
const TELEPORT_DISTANCE = 4 * TILE_SIZE;

/** Buildings and villagers share one order by the ground they stand on, below the lighting (90). */
function groundDepth(y: number): number {
  return Phaser.Math.Clamp(41 + y * .035, 41, 87);
}

export interface VillageSceneCallbacks {
  onSelectVillager: (villagerId: string | null) => void;
  onFollowChanged?: (following: boolean) => void;
}

export class VillageScene extends Phaser.Scene {
  private callbacks: VillageSceneCallbacks;
  private latestState: WorldState | null = null;
  private selectedVillagerId: string | null = null;
  private followSelected = false;

  private mapSignature = '';
  private mapLayer: Phaser.GameObjects.Container | null = null;
  private buildingLayer: Phaser.GameObjects.Container | null = null;
  private constructionContainer: Phaser.GameObjects.Container | null = null;
  private constructionSig = '';
  private relationshipGfx: Phaser.GameObjects.Graphics | null = null;
  private relationships: Relationship[] = [];
  private showRelationships = false;
  private waterTiles: Phaser.GameObjects.Image[] = [];
  private glowSprites: Phaser.GameObjects.Image[] = [];
  private showLabels = false;
  private zoneLabels: Phaser.GameObjects.Text[] = [];
  private standingProps: Phaser.GameObjects.Image[] = [];
  private trees: Phaser.GameObjects.Image[] = [];
  private treeByTile = new Map<string, Phaser.GameObjects.Image>();
  private stumps = new Map<string, Phaser.GameObjects.Image>();
  private demolitionLayer: Phaser.GameObjects.Container | null = null;
  private demolitionSig = '';
  private lastTick = -1;
  private lastTickAt = 0;
  private tickMs = 500;
  private resourceBadges = new Map<string, Phaser.GameObjects.Text>();
  private villagerVisuals = new Map<string, VillagerVisual>();
  private animalVisuals = new Map<string, AnimalVisual>();
  private damageNumbers = new Map<string, DamageNumber>();
  private hoveredAnimalId: string | null = null;
  /** Tick del estado anterior; -1 mientras no haya con qué comparar. */
  private seenTick = -1;
  private showDamage = false;

  private lightingOverlay: Phaser.GameObjects.Rectangle | null = null;
  private weatherGfx: Phaser.GameObjects.Graphics | null = null;
  private currentWeather: WeatherType = 'sunny';
  private currentSeason: SeasonType = 'spring';
  private rainDrops: { x: number; y: number; speed: number; len: number }[] = [];
  private lightningAlpha = 0;
  /** Hora que se está dibujando, en minutos; alcanza a la del servidor poco a poco. */
  private lightMinutes = 0;
  private clockMinutes = 0;
  /** Minutos simulados por milisegundo real. */
  private lightSpeed = 0;
  private lightReady = false;
  /** Tinte de clima o estación, mezclado con la luz de la hora. */
  private weatherTint = { r: 255, g: 255, b: 255, floor: 0, weight: 0, glow: 0 };

  private waterTimer = 0;
  private waterFrame = 0;
  private animTimer = 0;
  private animFrame = 0;

  // Camera drag & pinch state
  private isDragging = false;
  private dragMoved = false;
  private dragStartX = 0;
  private dragStartY = 0;
  private camStartX = 0;
  private camStartY = 0;
  private pinchStartDist = 0;
  private pinchStartZoom = 1;
  private pinchMidX = 0;
  private pinchMidY = 0;
  private hoveredVillagerId: string | null = null;

  constructor(callbacks: VillageSceneCallbacks) {
    super('VillageScene');
    this.callbacks = callbacks;
  }

  create(): void {
    generateWorldTextures(this);
    ensureCombatTextures(this);
    this.cameras.main.setBackgroundColor('#162620');
    this.cameras.main.setRoundPixels(false);

    this.mapLayer = this.add.container(0, 0).setDepth(0);
    this.buildingLayer = this.add.container(0, 0).setDepth(88);
    this.constructionContainer = this.add.container(0, 0).setDepth(45);
    this.demolitionLayer = this.add.container(0, 0).setDepth(89);
    this.relationshipGfx = this.add.graphics().setDepth(95);

    // Full-screen lighting overlay fixed to camera
    this.lightingOverlay = this.add
      .rectangle(0, 0, 4096, 4096, 0x000000, 0)
      .setOrigin(0.5, 0.5)
      .setScrollFactor(0)
      .setDepth(90);

    // Weather particles overlay fixed to camera (rain/storm/winter snow)
    this.weatherGfx = this.add.graphics().setScrollFactor(0).setDepth(91);
    this.rainDrops = Array.from({ length: 85 }, () => ({
      x: Math.random() * 1400,
      y: Math.random() * 900,
      speed: 260 + Math.random() * 200,
      len: 8 + Math.random() * 7,
    }));

    this.setupCameraControls();
    this.scale.on(Phaser.Scale.Events.RESIZE, this.onViewportResize, this);
    this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
      this.scale.off(Phaser.Scale.Events.RESIZE, this.onViewportResize, this);
    });

    if (this.latestState) {
      this.applyWorldState(this.latestState);
    }
  }

  private onViewportResize(): void {
    if (!this.latestState) return;
    const cam = this.cameras.main;
    if (this.followSelected) this.zoomTo(cam.zoom);
    else this.recenterMap();
  }

  public setWorldState(state: WorldState): void {
    this.latestState = state;
    if (this.scene && this.scene.isActive()) {
      this.applyWorldState(state);
    }
  }

  public setSelectedVillager(villagerId: string | null, centerOn = false): void {
    this.selectedVillagerId = villagerId;
    this.villagerVisuals.forEach((vis, id) => {
      vis.selectRing.setVisible(id === villagerId);
    });
    if (centerOn && villagerId) {
      const vis = this.villagerVisuals.get(villagerId);
      if (vis) {
        this.cameras.main.pan(vis.container.x, vis.container.y, 320, 'Sine.easeOut');
      }
    }
  }

  public setFollowSelected(follow: boolean): void {
    this.followSelected = follow;
  }

  public setShowLabels(show: boolean): void {
    this.showLabels = show;
    this.zoneLabels.forEach(label => label.setVisible(show));
    this.resourceBadges.forEach(badge => badge.setVisible(show));
  }

  public setRelationshipsOverlay(show: boolean, relationships: Relationship[]): void {
    this.showRelationships = show;
    this.relationships = relationships;
    if (!show && this.relationshipGfx) {
      this.relationshipGfx.clear();
    }
  }

  public centerOnVillager(villagerId: string): void {
    const vis = this.villagerVisuals.get(villagerId);
    if (vis && this.cameras.main) {
      this.cameras.main.pan(vis.container.x, vis.container.y, 320, 'Sine.easeOut');
    }
  }

  private minZoom(): number {
    const cam = this.cameras.main;
    const map = this.latestState?.world_map;
    if (!map) return 0.55;
    const margin = 2 * FOREST_MARGIN;
    return Math.max(.45, cam.width / ((map.width + margin) * TILE_SIZE),
      cam.height / ((map.height + margin) * TILE_SIZE));
  }

  /** Keeps the world point under `anchor` (screen pixels) still while zooming. */
  private zoomTo(value: number, anchor?: { x: number; y: number }): void {
    const cam = this.cameras.main;
    const min = this.minZoom();
    const before = cam.zoom;
    cam.setZoom(Phaser.Math.Clamp(value, min, Math.max(min, 3.2)));
    // While following, the villager stays the centre of the view.
    if (!anchor || this.followSelected) return;
    const shift = 1 / before - 1 / cam.zoom;
    cam.scrollX += (anchor.x - cam.width / 2) * shift;
    cam.scrollY += (anchor.y - cam.height / 2) * shift;
  }

  public adjustZoom(delta: number, anchor?: { x: number; y: number }): void {
    if (this.cameras?.main) this.zoomTo(this.cameras.main.zoom + delta, anchor);
  }

  public recenterMap(): void {
    if (!this.latestState || !this.cameras?.main) return;
    if (this.followSelected) {
      this.followSelected = false;
      this.callbacks.onFollowChanged?.(false);
    }
    const map = this.latestState.world_map;
    const worldW = map.width * TILE_SIZE;
    const worldH = map.height * TILE_SIZE;
    const cam = this.cameras.main;
    const fit = Math.min(cam.width / (Math.min(map.width, TOWN_WIDTH) * TILE_SIZE),
      cam.height / (Math.min(map.height, TOWN_HEIGHT) * TILE_SIZE));
    // Newer maps have a wider meadow around the inhabited area.
    this.zoomTo(Math.max(.88, fit * (map.width >= 44 ? 1.18 : .98)));
    cam.centerOn(worldW / 2, worldH / 2);
  }

  private getTextResolution(): number {
    const dpr = typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1;
    return Math.min(Math.max(dpr, 2) * 1.5, 4);
  }

  private createCrispText(
    x: number,
    y: number,
    text: string,
    style: Phaser.Types.GameObjects.Text.TextStyle
  ): Phaser.GameObjects.Text {
    const txt = this.add.text(x, y, text, {
      ...style,
      resolution: this.getTextResolution(),
    });
    txt.texture.setFilter(Phaser.Textures.FilterMode.LINEAR);
    return txt;
  }

  private setCrispTextContent(txt: Phaser.GameObjects.Text, content: string): void {
    txt.setText(content);
    txt.texture.setFilter(Phaser.Textures.FilterMode.LINEAR);
  }

  private setupCameraControls(): void {
    this.input.addPointer(1);

    this.input.on('gameout', () => { this.hoveredVillagerId = null; this.hoveredAnimalId = null; });
    this.input.on('pointerdown', (pointer: Phaser.Input.Pointer) => {
      const p1 = this.input.pointer1;
      const p2 = this.input.pointer2;
      if (p1.isDown && p2.isDown) {
        this.isDragging = false;
        this.pinchStartDist = Phaser.Math.Distance.Between(p1.x, p1.y, p2.x, p2.y);
        this.pinchStartZoom = this.cameras.main.zoom;
        this.pinchMidX = (p1.x + p2.x) / 2;
        this.pinchMidY = (p1.y + p2.y) / 2;
        return;
      }

      this.isDragging = true;
      this.dragMoved = false;
      this.dragStartX = pointer.x;
      this.dragStartY = pointer.y;
      this.camStartX = this.cameras.main.scrollX;
      this.camStartY = this.cameras.main.scrollY;
    });

    this.input.on('pointermove', (pointer: Phaser.Input.Pointer) => {
      const p1 = this.input.pointer1;
      const p2 = this.input.pointer2;
      if (p1.isDown && p2.isDown && this.pinchStartDist > 0) {
        const dist = Phaser.Math.Distance.Between(p1.x, p1.y, p2.x, p2.y);
        const ratio = dist / this.pinchStartDist;
        const mid = { x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 };
        if (!this.followSelected) {
          const cam = this.cameras.main;
          cam.scrollX -= (mid.x - this.pinchMidX) / cam.zoom;
          cam.scrollY -= (mid.y - this.pinchMidY) / cam.zoom;
        }
        this.pinchMidX = mid.x;
        this.pinchMidY = mid.y;
        this.zoomTo(this.pinchStartZoom * ratio, mid);
        return;
      }

      if (!pointer.isDown && !pointer.wasTouch) {
        this.hoveredVillagerId = this.nearestVillager(pointer.worldX, pointer.worldY, 18);
        this.hoveredAnimalId = this.hoveredVillagerId
          ? null : this.nearestAnimal(pointer.worldX, pointer.worldY);
        this.input.setDefaultCursor(this.hoveredVillagerId || this.hoveredAnimalId ? 'pointer' : 'grab');
      }
      if (!this.isDragging || !pointer.isDown) return;
      const dx = pointer.x - this.dragStartX;
      const dy = pointer.y - this.dragStartY;
      if (Math.hypot(dx, dy) > 5) {
        this.dragMoved = true;
        if (this.followSelected) {
          this.followSelected = false;
          this.callbacks.onFollowChanged?.(false);
        }
      }
      if (this.dragMoved) {
        const cam = this.cameras.main;
        cam.scrollX = this.camStartX - dx / cam.zoom;
        cam.scrollY = this.camStartY - dy / cam.zoom;
      }
    });

    this.input.on('pointerup', (pointer: Phaser.Input.Pointer) => {
      const wasClick = this.isDragging && !this.dragMoved;
      this.isDragging = false;
      this.pinchStartDist = 0;

      if (wasClick) {
        this.handleWorldClick(pointer.worldX, pointer.worldY);
      }
    });

    this.input.on(
      'wheel',
      (
        pointer: Phaser.Input.Pointer,
        _gameObjects: Phaser.GameObjects.GameObject[],
        _deltaX: number,
        deltaY: number
      ) => {
        const zoomStep = deltaY > 0 ? -0.14 : 0.14;
        this.adjustZoom(zoomStep, pointer);
      }
    );
  }

  private nearestVillager(worldX: number, worldY: number, radius: number): string | null {
    let closestId: string | null = null;
    let closestDist = radius;

    this.villagerVisuals.forEach((vis, id) => {
      const d = Phaser.Math.Distance.Between(worldX, worldY, vis.container.x, vis.container.y - 6);
      if (d < closestDist) {
        closestDist = d;
        closestId = id;
      }
    });

    return closestId;
  }

  private nearestAnimal(worldX: number, worldY: number): string | null {
    let closestId: string | null = null;
    let closest = 1;
    this.animalVisuals.forEach((vis, id) => {
      if (vis.leaving) return;
      const { w, h } = animalSize(vis.species);
      const radius = Math.max(16, w * SPRITE_SCALE / 2);
      const d = Phaser.Math.Distance.Between(worldX, worldY,
        vis.container.x, vis.container.y + FEET_Y - h * SPRITE_SCALE / 2) / radius;
      if (d < closest) {
        closest = d;
        closestId = id;
      }
    });
    return closestId;
  }

  private handleWorldClick(worldX: number, worldY: number): void {
    const closestId = this.nearestVillager(worldX, worldY, 24);
    // Tocar un animal enseña su nombre sin soltar a quien esté seleccionado.
    this.hoveredAnimalId = closestId ? null : this.nearestAnimal(worldX, worldY);
    if (this.hoveredAnimalId) return;
    this.setSelectedVillager(closestId);
    this.callbacks.onSelectVillager(closestId);
  }

  private applyWorldState(state: WorldState): void {
    const map = state.world_map;
    const base = `${map.seed}:${map.width}x${map.height}:`;
    const sig = base + map.zones.map(z => `${z.id}@${z.x},${z.y}`).join('|');
    // Talar solo quita un árbol; si vuelve alguno (otra partida) se repinta.
    const felled = new Set((map.cleared ?? []).map(([x, y]) => `${x},${y}`));
    const regrown = [...this.stumps.keys()].some(key => !felled.has(key));
    if (sig !== this.mapSignature || regrown) {
      const changedWorld = !this.mapSignature.startsWith(base);
      this.rebuildMap(map);
      this.mapSignature = sig;
      if (changedWorld) {
        this.clearFauna();
        this.seenTick = -1;
        this.lightReady = false;
        this.recenterMap();
      }
    } else {
      this.syncClearings(map, true);
    }
    this.syncDemolitions(state);

    // Update resource node counters
    map.resource_nodes.forEach((node) => {
      const badge = this.resourceBadges.get(node.id);
      if (badge) {
        this.setCrispTextContent(badge, `${node.amount}`);
        badge.setAlpha(node.amount > 0 ? 0.95 : 0.45);
      }
    });

    this.currentWeather = state.environment?.weather ?? 'sunny';
    this.currentSeason = state.environment?.season ?? 'spring';

    this.measureTick(state.clock.tick);
    this.syncLightClock(state.clock);
    // Tras cargar una partida o volver a la pestaña no hay golpes que contar.
    const elapsed = state.clock.tick - this.seenTick;
    this.showDamage = this.seenTick >= 0 && elapsed >= 0 && elapsed <= 10;
    this.seenTick = state.clock.tick;

    // Sync villagers
    const seenIds = new Set<string>();
    state.villagers.forEach((villager, idx) => {
      seenIds.add(villager.id);
      this.upsertVillager(villager, idx);
    });

    // Remove stale villagers (e.g. after world reset)
    this.villagerVisuals.forEach((vis, id) => {
      if (!seenIds.has(id)) {
        vis.container.destroy();
        vis.overlay.destroy();
        this.villagerVisuals.delete(id);
      }
    });

    this.syncAnimals(state.animals ?? []);

    // Active construction scaffolding
    this.syncConstructionOverlay(state.politics?.active_construction ?? null);
  }

  private syncLightClock(clock: WorldClock): void {
    const minutes = clock.hour * 60 + clock.minute;
    // Diferencia por el camino corto, para cruzar la medianoche hacia delante.
    const gap = ((minutes - this.lightMinutes + DAY_MINUTES * 1.5) % DAY_MINUTES) - DAY_MINUTES / 2;
    this.clockMinutes = minutes;
    if (!this.lightReady || Math.abs(gap) > 60) {
      // Primera carga, partida cargada o salto grande: sin transición.
      this.lightMinutes = minutes;
      this.lightSpeed = 0;
      this.weatherTint = this.weatherTarget();
      this.lightReady = true;
    } else {
      this.lightSpeed = gap / (this.tickMs * 1.12);
    }
  }

  private weatherTarget(): VillageScene['weatherTint'] {
    const tint = (color: number, floor: number, weight = 1, glow = 0) =>
      ({ r: color >> 16, g: (color >> 8) & 255, b: color & 255, floor, weight, glow });
    if (this.currentWeather === 'storm') return tint(0x16243b, .28, 1, .55);
    if (this.currentWeather === 'rain') return tint(0x263f5c, .16);
    // El calor y el invierno solo tiñen mientras hay luz.
    const daylight = 1 - Math.min(1, lightAt(this.lightMinutes).glow / .92);
    if (this.currentWeather === 'heatwave') return tint(0xf59e0b, .11, daylight);
    if (this.currentSeason === 'winter') return tint(0xcfe8ff, .08, daylight);
    // Al despejar conserva el color mientras se desvanece.
    return { ...this.weatherTint, floor: 0, weight: 0, glow: 0 };
  }

  private updateLighting(dt: number): void {
    if (!this.lightingOverlay || !this.lightReady) return;
    if (!this.latestState?.clock.paused && this.lightSpeed !== 0) {
      const gap = ((this.clockMinutes - this.lightMinutes + DAY_MINUTES * 1.5) % DAY_MINUTES)
        - DAY_MINUTES / 2;
      const step = this.lightSpeed * dt;
      if (Math.abs(step) >= Math.abs(gap)) {
        this.lightMinutes = this.clockMinutes;
        this.lightSpeed = 0;
      } else {
        this.lightMinutes = (this.lightMinutes + step + DAY_MINUTES) % DAY_MINUTES;
      }
    }

    const target = this.weatherTarget();
    const ease = 1 - Math.exp(-dt / WEATHER_FADE_MS);
    const weather = this.weatherTint;
    for (const key of ['r', 'g', 'b', 'floor', 'weight', 'glow'] as const) {
      weather[key] += (target[key] - weather[key]) * ease;
    }

    const light = lightAt(this.lightMinutes);
    const mix = (a: number, b: number) => a + (b - a) * weather.weight;
    const color = Phaser.Display.Color.GetColor(
      Math.round(mix(light.r, weather.r)),
      Math.round(mix(light.g, weather.g)),
      Math.round(mix(light.b, weather.b)),
    );
    this.lightingOverlay.setFillStyle(color, mix(light.alpha, Math.max(light.alpha, weather.floor)));
    this.lightingOverlay.setPosition(this.cameras.main.width / 2, this.cameras.main.height / 2);

    const glow = Math.max(light.glow, weather.glow);
    for (const sprite of this.glowSprites) sprite.setAlpha(glow);
  }

  private syncAnimals(animals: Animal[]): void {
    const seen = new Set<string>();
    for (const animal of animals) {
      seen.add(animal.id);
      this.upsertAnimal(animal);
    }
    // Los que ya no están se desvanecen en update().
    this.animalVisuals.forEach((vis, id) => {
      if (!seen.has(id)) vis.leaving = true;
    });
  }

  private upsertAnimal(animal: Animal): void {
    const targetX = (animal.position.x + .5) * TILE_SIZE;
    const targetY = (animal.position.y + .5) * TILE_SIZE;
    const top = FEET_Y - animalSize(animal.species).h * SPRITE_SCALE;

    let vis = this.animalVisuals.get(animal.id);
    if (!vis) {
      const frameKeys = ensureAnimalTextures(this, animal.species);
      const container = this.add.container(targetX, targetY).setAlpha(0);
      const overlay = this.add.container(targetX, targetY).setAlpha(0);
      const sprite = this.add.image(0, FEET_Y, frameKeys[0]).setOrigin(.5, 1).setScale(SPRITE_SCALE);
      const healthBar = this.add.graphics().setPosition(0, top - 4);
      const danger = this.add.image(0, top - 13, 'prop-danger').setVisible(false);
      const nameText = this.createCrispText(0, 13, SPECIES_LABELS[animal.species] ?? animal.species, {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '12px',
        fontStyle: 'bold',
        color: '#e8f0d8',
        stroke: '#273036',
        strokeThickness: 4,
      }).setOrigin(.5, 0).setVisible(false);
      container.add(sprite);
      overlay.add([healthBar, danger, nameText]);
      vis = {
        species: animal.species, container, overlay, sprite, frameKeys, healthBar, danger, nameText,
        targetX, targetY, walkSpeed: 0, health: animal.health, healthRatio: 1, hurtMs: 0, leaving: false,
      };
      this.animalVisuals.set(animal.id, vis);
    }

    this.takeHit(animal.id, vis, animal.health, vis.container.y + top);
    this.retarget(vis, targetX, targetY);
    vis.leaving = false;
    vis.danger.setVisible(animal.state === 'hunting');
    this.drawHealthBar(vis, animal.health / (animal.max_health || 1));
  }

  private clearFauna(): void {
    this.animalVisuals.forEach((vis) => {
      vis.container.destroy();
      vis.overlay.destroy();
    });
    this.animalVisuals.clear();
    this.damageNumbers.forEach((n) => n.text.destroy());
    this.damageNumbers.clear();
    this.hoveredAnimalId = null;
  }

  private retarget(mover: Mover, targetX: number, targetY: number): void {
    if (mover.targetX !== targetX || mover.targetY !== targetY) {
      const distance = Math.hypot(targetX - mover.container.x, targetY - mover.container.y);
      if (distance > TELEPORT_DISTANCE) mover.container.setPosition(targetX, targetY);
      // Slightly slower than the server, so a late message does not stop the walk.
      mover.walkSpeed = distance / (this.tickMs * 1.12);
    }
    mover.targetX = targetX;
    mover.targetY = targetY;
  }

  /** Si la vida ha bajado, destello, sacudida y el daño acumulado del tick. */
  private takeHit(id: string, mover: Mover, health: number, y: number): void {
    const damage = Math.round(mover.health - health);
    mover.health = health;
    if (!this.showDamage || damage < 1) return;
    mover.hurtMs = HURT_MS;

    const tick = this.seenTick;
    let number = this.damageNumbers.get(id);
    if (number && number.tick === tick) {
      number.total += damage;
      this.setCrispTextContent(number.text, `-${number.total}`);
      return;
    }
    number?.text.destroy();
    const text = this.createCrispText(mover.container.x, y, `-${damage}`, {
      fontFamily: 'ui-monospace, monospace',
      fontSize: '14px',
      fontStyle: 'bold',
      color: '#ffb4a8',
      stroke: '#3b1420',
      strokeThickness: 4,
    }).setOrigin(.5, 1).setDepth(3000);
    this.damageNumbers.set(id, { text, tick, total: damage, age: 0, y });
  }

  private drawHealthBar(mover: Mover, ratio: number): void {
    const value = Phaser.Math.Clamp(ratio, 0, 1);
    if (value === mover.healthRatio) return;
    mover.healthRatio = value;
    mover.healthBar.clear();
    if (value >= 1) return;
    mover.healthBar.fillStyle(0x241626, .9).fillRect(-11, -2, 22, 5);
    mover.healthBar.fillStyle(value >= .6 ? 0x76d9a3 : value >= .3 ? 0xf0b24b : 0xff6b6b, 1)
      .fillRect(-10, -1, Math.max(1, Math.round(20 * value)), 3);
  }

  /** Un paso hacia la casilla del servidor, con su animación y los efectos del golpe. */
  private stepMover(mover: Mover, delta: number): boolean {
    const dx = mover.targetX - mover.container.x;
    const dy = mover.targetY - mover.container.y;
    const dist = Math.hypot(dx, dy);
    const moving = dist > 0.6;

    if (moving) {
      const step = Math.min(1, mover.walkSpeed * delta / dist);
      mover.container.x += dx * step;
      mover.container.y += dy * step;
      mover.sprite.setTexture(mover.frameKeys[this.animFrame === 0 ? 1 : 2]);
      if (Math.abs(dx) > 1) mover.sprite.setFlipX(dx < 0);
    } else {
      mover.container.x = mover.targetX;
      mover.container.y = mover.targetY;
      mover.sprite.setTexture(mover.frameKeys[0]);
    }

    if (mover.hurtMs > 0) {
      if (!this.latestState?.clock.paused) mover.hurtMs -= Math.min(delta, 100);
      mover.sprite.setTint(0xff7b72);
      mover.sprite.x = reducedMotion() ? 0 : Math.sin(mover.hurtMs * .09) * 1.8;
    } else {
      mover.sprite.clearTint();
      mover.sprite.x = 0;
    }
    mover.container.setDepth(groundDepth(mover.container.y));
    mover.overlay.setPosition(mover.container.x, mover.container.y).setDepth(100 + mover.container.y);
    return moving;
  }

  private updateAnimals(delta: number, dt: number): void {
    const zoom = this.cameras.main.zoom;
    const scale = Phaser.Math.Clamp(1 / zoom, .5, 1.32);
    this.animalVisuals.forEach((vis, id) => {
      this.stepMover(vis, delta);
      const alpha = Phaser.Math.Clamp(vis.container.alpha + (vis.leaving ? -dt : dt) / 450, 0, 1);
      vis.container.setAlpha(alpha);
      vis.overlay.setAlpha(alpha);
      if (vis.leaving && alpha === 0) {
        vis.container.destroy();
        vis.overlay.destroy();
        this.animalVisuals.delete(id);
        return;
      }
      vis.nameText.setScale(scale).setVisible(id === this.hoveredAnimalId || zoom >= ANIMAL_NAME_ZOOM);
    });
  }

  private updateDamageNumbers(dt: number): void {
    if (this.latestState?.clock.paused) return;
    const rise = reducedMotion() ? 0 : 20;
    this.damageNumbers.forEach((number, id) => {
      number.age += dt;
      const t = number.age / DAMAGE_MS;
      if (t >= 1) {
        number.text.destroy();
        this.damageNumbers.delete(id);
        return;
      }
      number.text.setY(number.y - rise * t).setAlpha(Math.min(1, 2 - 2 * t));
    });
  }

  /** Learns the real pace of the server so that each step lasts until the next one. */
  private measureTick(tick: number): void {
    if (tick === this.lastTick) return;
    const now = performance.now();
    const sample = (now - this.lastTickAt) / (tick - this.lastTick);
    if (this.lastTick >= 0 && sample > 30 && sample < 2500) {
      this.tickMs += (sample - this.tickMs) * .3;
    }
    this.lastTick = tick;
    this.lastTickAt = now;
  }

  private syncConstructionOverlay(project: ConstructionProject | null): void {
    if (!this.constructionContainer) return;
    const active = project && !project.completed ? project : null;
    const sig = active
      ? `${active.id}:${active.x},${active.y}:${active.wood_have}/${active.wood_needed}:${active.stone_have}/${active.stone_needed}:${active.demolition_work}`
      : '';
    if (sig === this.constructionSig) return;
    this.constructionSig = sig;
    this.constructionContainer.removeAll(true);
    if (!active) return;

    const cx = (active.x + active.width / 2) * TILE_SIZE;
    const cy = (active.y + active.height / 2) * TILE_SIZE;
    const texKey = ensureConstructionTexture(this, active);
    const img = this.add.image(cx, cy, texKey);
    const materialsText =
      active.stone_needed > 0
        ? `${active.wood_have}/${active.wood_needed} madera · ${active.stone_have}/${active.stone_needed} piedra`
        : `${active.wood_have}/${active.wood_needed} madera`;
    const label = this.createCrispText(
      cx,
      active.y * TILE_SIZE - 10,
      `En obra: ${active.name} (${materialsText})`,
      {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '12px',
        fontStyle: 'bold',
        color: '#ffdf8c',
        backgroundColor: 'rgba(20, 22, 35, 0.86)',
        padding: { x: 6, y: 2 },
      }
    ).setOrigin(0.5, 0.5);
    this.constructionContainer.add([img, label]);
    this.constructionContainer.setDepth(groundDepth((active.y + active.height) * TILE_SIZE));
  }

  /** Tocón en cada casilla talada; al talar en directo, el árbol cae antes de irse. */
  private syncClearings(map: WorldMap, animate: boolean): void {
    for (const [x, y] of map.cleared ?? []) {
      const key = `${x},${y}`;
      if (this.stumps.has(key) || map.tiles[y]?.[x] !== 'grass') continue;
      if (!this.textures.exists('prop-stump')) {
        const texture = this.textures.createCanvas('prop-stump', STUMP_SIZE, STUMP_SIZE);
        if (!texture) return;
        paintStump(texture.getContext());
        texture.refresh();
        texture.setFilter(Phaser.Textures.FilterMode.NEAREST);
      }
      this.stumps.set(key, this.add.image((x + .5) * TILE_SIZE, (y + .5) * TILE_SIZE, 'prop-stump')
        .setScale(2).setDepth(1));

      const tree = this.treeByTile.get(key);
      if (!tree) continue;
      this.treeByTile.delete(key);
      this.trees = this.trees.filter(t => t !== tree);
      this.standingProps = this.standingProps.filter(t => t !== tree);
      if (!animate || reducedMotion()) {
        tree.destroy();
      } else {
        this.tweens.add({
          targets: tree, angle: x % 2 ? 85 : -85, alpha: 0, duration: 700, ease: 'Quad.easeIn',
          onComplete: () => tree.destroy(),
        });
      }
    }
  }

  /** Cartel y barra de los derribos empezados. */
  private syncDemolitions(state: WorldState): void {
    if (!this.demolitionLayer) return;
    const project = state.politics?.active_construction;
    const sites = [
      ...state.world_map.zones,
      ...(project && !project.completed ? [project] : []),
    ].filter(site => site.demolition_work > 0);
    const sig = sites.map(s => `${s.id}@${s.x},${s.y}:${s.demolition_work}`).join('|');
    if (sig === this.demolitionSig) return;
    this.demolitionSig = sig;
    this.demolitionLayer.removeAll(true);
    for (const site of sites) {
      const cx = (site.x + site.width / 2) * TILE_SIZE;
      const cy = (site.y + site.height) * TILE_SIZE + 4;
      const done = Math.min(1, site.demolition_work / DEMOLISH_WORK);
      const label = this.createCrispText(cx, cy + 14,
        `Derribando: ${site.name} (${site.demolition_work}/${DEMOLISH_WORK})`, {
          fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
          fontSize: '12px',
          fontStyle: 'bold',
          color: '#ffb4a8',
          backgroundColor: 'rgba(20, 22, 35, 0.86)',
          padding: { x: 6, y: 2 },
        }).setOrigin(.5, .5);
      const bar = this.add.graphics();
      bar.fillStyle(0x141623, .86).fillRect(cx - 26, cy, 52, 6);
      bar.fillStyle(0xff8b89, 1).fillRect(cx - 25, cy + 1, 50 * done, 4);
      this.demolitionLayer.add([bar, label]);
    }
  }

  private plantTree({ kind, x, y, tile }: TreePlacement): void {
    const key = `tree-${kind}`;
    if (!this.textures.exists(key)) {
      const texture = this.textures.createCanvas(key, TREE_SIZE, TREE_SIZE);
      if (!texture) return;
      paintTree(texture.getContext(), kind);
      texture.refresh();
      texture.setFilter(Phaser.Textures.FilterMode.NEAREST);
    }
    const tree = this.add.image(x * 2, y * 2, key).setScale(2)
      .setOrigin(TREE_FOOT.x / TREE_SIZE, TREE_FOOT.y / TREE_SIZE)
      .setDepth(groundDepth(y * 2));
    this.trees.push(tree);
    this.standingProps.push(tree);
    if (tile) this.treeByTile.set(tile, tree);
  }

  /** Thins the foliage in front of a villager instead of hiding them. */
  private revealBehindTrees(dt: number): void {
    const people: Mover[] = [...this.villagerVisuals.values()].filter(v => !v.indoors);
    people.push(...this.animalVisuals.values());
    for (const tree of this.trees) {
      const covers = people.some(({ container: { x, y } }) =>
        Math.abs(x - tree.x) < 24 && y < tree.y && y > tree.y - 58);
      const target = covers ? .5 : 1;
      if (tree.alpha !== target) {
        tree.setAlpha(Phaser.Math.Clamp(tree.alpha + (covers ? -dt : dt) / 400, .5, 1));
      }
    }
  }

  private rebuildMap(map: WorldMap): void {
    if (!this.mapLayer || !this.buildingLayer) return;
    this.mapLayer.removeAll(true);
    this.buildingLayer.removeAll(true);
    this.glowSprites.forEach((g) => g.destroy());
    this.standingProps.forEach((prop) => prop.destroy());
    this.standingProps = [];
    this.trees = [];
    this.treeByTile.clear();
    this.stumps.forEach((stump) => stump.destroy());
    this.stumps.clear();
    this.waterTiles = [];
    this.glowSprites = [];
    this.zoneLabels = [];
    this.resourceBadges.clear();

    const worldW = map.width * TILE_SIZE;
    const worldH = map.height * TILE_SIZE;
    const margin = FOREST_MARGIN * TILE_SIZE;
    this.cameras.main.setBounds(-margin, -margin, worldW + margin * 2, worldH + margin * 2);

    // One static texture keeps the cost of the scenery independent of its detail.
    const key = 'village-landscape';
    if (this.textures.exists(key)) this.textures.remove(key);
    const texture = this.textures.createCanvas(key, (worldW + 2*margin)/2, (worldH + 2*margin)/2);
    if (texture) {
      paintLandscape(texture.getContext(), map).forEach(tree => this.plantTree(tree));
      texture.refresh();
      texture.setFilter(Phaser.Textures.FilterMode.NEAREST);
      this.mapLayer.add(this.add.image(-margin, -margin, key).setOrigin(0).setScale(2));
    }
    this.syncClearings(map, false);

    for (let y = 0; y < map.height; y++) {
      for (let x = 0; x < map.width; x++) {
        if (map.tiles[y][x] !== 'water' || (x+y) % 3 !== 0) continue;
        const ripple = this.add.image((x+.5)*TILE_SIZE, (y+.5)*TILE_SIZE, 'tile-water-0');
        this.mapLayer.add(ripple);
        this.waterTiles.push(ripple);
      }
    }

    // Buildings, fountain, lampposts and zone labels
    map.zones.forEach((zone) => {
      const cx = (zone.x + zone.width / 2) * TILE_SIZE;
      const cy = (zone.y + zone.height / 2) * TILE_SIZE;

      if (!['plaza', 'food_source', 'resource_source'].includes(zone.zone_type)) {
        const bKey = ensureZoneBuildingTexture(this, zone);
        this.standingProps.push(this.add.image(cx, cy - 5, bKey).setScale(1.09)
          .setDepth(groundDepth((zone.y + zone.height) * TILE_SIZE)));

        const glow = this.add
          .image(cx, cy + 14, 'prop-glow')
          .setScale(zone.zone_type === 'work_zone' ? 1.45 : 1.05)
          .setBlendMode(Phaser.BlendModes.ADD)
          .setAlpha(0)
          .setDepth(92);
        this.glowSprites.push(glow);
      }

      if (zone.zone_type === 'plaza') {
        this.standingProps.push(this.add.image(cx, cy, 'prop-fountain').setDepth(groundDepth(cy + 12)));

        // 4 corner wrought-iron lampposts with warm night glow
        const inset = 10;
        const corners = [
          [zone.x * TILE_SIZE + inset, zone.y * TILE_SIZE + inset],
          [(zone.x + zone.width) * TILE_SIZE - inset, zone.y * TILE_SIZE + inset],
          [zone.x * TILE_SIZE + inset, (zone.y + zone.height) * TILE_SIZE - inset],
          [(zone.x + zone.width) * TILE_SIZE - inset, (zone.y + zone.height) * TILE_SIZE - inset],
        ];
        corners.forEach(([lx, ly]) => {
          this.standingProps.push(this.add.image(lx, ly - 6, 'prop-lamp').setDepth(groundDepth(ly + 8)));
          const glow = this.add
            .image(lx, ly - 10, 'prop-glow')
            .setScale(0.95)
            .setBlendMode(Phaser.BlendModes.ADD)
            .setAlpha(0)
            .setDepth(92);
          this.glowSprites.push(glow);
        });
      }

      // Crisp zone nameplate above the zone
      const labelY = zone.y * TILE_SIZE - 19;
      const label = this.createCrispText(cx, Math.max(10, labelY), zone.name, {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '14px',
        fontStyle: 'bold',
        color: '#f5efe4',
        backgroundColor: 'rgba(14, 19, 25, 0.72)',
        padding: { x: 6, y: 2 },
      })
        .setOrigin(0.5, 0.5)
        .setDepth(60);
      this.zoneLabels.push(label.setVisible(this.showLabels));
      this.buildingLayer?.add(label);
    });

    // Resource node amount badges
    map.resource_nodes.forEach((node) => {
      const nx = node.position.x * TILE_SIZE + TILE_SIZE - 2;
      const ny = node.position.y * TILE_SIZE + 4;
      const badge = this.createCrispText(nx, ny, `${node.amount}`, {
        fontFamily: 'ui-monospace, monospace',
        fontSize: '11px',
        fontStyle: 'bold',
        color: '#fef3c7',
        backgroundColor: 'rgba(20, 26, 34, 0.84)',
        padding: { x: 4, y: 1 },
      })
        .setOrigin(1, 0)
        .setDepth(65);
      this.buildingLayer?.add(badge.setVisible(this.showLabels));
      this.resourceBadges.set(node.id, badge);
    });
  }

  private upsertVillager(villager: Villager, index: number): void {
    const { x, y } = villager.position;
    const targetX = (x + .5) * TILE_SIZE;
    // Interior tiles are mapped to the façade, where people fade out as they go
    // in; only their name stays. The server coordinates are kept intact.
    const building = this.latestState?.world_map.zones.find(z =>
      x >= z.x && x < z.x + z.width && y >= z.y && y < z.y + z.height &&
      !['plaza', 'food_source', 'resource_source'].includes(z.zone_type)
    );
    const targetY = building
      ? (building.y + building.height) * TILE_SIZE - 4 - (building.y + building.height - 1 - y) * 13
      : (y + .5) * TILE_SIZE;

    let vis = this.villagerVisuals.get(villager.id);
    if (!vis) {
      const frameKeys = ensureVillagerTextures(this, villager.id, index, villager.appearance);

      const container = this.add.container(targetX, targetY).setDepth(groundDepth(targetY));
      const overlay = this.add.container(targetX, targetY).setDepth(100 + targetY);
      const selectRing = this.add
        .image(0, 6, 'prop-select')
        .setVisible(villager.id === this.selectedVillagerId);

      const sprite = this.add.image(0, -6, frameKeys[0]).setScale(SPRITE_SCALE).setAlpha(building ? 0 : 1);
      const weapon = this.add.image(9, -1, 'prop-weapon').setVisible(false);
      const healthBar = this.add.graphics().setPosition(0, -24);

      const nameText = this.createCrispText(0, 13, villager.name.split(' ')[0], {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '13px',
        fontStyle: 'bold',
        color: '#ffffff',
        stroke: '#273036',
        strokeThickness: 4,
      }).setOrigin(0.5, 0);

      const badge = this.createCrispText(0, -36, '', {
        fontFamily: 'ui-monospace, monospace',
        fontSize: '15px',
        fontStyle: 'bold',
        color: '#2c3e50',
        backgroundColor: '#fffdf7',
        padding: { x: 4, y: 2 },
      }).setOrigin(0.5, 0.5).setVisible(false);

      const activityText = this.createCrispText(0, -34, '', {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '10px',
        fontStyle: 'bold',
        color: '#fde68a',
        backgroundColor: 'rgba(14, 19, 25, 0.78)',
        padding: { x: 4, y: 1 },
      })
        .setOrigin(0.5, 0.5)
        .setVisible(false);

      const speechBg = this.add.graphics();
      const speechText = this.createCrispText(0, 0, '', {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '13px',
        fontStyle: '500',
        color: '#17202a',
        wordWrap: { width: 162 },
        align: 'center',
      }).setOrigin(0.5, 0.5);

      const speechContainer = this.add
        .container(0, -38, [speechBg, speechText])
        .setVisible(false)
        .setDepth(350);

      container.add([selectRing, sprite, weapon]);
      overlay.add([healthBar, nameText, badge, activityText, speechContainer]);

      vis = {
        container,
        overlay,
        sprite,
        weapon,
        armed: false,
        recovering: villager.recovering_until_tick != null,
        healthBar,
        health: villager.health ?? 100,
        healthRatio: 1,
        hurtMs: 0,
        selectRing,
        nameText,
        activityText,
        badge,
        onTheWay: false,
        speechContainer,
        speechBg,
        speechText,
        frameKeys,
        targetX,
        targetY,
        walkSpeed: 0,
        indoors: !!building,
        lastSpeechShown: (villager.last_speech ?? '').trim(),
        speechStartedAt: 0,
        speechExpiresAt: 0,
        bubbleWidth: 0,
        bubbleHeight: 0,
      };
      this.villagerVisuals.set(villager.id, vis);
    }

    // El número sale donde estaba: quien cae aparece ya en su casa.
    const health = villager.health ?? 100;
    this.takeHit(villager.id, vis, health, vis.container.y - 30);
    this.retarget(vis, targetX, targetY);
    const recovering = villager.recovering_until_tick != null;
    if (recovering && !vis.recovering) vis.container.setPosition(targetX, targetY);
    vis.recovering = recovering;
    this.drawHealthBar(vis, health / 100);
    vis.indoors = !!building;
    vis.selectRing.setVisible(villager.id === this.selectedVillagerId);

    // Compact activity badge (only when busy with non-walk/wait action)
    const actionType = villager.current_action?.action;
    vis.armed = (actionType === 'attack' || actionType === 'hunt') && (villager.inventory.weapons ?? 0) > 0;
    const activityLabel = recovering
      ? 'Recuperándose'
      : villager.active_conversation_with && !actionType
      ? 'Conversando'
      : villager.pending_decision
      ? 'Pensando...'
      : actionType && actionType !== 'walk' && actionType !== 'wait'
      ? ACTION_LABELS[actionType]?.label ?? ''
      : '';
    this.setCrispTextContent(vis.activityText, activityLabel);
    // Comer y dormir se ven sobre la cabeza (o el tejado) de cualquiera, no solo del elegido
    this.setCrispTextContent(vis.badge, actionType === 'eat' ? '🍗' : actionType === 'sleep' ? 'Zzz' : villager.mania ? '🌀' : '');
    // Estas acciones se hacen andando; las demás se anuncian al llegar
    vis.onTheWay = !!villager.current_action?.path?.length
      && !['walk', 'follow', 'attack', 'hunt', 'demolish'].includes(actionType ?? '');

    // Speech bubble registration (visibility is curated in update() to prevent overlap)
    const speech = (villager.current_action?.speech || villager.last_speech || '').trim();
    if (speech && speech !== vis.lastSpeechShown) {
      vis.lastSpeechShown = speech;
      vis.speechStartedAt = this.time.now;
      vis.speechExpiresAt = this.time.now + 5500;
      const clipped = speech.length > 68 ? `${speech.slice(0, 65)}…` : speech;
      this.setCrispTextContent(vis.speechText, clipped);
      const bw = Math.max(48, Math.ceil(vis.speechText.width) + 16);
      const bh = Math.max(22, Math.ceil(vis.speechText.height) + 10);
      vis.bubbleWidth = bw;
      vis.bubbleHeight = bh;

      vis.speechBg.clear();
      // Subtle drop shadow
      vis.speechBg.fillStyle(0x000000, 0.22);
      vis.speechBg.fillRoundedRect(-bw / 2 + 2, -bh / 2 + 2, bw, bh, 7);
      // Bubble body
      vis.speechBg.fillStyle(0xfffdf7, 0.96);
      vis.speechBg.lineStyle(1.5, 0x2c3e50, 0.85);
      vis.speechBg.fillRoundedRect(-bw / 2, -bh / 2, bw, bh, 7);
      vis.speechBg.strokeRoundedRect(-bw / 2, -bh / 2, bw, bh, 7);
      // Small downward speech pointer
      vis.speechBg.fillStyle(0xfffdf7, 0.96);
      vis.speechBg.fillTriangle(-4, bh / 2 - 1, 4, bh / 2 - 1, 0, bh / 2 + 5);

      vis.speechContainer.setPosition(0, -33 - bh / 2);
    }
  }

  /**
   * Shows at most MAX_VISIBLE_SPEECH_BUBBLES non-overlapping speech bubbles,
   * prioritizing the selected villager first and then the most recent speakers.
   */
  private updateSpeechBubbleVisibility(now: number): void {
    const candidates: { id: string; vis: VillagerVisual; priority: number }[] = [];

    this.villagerVisuals.forEach((vis, id) => {
      if (vis.lastSpeechShown && now <= vis.speechExpiresAt && vis.bubbleWidth > 0) {
        const isSelected = id === this.selectedVillagerId;
        candidates.push({
          id,
          vis,
          priority: isSelected ? Number.MAX_SAFE_INTEGER : vis.speechStartedAt,
        });
      } else {
        vis.speechContainer.setVisible(false);
      }
    });

    candidates.sort((a, b) => b.priority - a.priority);

    const acceptedRects: { x1: number; y1: number; x2: number; y2: number }[] = [];

    for (const c of candidates) {
      if (acceptedRects.length >= MAX_VISIBLE_SPEECH_BUBBLES) {
        c.vis.speechContainer.setVisible(false);
        continue;
      }
      const cx = c.vis.container.x;
      const cy = c.vis.container.y + c.vis.speechContainer.y;
      const view = this.cameras.main.worldView;
      const offScreen = cx < view.left || cx > view.right || cy < view.top || cy > view.bottom;
      if (offScreen) {
        c.vis.speechContainer.setVisible(false);
        continue;
      }
      const pad = 10;
      const rect = {
        x1: cx - c.vis.bubbleWidth / 2 - pad,
        y1: cy - c.vis.bubbleHeight / 2 - pad,
        x2: cx + c.vis.bubbleWidth / 2 + pad,
        y2: cy + c.vis.bubbleHeight / 2 + pad,
      };

      const overlaps = acceptedRects.some(
        (r) => !(rect.x2 < r.x1 || rect.x1 > r.x2 || rect.y2 < r.y1 || rect.y1 > r.y2)
      );

      if (overlaps) {
        c.vis.speechContainer.setVisible(false);
      } else {
        acceptedRects.push(rect);
        c.vis.speechContainer.setVisible(true);
        // Keep the bubble above its neighbours' names
        c.vis.overlay.setDepth(2000 + c.vis.container.y);
      }
    }
  }

  // Reserve space for bodies and conversations before placing short names.
  private updateNameplates(): void {
    const villagers = [...this.villagerVisuals.entries()];
    const occupied: Phaser.Geom.Rectangle[] = [];
    const zoom = this.cameras.main.zoom;
    const scale = Phaser.Math.Clamp(1 / zoom, .72, 1.32);
    villagers.forEach(([, v]) => {
      const { x, y } = v.container;
      if (!v.indoors) occupied.push(new Phaser.Geom.Rectangle(x-12, y-25, 24, 36));
      if (v.speechContainer.visible) {
        occupied.push(new Phaser.Geom.Rectangle(x-v.bubbleWidth/2, y-33-v.bubbleHeight, v.bubbleWidth, v.bubbleHeight));
      }
    });
    villagers.sort(([a], [b]) => Number(b === this.selectedVillagerId) - Number(a === this.selectedVillagerId));
    for (const [id, v] of villagers) {
      const chosen = id === this.selectedVillagerId || id === this.hoveredVillagerId;
      const { x, y } = v.container;
      const name = v.nameText.setScale(scale);
      const color = chosen ? '#ffd36e' : '#ffffff';
      if (name.style.color !== color) name.setColor(color);
      const rect = new Phaser.Geom.Rectangle(x - name.displayWidth/2, y+13, name.displayWidth, name.displayHeight);
      const clash = occupied.some(other => Phaser.Geom.Intersects.RectangleToRectangle(rect, other));
      name.setVisible(chosen || (zoom >= .68 && !clash));
      if (name.visible) occupied.push(rect);
      const arrived = !v.onTheWay && Math.hypot(v.targetX - x, v.targetY - y) <= .6;
      v.activityText.setVisible(chosen && arrived && !!v.activityText.text && !v.speechContainer.visible);
      v.badge.setScale(scale).setVisible((arrived || v.badge.text === '🌀') && !!v.badge.text && !v.activityText.visible && !v.speechContainer.visible);
    }
  }

  update(_time: number, delta: number): void {
    const dt = Math.min(delta, 100);

    // Gentle water shimmer
    this.waterTimer += dt;
    if (this.waterTimer >= 650) {
      this.waterTimer = 0;
      this.waterFrame = this.waterFrame === 0 ? 1 : 0;
      const key = `tile-water-${this.waterFrame}`;
      for (let i = 0; i < this.waterTiles.length; i += 1) {
        this.waterTiles[i].setTexture(key);
      }
    }

    // Walk / idle animation tick
    this.animTimer += dt;
    if (this.animTimer >= 135) {
      this.animTimer = 0;
      this.animFrame = (this.animFrame + 1) % 2;
    }

    // Walk at a steady pace toward the authoritative server tile
    const now = this.time.now;

    this.villagerVisuals.forEach((vis) => {
      const dist = Math.hypot(vis.targetX - vis.container.x, vis.targetY - vis.container.y);
      const moving = this.stepMover(vis, delta);

      // Slight idle movement keeps figures legible against busy scenery.
      vis.sprite.y = !moving && !this.latestState?.clock.paused
        ? -6 + Math.round(Math.sin(now * .003 + vis.targetX) * .6) : -6;
      const entered = vis.indoors && dist < TILE_SIZE / 2;
      vis.sprite.setAlpha(Phaser.Math.Clamp(vis.sprite.alpha + (entered ? -dt : dt) / 220, 0, 1));
      const outside = vis.sprite.alpha > .5;
      vis.healthBar.setVisible(outside);
      const side = vis.sprite.flipX ? -1 : 1;
      vis.weapon.setVisible(vis.armed && outside)
        .setPosition(vis.sprite.x + 10 * side, vis.sprite.y + 4)
        .setAngle(35 * side);
    });

    this.updateAnimals(delta, dt);
    this.updateDamageNumbers(dt);
    this.revealBehindTrees(dt);
    this.updateSpeechBubbleVisibility(now);
    this.updateNameplates();
    this.drawRelationshipGraph();

    // Follow selected villager if enabled
    if (this.followSelected && this.selectedVillagerId) {
      const vis = this.villagerVisuals.get(this.selectedVillagerId);
      if (vis) {
        const cam = this.cameras.main;
        const targetScrollX = vis.container.x - cam.width / 2;
        const targetScrollY = vis.container.y - cam.height / 2;
        cam.scrollX += (targetScrollX - cam.scrollX) * 0.08;
        cam.scrollY += (targetScrollY - cam.scrollY) * 0.08;
      }
    }

    this.updateLighting(dt);

    this.updateWeatherEffects(dt);
  }

  private updateWeatherEffects(dt: number): void {
    if (!this.weatherGfx) return;
    this.weatherGfx.clear();

    const cam = this.cameras.main;
    const w = cam.width || 1280;
    const h = cam.height || 800;
    // Keep precipitation in screen coordinates at all zoom levels.
    this.weatherGfx.setScale(1 / cam.zoom)
      .setPosition(w * (1 - 1 / cam.zoom) / 2, h * (1 - 1 / cam.zoom) / 2);
    const isStorm = this.currentWeather === 'storm';
    const isRain = this.currentWeather === 'rain';
    const isWinterSnow =
      this.currentSeason === 'winter' &&
      (this.currentWeather === 'cloudy' || this.currentWeather === 'rain');

    if (!isStorm && !isRain && !isWinterSnow) return;

    const sec = dt / 1000;
    const activeCount = isStorm ? this.rainDrops.length : Math.floor(this.rainDrops.length * 0.6);

    if (isWinterSnow && !isStorm) {
      this.weatherGfx.fillStyle(0xf0f9ff, 0.72);
      for (let i = 0; i < activeCount; i += 1) {
        const d = this.rainDrops[i];
        d.y += d.speed * 0.18 * sec;
        d.x += Math.sin(d.y * 0.02 + i) * 18 * sec;
        if (d.y > h) {
          d.y = -6;
          d.x = Math.random() * w;
        }
        if (d.x < 0) d.x += w;
        if (d.x > w) d.x -= w;
        this.weatherGfx.fillCircle(d.x, d.y, 1.8);
      }
      return;
    }

    // Rain / Storm streaks
    const windX = isStorm ? -120 : -50;
    this.weatherGfx.lineStyle(isStorm ? 1.5 : 1.1, 0xbbe1fa, isStorm ? 0.52 : 0.36);
    this.weatherGfx.beginPath();
    for (let i = 0; i < activeCount; i += 1) {
      const d = this.rainDrops[i];
      const spd = isStorm ? d.speed * 1.45 : d.speed;
      d.y += spd * sec;
      d.x += windX * sec;
      if (d.y > h + 16) {
        d.y = -12;
        d.x = Math.random() * (w + 120);
      }
      if (d.x < -20) d.x += w + 40;
      const dx = isStorm ? -4 : -2;
      this.weatherGfx.moveTo(d.x, d.y);
      this.weatherGfx.lineTo(d.x + dx, d.y + d.len);
    }
    this.weatherGfx.strokePath();

    // Occasional subtle lightning flash during storm
    if (isStorm) {
      if (this.lightningAlpha <= 0.01 && Math.random() < 0.0025) {
        this.lightningAlpha = 0.28;
      }
      if (this.lightningAlpha > 0.005) {
        this.weatherGfx.fillStyle(0xeef6ff, this.lightningAlpha);
        this.weatherGfx.fillRect(0, 0, w, h);
        this.lightningAlpha *= 0.86;
      }
    }
  }

  private drawRelationshipGraph(): void {
    if (!this.relationshipGfx) return;
    this.relationshipGfx.clear();
    if (!this.showRelationships) return;

    const partners = new Map<string, [string, string]>();
    for (const v of this.latestState?.villagers ?? []) {
      if (!v.partner_id) continue;
      const pair: [string, string] = v.id < v.partner_id ? [v.id, v.partner_id] : [v.partner_id, v.id];
      partners.set(pair.join('|'), pair);
    }

    // Deduplicate undirected pairs and average affinity
    const pairs = new Map<string, { a: string; b: string; affinity: number; count: number }>();
    for (const rel of this.relationships) {
      if (rel.interactions_count === 0 && Math.abs(rel.affinity) < 5) continue;
      const [a, b] =
        rel.villager_id < rel.target_id
          ? [rel.villager_id, rel.target_id]
          : [rel.target_id, rel.villager_id];
      const key = `${a}|${b}`;
      const existing = pairs.get(key);
      if (existing) {
        existing.affinity = (existing.affinity + rel.affinity) / 2;
        existing.count = Math.max(existing.count, rel.interactions_count);
      } else {
        pairs.set(key, { a, b, affinity: rel.affinity, count: rel.interactions_count });
      }
    }

    pairs.forEach(({ a, b, affinity }, key) => {
      if (partners.has(key)) return;
      const visA = this.villagerVisuals.get(a);
      const visB = this.villagerVisuals.get(b);
      if (!visA || !visB) return;

      const involvesSelected =
        this.selectedVillagerId !== null &&
        (a === this.selectedVillagerId || b === this.selectedVillagerId);
      const dimmed = this.selectedVillagerId !== null && !involvesSelected;

      const intensity = Math.min(1, Math.abs(affinity) / 60);
      let color = 0x94a3b8;
      if (affinity >= 8) {
        color = affinity >= 35 ? 0x4ade80 : 0x58c07a;
      } else if (affinity <= -8) {
        color = affinity <= -35 ? 0xf87171 : 0xf0b24b;
      }

      const width = (involvesSelected ? 2.4 : 1.4) + intensity * 2.2;
      const alpha = dimmed ? 0.16 : involvesSelected ? 0.92 : 0.48 + intensity * 0.34;

      this.relationshipGfx!.lineStyle(width, color, alpha);
      this.relationshipGfx!.beginPath();
      this.relationshipGfx!.moveTo(visA.container.x, visA.container.y - 2);
      this.relationshipGfx!.lineTo(visB.container.x, visB.container.y - 2);
      this.relationshipGfx!.strokePath();
    });

    partners.forEach(([a, b]) => this.drawPartnerLink(a, b));
  }

  /** Doble trazo y un corazón en medio: la pareja se distingue sin depender del color. */
  private drawPartnerLink(a: string, b: string): void {
    const gfx = this.relationshipGfx!;
    const visA = this.villagerVisuals.get(a);
    const visB = this.villagerVisuals.get(b);
    if (!visA || !visB) return;
    const selected = this.selectedVillagerId;
    const alpha = selected && selected !== a && selected !== b ? .22 : .95;
    const { x: ax, y: ay } = visA.container;
    const { x: bx, y: by } = visB.container;
    gfx.lineStyle(6, 0xff7ab6, alpha).lineBetween(ax, ay - 2, bx, by - 2);
    gfx.lineStyle(2, 0x3b1a30, alpha).lineBetween(ax, ay - 2, bx, by - 2);
    const x = (ax + bx) / 2;
    const y = (ay + by) / 2 - 2;
    gfx.fillStyle(0x3b1a30, alpha).fillCircle(x, y, 9);
    gfx.fillStyle(0xff9ac8, alpha)
      .fillCircle(x - 2.6, y - 1.5, 3.2)
      .fillCircle(x + 2.6, y - 1.5, 3.2)
      .fillTriangle(x - 5.6, y - .4, x + 5.6, y - .4, x, y + 5.6);
  }
}

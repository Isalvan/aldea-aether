import Phaser from 'phaser';
import { FOREST_MARGIN, paintLandscape } from './landscape';
import {
  ACTION_LABELS,
  type ConstructionProject,
  type DayPhase,
  type Relationship,
  type SeasonType,
  type Villager,
  type WeatherType,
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

interface VillagerVisual {
  container: Phaser.GameObjects.Container;
  sprite: Phaser.GameObjects.Image;
  selectRing: Phaser.GameObjects.Image;
  nameText: Phaser.GameObjects.Text;
  activityText: Phaser.GameObjects.Text;
  speechContainer: Phaser.GameObjects.Container;
  speechBg: Phaser.GameObjects.Graphics;
  speechText: Phaser.GameObjects.Text;
  frameKeys: string[];
  targetX: number;
  targetY: number;
  lastSpeechShown: string;
  speechStartedAt: number;
  speechExpiresAt: number;
  bubbleWidth: number;
  bubbleHeight: number;
}

interface DayNightStyle {
  color: number;
  alpha: number;
  glowAlpha: number;
}

const DAY_NIGHT_STYLES: Record<DayPhase, DayNightStyle> = {
  dawn: { color: 0xf4a261, alpha: 0.14, glowAlpha: 0.32 },
  morning: { color: 0xffffff, alpha: 0.0, glowAlpha: 0.0 },
  afternoon: { color: 0xffe8b6, alpha: 0.04, glowAlpha: 0.0 },
  evening: { color: 0xd96b27, alpha: 0.22, glowAlpha: 0.65 },
  night: { color: 0x101c3a, alpha: 0.44, glowAlpha: 0.92 },
};

const MAX_VISIBLE_SPEECH_BUBBLES = 2;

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
  private resourceBadges = new Map<string, Phaser.GameObjects.Text>();
  private villagerVisuals = new Map<string, VillagerVisual>();

  private lightingOverlay: Phaser.GameObjects.Rectangle | null = null;
  private weatherGfx: Phaser.GameObjects.Graphics | null = null;
  private currentWeather: WeatherType = 'sunny';
  private currentSeason: SeasonType = 'spring';
  private rainDrops: { x: number; y: number; speed: number; len: number }[] = [];
  private lightningAlpha = 0;
  private currentTintColor = 0xffffff;
  private currentTintAlpha = 0;
  private targetTintColor = 0xffffff;
  private targetTintAlpha = 0;
  private targetGlowAlpha = 0;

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
  private hoveredVillagerId: string | null = null;

  constructor(callbacks: VillageSceneCallbacks) {
    super('VillageScene');
    this.callbacks = callbacks;
  }

  create(): void {
    generateWorldTextures(this);
    this.cameras.main.setBackgroundColor('#162620');
    this.cameras.main.setRoundPixels(false);

    this.mapLayer = this.add.container(0, 0).setDepth(0);
    this.buildingLayer = this.add.container(0, 0).setDepth(40);
    this.constructionContainer = this.add.container(0, 0).setDepth(45);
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

  private zoomTo(value: number): void {
    const min = this.minZoom();
    this.cameras.main.setZoom(Phaser.Math.Clamp(value, min, Math.max(min, 3.2)));
  }

  public adjustZoom(delta: number): void {
    if (this.cameras?.main) this.zoomTo(this.cameras.main.zoom + delta);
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
    const fit = Math.min(cam.width / worldW, cam.height / worldH);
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

    this.input.on('gameout', () => { this.hoveredVillagerId = null; });
    this.input.on('pointerdown', (pointer: Phaser.Input.Pointer) => {
      const p1 = this.input.pointer1;
      const p2 = this.input.pointer2;
      if (p1.isDown && p2.isDown) {
        this.isDragging = false;
        this.pinchStartDist = Phaser.Math.Distance.Between(p1.x, p1.y, p2.x, p2.y);
        this.pinchStartZoom = this.cameras.main.zoom;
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
        this.zoomTo(this.pinchStartZoom * ratio);
        return;
      }

      if (!pointer.isDown && !pointer.wasTouch) {
        this.hoveredVillagerId = this.nearestVillager(pointer.worldX, pointer.worldY, 18);
        this.input.setDefaultCursor(this.hoveredVillagerId ? 'pointer' : 'grab');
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
        _pointer: Phaser.Input.Pointer,
        _gameObjects: Phaser.GameObjects.GameObject[],
        _deltaX: number,
        deltaY: number
      ) => {
        const zoomStep = deltaY > 0 ? -0.14 : 0.14;
        this.adjustZoom(zoomStep);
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

  private handleWorldClick(worldX: number, worldY: number): void {
    const closestId = this.nearestVillager(worldX, worldY, 24);
    this.setSelectedVillager(closestId);
    this.callbacks.onSelectVillager(closestId);
  }

  private applyWorldState(state: WorldState): void {
    const map = state.world_map;
    const base = `${map.seed}:${map.width}x${map.height}:`;
    const sig = base + map.zones.map(z => `${z.id}@${z.x},${z.y}`).join('|');
    if (sig !== this.mapSignature) {
      const changedWorld = !this.mapSignature.startsWith(base);
      this.rebuildMap(map);
      this.mapSignature = sig;
      if (changedWorld) this.recenterMap();
    }

    // Update resource node counters
    map.resource_nodes.forEach((node) => {
      const badge = this.resourceBadges.get(node.id);
      if (badge) {
        this.setCrispTextContent(badge, `${node.amount}`);
        badge.setAlpha(node.amount > 0 ? 0.95 : 0.45);
      }
    });

    // Update day/night + weather/season lighting target
    const phaseStyle = DAY_NIGHT_STYLES[state.clock.day_phase] ?? DAY_NIGHT_STYLES.morning;
    this.currentWeather = state.environment?.weather ?? 'sunny';
    this.currentSeason = state.environment?.season ?? 'spring';

    let tintColor = phaseStyle.color;
    let tintAlpha = phaseStyle.alpha;
    if (this.currentWeather === 'storm') {
      tintColor = 0x16243b;
      tintAlpha = Math.max(tintAlpha, 0.28);
    } else if (this.currentWeather === 'rain') {
      tintColor = 0x263f5c;
      tintAlpha = Math.max(tintAlpha, 0.16);
    } else if (this.currentWeather === 'heatwave' && state.clock.day_phase !== 'night') {
      tintColor = 0xf59e0b;
      tintAlpha = Math.max(tintAlpha, 0.11);
    } else if (this.currentSeason === 'winter' && state.clock.day_phase !== 'night') {
      tintColor = 0xcfe8ff;
      tintAlpha = Math.max(tintAlpha, 0.08);
    }

    this.targetTintColor = tintColor;
    this.targetTintAlpha = tintAlpha;
    this.targetGlowAlpha =
      this.currentWeather === 'storm' ? Math.max(phaseStyle.glowAlpha, 0.55) : phaseStyle.glowAlpha;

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
        this.villagerVisuals.delete(id);
      }
    });

    // Active construction scaffolding
    this.syncConstructionOverlay(state.politics?.active_construction ?? null);
  }

  private syncConstructionOverlay(project: ConstructionProject | null): void {
    if (!this.constructionContainer) return;
    const active = project && !project.completed ? project : null;
    const sig = active
      ? `${active.id}:${active.x},${active.y}:${active.wood_have}/${active.wood_needed}:${active.stone_have}/${active.stone_needed}`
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
  }

  private rebuildMap(map: WorldMap): void {
    if (!this.mapLayer || !this.buildingLayer) return;
    this.mapLayer.removeAll(true);
    this.buildingLayer.removeAll(true);
    this.glowSprites.forEach((g) => g.destroy());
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
      paintLandscape(texture.getContext(), map);
      texture.refresh();
      texture.setFilter(Phaser.Textures.FilterMode.NEAREST);
      this.mapLayer.add(this.add.image(-margin, -margin, key).setOrigin(0).setScale(2));
    }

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
        const building = this.add.image(cx, cy - 5, bKey).setScale(1.09);
        this.buildingLayer?.add(building);

        const glow = this.add
          .image(cx, cy + 14, 'prop-glow')
          .setScale(zone.zone_type === 'work_zone' ? 1.45 : 1.05)
          .setBlendMode(Phaser.BlendModes.ADD)
          .setAlpha(0)
          .setDepth(92);
        this.glowSprites.push(glow);
      }

      if (zone.zone_type === 'plaza') {
        const fountain = this.add.image(cx, cy, 'prop-fountain');
        this.buildingLayer?.add(fountain);

        // 4 corner wrought-iron lampposts with warm night glow
        const inset = 10;
        const corners = [
          [zone.x * TILE_SIZE + inset, zone.y * TILE_SIZE + inset],
          [(zone.x + zone.width) * TILE_SIZE - inset, zone.y * TILE_SIZE + inset],
          [zone.x * TILE_SIZE + inset, (zone.y + zone.height) * TILE_SIZE - inset],
          [(zone.x + zone.width) * TILE_SIZE - inset, (zone.y + zone.height) * TILE_SIZE - inset],
        ];
        corners.forEach(([lx, ly]) => {
          const lamp = this.add.image(lx, ly - 6, 'prop-lamp');
          this.buildingLayer?.add(lamp);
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
    // The map also has walkable interior tiles. Render their occupants at the
    // façade, preserving row order and keeping the server coordinates intact.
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

      const container = this.add.container(targetX, targetY).setDepth(100 + targetY);
      const selectRing = this.add
        .image(0, 6, 'prop-select')
        .setVisible(villager.id === this.selectedVillagerId);

      const sprite = this.add.image(0, -6, frameKeys[0]).setScale(1.45);

      const nameText = this.createCrispText(0, 13, villager.name.split(' ')[0], {
        fontFamily: '"Nunito Sans Variable", "Segoe UI", sans-serif',
        fontSize: '13px',
        fontStyle: 'bold',
        color: '#ffffff',
        stroke: '#273036',
        strokeThickness: 4,
      }).setOrigin(0.5, 0);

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

      container.add([selectRing, sprite, nameText, activityText, speechContainer]);

      vis = {
        container,
        sprite,
        selectRing,
        nameText,
        activityText,
        speechContainer,
        speechBg,
        speechText,
        frameKeys,
        targetX,
        targetY,
        lastSpeechShown: (villager.last_speech ?? '').trim(),
        speechStartedAt: 0,
        speechExpiresAt: 0,
        bubbleWidth: 0,
        bubbleHeight: 0,
      };
      this.villagerVisuals.set(villager.id, vis);
    }

    vis.targetX = targetX;
    vis.targetY = targetY;
    vis.selectRing.setVisible(villager.id === this.selectedVillagerId);

    // Compact activity badge (only when busy with non-walk/wait action)
    const actionType = villager.current_action?.action;
    const activityLabel = villager.active_conversation_with && !actionType
      ? 'Conversando'
      : villager.pending_decision
      ? 'Pensando...'
      : actionType && actionType !== 'walk' && actionType !== 'wait'
      ? ACTION_LABELS[actionType]?.label ?? ''
      : '';
    this.setCrispTextContent(vis.activityText, activityLabel);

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
        // Lift speaking villager container slightly so its bubble renders cleanly above neighbors
        c.vis.container.setDepth(320 + Math.round(c.vis.container.y));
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
      occupied.push(new Phaser.Geom.Rectangle(x-12, y-25, 24, 36));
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
      v.activityText.setVisible(chosen && !!v.activityText.text && !v.speechContainer.visible);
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

    // Interpolate villagers smoothly toward authoritative server tile position
    const lerpFactor = Math.min(1, dt * 0.012);
    const now = this.time.now;

    this.villagerVisuals.forEach((vis) => {
      const dx = vis.targetX - vis.container.x;
      const dy = vis.targetY - vis.container.y;
      const dist = Math.hypot(dx, dy);

      if (dist > 0.6) {
        vis.container.x += dx * lerpFactor;
        vis.container.y += dy * lerpFactor;
        const walkFrame = this.animFrame === 0 ? 1 : 2;
        vis.sprite.setTexture(vis.frameKeys[walkFrame]);
        if (Math.abs(dx) > 1) {
          vis.sprite.setFlipX(dx < 0);
        }
      } else {
        vis.container.x = vis.targetX;
        vis.container.y = vis.targetY;
        vis.sprite.setTexture(vis.frameKeys[0]);
      }

      // Slight idle movement keeps figures legible against busy scenery.
      const moving = dist > 0.6;
      vis.sprite.y = !moving && !this.latestState?.clock.paused
        ? -6 + Math.round(Math.sin(now * .003 + vis.targetX) * .6) : -6;
      vis.container.setDepth(100 + Math.round(vis.container.y));
    });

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

    // Smooth day/night lighting tint & warm lantern glow
    if (this.lightingOverlay) {
      this.currentTintAlpha += (this.targetTintAlpha - this.currentTintAlpha) * 0.04;
      if (this.currentTintColor !== this.targetTintColor) {
        this.currentTintColor = this.targetTintColor;
      }
      this.lightingOverlay.setFillStyle(this.currentTintColor, this.currentTintAlpha);
      this.lightingOverlay.setPosition(
        this.cameras.main.width / 2,
        this.cameras.main.height / 2
      );
    }

    for (let i = 0; i < this.glowSprites.length; i += 1) {
      const g = this.glowSprites[i];
      const nextA = g.alpha + (this.targetGlowAlpha - g.alpha) * 0.04;
      g.setAlpha(nextA);
    }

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
    if (!this.showRelationships || this.relationships.length === 0) return;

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

    pairs.forEach(({ a, b, affinity }) => {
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
  }
}

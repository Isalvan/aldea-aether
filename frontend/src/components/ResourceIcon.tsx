import { Croissant, FlaskRound, Hammer, Swords, Wrench } from 'lucide-react';

import type { ResourceType } from '../types/world';

const shapes: Partial<Record<ResourceType, [string, string][]>> = {
  food: [
    ['#744132', 'M7 1h2v5H7z'],
    ['#99db56', 'M9 2h2V1h3v2h-2v1H9z'],
    ['#bd3548', 'M2 6h2V5h3v1h3V5h3v1h1v6h-1v2h-2v1H5v-1H3v-2H2z'],
    ['#fa5149', 'M2 7h1V6h4v1h3V6h3v5h-2v2H5v-1H3v-2H2z'],
    ['#ffaca0', 'M4 7h2v1H5v2H4z'],
  ],
  wood: [
    ['#713f31','M1 9h2V7h2V5h2V3h2V1h4v1h2v2h1v4h-2v2h-2v2h-2v2H8v1H3v-1H1z'],
    ['#b86839','M3 8l7-7h2l3 3v3l-7 7z'],
    ['#efaa56','M3 8l7-7h2L5 8zm4 2 7-7v2l-6 6z'],
    ['#86482e','M2 8h5v1h2v6H2z'],
    ['#ffd082','M2 9h4v1h1v4H3v-1H2z'],
    ['#b76734','M3 10h2v1h1v2H4v-1H3z'],
  ],
  stone: [
    ['#586681','M1 9h2V6h2V4h2V2h5v2h2v4h1v5h-3v1H4v-1H1z'],
    ['#94a6bf','M1 9h2V6h2V4h2V2h4v3h2v4h-2v3H3v-1H1z'],
    ['#d3dbea','M3 8h1V6h1V4h2V2h4v2H9v2H7v2H5v2H3z'],
    ['#78869f','M9 10h2V7h2v5H8z'],
  ],
  herbs: [
    ['#398461','M7 15V9H4V8H2V6H1V3h4v1h2v2h1v2h1V4h1V2h2V1h3v5h-1v2h-2v1H9v3h2v-1h3v2h-2v1H9v1z'],
    ['#84d85a','M1 3h4v1h2v3H4V6H2V5H1zm8 4V4h1V2h2V1h3v3h-2v1h-2v2zm-2 7H4v-1H2v-2h3v1h2z'],
    ['#d0ed76','M10 5V3h2V2h2v1h-2v2zM2 3h2v1h1v1H2z'],
  ],
  craft: [
    ['#ad5835','M1 12h2v-2h2V8h2V6h3v3H9v2H7v2H5v2H1z'],
    ['#ffbe5a','M1 12h2v-2h2V8h2V6h2v2H7v2H5v2H3v2H1z'],
    ['#8192ac','M4 4h2V2h4v2h2v2h3v3h-2v2h-2V9H9V7H7V5H4z'],
    ['#e1e4eb','M4 4h2V2h4v2h2v2h-2V5H8V4zm7 4h2V6h2v1h-1v2h-3z'],
  ],
};

export function ResourceIcon({ type }: { type: ResourceType }) {
  const shape = shapes[type];
  if (!shape) {
    const tools: Partial<Record<ResourceType, typeof Hammer>> = {
      bread: Croissant, remedy: FlaskRound, tools: Wrench, weapons: Swords,
    };
    const Icon = tools[type] ?? Hammer;
    return <Icon size={17} aria-hidden />;
  }
  return (
    <svg viewBox="0 0 16 16" width="22" height="22" aria-hidden shapeRendering="crispEdges">
      {shape.map(([fill, d]) => <path key={fill} fill={fill} d={d} />)}
    </svg>
  );
}

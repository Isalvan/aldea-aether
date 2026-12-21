import { useLayoutEffect, useRef } from 'react';
import { PawPrint } from 'lucide-react';
import { SPECIES_LABELS, type Animal, type AnimalSpecies } from '../types/world';
import { animalSize, drawAnimal } from '../world/animals';

function AnimalIcon({ species }: { species: AnimalSpecies }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const { w, h } = animalSize(species);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);
    drawAnimal(ctx, species);
  }, [species, w, h]);
  return <canvas aria-hidden ref={ref} width={w} height={h} className="animal-icon" />;
}

/** Qué fauna ronda la aldea. Sin animales no ocupa sitio. */
export function FaunaCard({ animals }: { animals: Animal[] }) {
  if (animals.length === 0) return null;
  const counts = new Map<AnimalSpecies, { total: number; hunting: number }>();
  for (const animal of animals) {
    const entry = counts.get(animal.species) ?? { total: 0, hunting: 0 };
    entry.total += 1;
    if (animal.state === 'hunting') entry.hunting += 1;
    counts.set(animal.species, entry);
  }

  return (
    <section className="card fauna-card" aria-label="Fauna cerca">
      <div className="card-title">
        <span className="card-title-label"><PawPrint size={12} />Fauna cerca</span>
        <span>{animals.length}</span>
      </div>
      <ul className="fauna-list">
        {[...counts].map(([species, { total, hunting }]) => (
          <li key={species} className={`tag ${hunting ? 'refusal' : ''}`}>
            <AnimalIcon species={species} />
            <span>{SPECIES_LABELS[species] ?? species} ×{total}{hunting > 0 && ' · al acecho'}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

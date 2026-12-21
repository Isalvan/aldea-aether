// Web pública de solo mirar: `VITE_SPECTATOR=1 npm run build`. El servidor sigue siendo quien protege.
export const SPECTATOR = import.meta.env.VITE_SPECTATOR === '1';

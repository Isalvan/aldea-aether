import { fetchJson } from './client';

export interface GuideTurn {
  role: 'user' | 'guide';
  text: string;
}

export interface GuideMention {
  kind: 'villager' | 'zone';
  id: string;
  name: string;
}

export interface GuideResponse {
  answer: string;
  source: 'ollama' | 'rules_demo';
  mentions: GuideMention[];
}

export function askGuide(question: string, history: GuideTurn[]): Promise<GuideResponse> {
  return fetchJson<GuideResponse>('/api/guide', {
    method: 'POST',
    body: JSON.stringify({
      question,
      history: history.slice(-8).map(({ role, text }) => ({ role, text: text.slice(0, 1200) })),
    }),
  });
}

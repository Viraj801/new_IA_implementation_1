export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** Called when the session has ended, so the app can show the sign-in page. */
export const session = { onEnded: () => {} };

export async function api<T = void>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { 'X-VThink': '1' };
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json';
  let reply: Response;
  try {
    reply = await fetch(`/api${path}`, {
      method, headers, body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError('VThink.SI is not running. Start it with scripts\\start.ps1.', 0);
  }
  const text = await reply.text();
  let data: unknown;
  try {
    data = text ? JSON.parse(text) : undefined;
  } catch {
    data = undefined;
  }
  if (!reply.ok) {
    if (reply.status === 401 && path !== '/login') session.onEnded();
    const message = (data as { error?: string } | undefined)?.error;
    throw new ApiError(message ?? 'Something went wrong. Please try again.', reply.status);
  }
  return data as T;
}

export const messageOf = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong. Please try again.';

export interface Me {
  id: number; email: string; displayName: string; isAdmin: boolean; spaces: string[];
}
export interface Source {
  fileName: string; page?: number; sheet?: string; slide?: number; row?: number; heading?: string;
}
export interface Answer {
  answered: boolean; text: string; sources: Source[]; conflict: boolean; voice?: VoiceResult;
  understood?: string; suggestions?: string[];
}
export interface Expected { ready: boolean; questions: string[] }
export interface PreparedAnswer {
  question: string; answered: boolean; text: string; sources: Source[]; hidden: boolean; added: boolean;
}
/** Either a message to play, or why the answer could not be spoken. */
export interface VoiceResult {
  messageId?: string; seconds?: number; problem?: string; missing?: string[];
}
export interface Recording {
  recordingId: string; text: string; seconds: number; checked: boolean;
  words: { show: string; start: number; end: number }[];
}
export type MyVoice = { exists: false; consent: string } | {
  exists: true; inUse: boolean; name: string; consent: string; minutes: number; wordCount: number;
  recordings: Recording[];
};
export interface Prompts { prompts: string[]; starters: string[]; total: number; ready: number }
export interface VoiceSummary {
  voiceId: number; name: string; inUse: boolean; minutes: number; wordCount: number;
}
export interface ChatAnswer extends Answer { chat: string }
export interface ChatSummary { chat: string; title: string; timeUtc: string }
export interface HistoryItem extends Answer { timeUtc: string; question: string }
export interface Bundle {
  bundleId: string; spaceId: string; title: string; version: number;
  previousVersion: number | null; active: boolean; documents: { fileName: string }[];
  problem?: string | null; readOnly?: boolean;
}
export interface SharedSpace {
  space: string; role: 'owner' | 'publisher' | 'reader' | null;
  lastTime: string | null; problem: string | null;
  members: { key: string; name: string; role: string; me: boolean; online: boolean }[];
  models: { model: string; sha256: string; here: boolean; problem: string | null }[];
}
export interface ModelVersion {
  version: string; active: boolean; previous: boolean; finished: boolean; received: boolean;
}
export interface SharingStatus {
  on: boolean; problem: string | null; key: string; addresses: string[]; spaces: SharedSpace[];
  waiting: { id: string; space: string; name: string; role: string; number: string }[];
  joining: {
    space: string; role: string; number: string; agreed: boolean; done: boolean;
    problem: string | null;
  } | null;
}
export interface SignedHistory {
  problem: string | null; key: string;
  entries: {
    key: string; number: number; timeUtc: string; action: string; actor: string; space: string;
    title?: string; version?: number; active?: boolean; name?: string; role?: string;
    model?: string; shared?: boolean;
  }[];
}
export interface DraftSummary {
  draftId: string; spaceId: string; title: string; bundleId: string | null; files: string[];
}
export interface Draft extends Omit<DraftSummary, 'files'> {
  documents: { fileName: string; warnings: string[]; passages: { place: string; text: string }[] }[];
}
export interface Person {
  id: number; email: string; displayName: string; role: 'admin' | 'user'; isActive: boolean;
  spaces: string[];
}
export interface BackupStatus {
  settings: { folder: string | null; keep: number; automatic: boolean };
  keyReady: boolean; running: boolean; sameDisk: boolean; suggestion: string | null;
  last: { ok: boolean; timeUtc: string; error?: string } | null;
  backups: { name: string; bytes: number; timeUtc: string }[];
}

import { useCallback, useState, type ReactNode } from 'react';
import { messageOf } from './api';

export function Message({ kind, children }: { kind: 'problem' | 'done' | 'note'; children: ReactNode }) {
  return <p className={`message ${kind}`} role={kind === 'problem' ? 'alert' : 'status'}>{children}</p>;
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

/** Runs one action at a time and keeps its result message. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');
  const [done, setDone] = useState('');
  const run = useCallback(async (action: () => Promise<string | void>) => {
    setBusy(true);
    setProblem('');
    setDone('');
    try {
      setDone((await action()) ?? '');
      return true;
    } catch (error) {
      setProblem(messageOf(error));
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  const result = problem ? <Message kind="problem">{problem}</Message>
    : done ? <Message kind="done">{done}</Message> : null;
  return { busy, run, result };
}

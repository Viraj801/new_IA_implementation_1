import { useCallback, useEffect, useState } from 'react';
import { api, type Person, type SignedHistory as History } from './api';
import { Message, useAction } from './ui';

const ACTIONS: Record<string, string> = {
  create: 'Approved', import: 'Imported', rollback: 'Went back to another version of',
  delete: 'Deleted', 'history started': 'Started the history with',
};

const ROLES: Record<string, string> = {
  publisher: 'may read and publish', reader: 'may read', removed: 'removed',
};

/** Every change to approved knowledge, signed by the PC that made it. */
export function SignedHistory({ changes }: { changes: unknown }) {
  const [history, setHistory] = useState<History | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const { run, result } = useAction();

  const load = useCallback(async () => {
    const [newHistory, newPeople] = await Promise.all([
      api<History>('GET', '/admin/knowledge/history'), api<Person[]>('GET', '/admin/users')]);
    setHistory(newHistory);
    setPeople(newPeople);
  }, []);
  useEffect(() => { void run(load); }, [load, run, changes]);

  const nameOf = (actor: string) => {
    const person = people.find(item => `user:${item.id}` === actor);
    return person?.displayName ?? (actor.startsWith('user:') ? `user ${actor.slice(5)}` : actor);
  };

  return (
    <section className="card">
      <h2>Signed history</h2>
      {result}
      {history?.problem && <Message kind="problem">{history.problem} No knowledge is used until this
        is fixed. Restore a backup. The guide explains what else you can do.</Message>}
      {history && !history.problem && <>
        <p className="quiet">Each change is signed by the PC that made it and linked to the change
          before it. This PC's key starts with {history.key.slice(0, 16)}.</p>
        {history.entries.length > 0 && <details>
          <summary>Show the latest changes</summary>
          <ul className="list">
            {history.entries.map(entry => (
              <li key={entry.key + entry.space + entry.number}>
                <div>
                  {entry.action === 'member'
                    ? <span>Member <strong>{entry.name}</strong>: {ROLES[entry.role!]}</span>
                    : entry.action === 'model'
                    ? <span>{entry.shared ? 'Shared' : 'Stopped sharing'} the model{' '}
                      <strong>{entry.model}</strong></span>
                    : <span>{ACTIONS[entry.action] ?? (entry.active ? 'Turned on' : 'Turned off')}
                      {' '}<strong>{entry.title}</strong>, version {entry.version}</span>}
                  <small>{new Date(entry.timeUtc).toLocaleString()} · {entry.space} ·{' '}
                    {/* People's numbers mean something only on the PC that made them. */}
                    {entry.key === history.key ? nameOf(entry.actor) : `PC ${entry.key.slice(0, 16)}`}</small>
                </div>
              </li>
            ))}
          </ul>
        </details>}
      </>}
    </section>
  );
}

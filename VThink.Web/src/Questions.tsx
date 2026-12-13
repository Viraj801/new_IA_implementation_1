import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api, type PreparedAnswer } from './api';
import { place } from './Chat';
import { useAction } from './ui';

interface Prepared { ready: boolean; items: PreparedAnswer[] }

export function Questions({ spaces }: { spaces: string[] }) {
  const [chosen, setChosen] = useState('');
  const space = chosen || spaces[0] || '';
  const [prepared, setPrepared] = useState<Prepared | null>(null);
  const [typed, setTyped] = useState('');
  const { busy, run, result } = useAction();
  const path = `/admin/knowledge/spaces/${space}/questions`;

  const load = useCallback(async () => {
    if (space) setPrepared(await api<Prepared>('GET', path));
  }, [space, path]);

  useEffect(() => { setPrepared(null); void run(load); }, [load, run]);
  useEffect(() => {
    if (!prepared || prepared.ready) return;
    const timer = window.setTimeout(() => void run(load), 2000);
    return () => window.clearTimeout(timer);
  }, [prepared, load, run]);

  const change = (question: string, action: string) => run(async () => {
    await api('POST', path, { question, action });
    await load();
  });
  const add = async (event: FormEvent) => {
    event.preventDefault();
    if (await change(typed.trim(), 'add')) setTyped('');
  };

  return (
    <section>
      <div className="row between">
        <h1>Expected questions</h1>
        {spaces.length > 0 && <label className="inline">Knowledge space
          <select value={space} onChange={e => setChosen(e.target.value)}>
            {spaces.map(name => <option key={name}>{name}</option>)}
          </select>
        </label>}
      </div>
      <p>Made from your approved files and answered by our own model. People see the questions on the
        Ask page. Check the answers, and hide a question that is wrong or not useful.</p>
      {space && <form className="ask" onSubmit={add}>
        <input aria-label="New question" placeholder="Add a question" value={typed} maxLength={500}
          onChange={e => setTyped(e.target.value)} />
        <button className="main" disabled={busy || !typed.trim()}>Add</button>
      </form>}
      {result}
      {prepared && !prepared.ready && <p className="quiet" role="status">Preparing questions and
        answers… {prepared.items.length} ready</p>}
      {prepared?.ready && prepared.items.length === 0 && <p className="quiet">No questions could be
        made from the files in this space. You can add your own.</p>}
      <ul className="list">
        {prepared?.items.map(item => (
          <li key={item.question} className={item.hidden ? 'off' : undefined}>
            <div>
              <strong>{item.question}</strong>
              <p className="prepared">{item.text}</p>
              <small>{[...item.sources.map(place), item.added ? 'added by an administrator' : '',
                !item.answered ? 'not shown to people, because the files do not answer it' : '',
                item.hidden ? 'hidden' : ''].filter(Boolean).join(' · ')}</small>
            </div>
            <div className="actions">
              {item.added
                ? <button disabled={busy} onClick={() => change(item.question, 'remove')}>Remove</button>
                : <button disabled={busy} onClick={() => change(item.question, item.hidden ? 'show' : 'hide')}>
                  {item.hidden ? 'Show' : 'Hide'}</button>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

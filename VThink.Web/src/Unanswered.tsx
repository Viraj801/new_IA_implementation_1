import { useCallback, useEffect, useState } from 'react';
import { api } from './api';
import { AnswerForm } from './TeachMe';
import { useAction } from './ui';

interface Item { timeUtc: string; question: string; reason: string }
interface Suggestion { id: string; timeUtc: string; question: string; text: string }
type Send = (action: 'teach' | 'dismiss', body: object, done: string) => Promise<boolean>;

export function Unanswered({ spaces }: { spaces: string[] }) {
  const [chosen, setChosen] = useState('');
  const space = chosen || spaces[0] || '';
  const [items, setItems] = useState<Item[] | null>(null);
  const [waiting, setWaiting] = useState<Suggestion[]>([]);
  const { busy, run, result } = useAction();
  const path = `/admin/knowledge/spaces/${space}`;

  const load = useCallback(async () => {
    if (!space) return;
    setWaiting(await api<Suggestion[]>('GET', `${path}/suggestions`));
    setItems(await api<Item[]>('GET', `${path}/unanswered`));
  }, [space, path]);
  useEffect(() => { setItems(null); setWaiting([]); void run(load); }, [load, run]);

  const send: Send = (action, body, done) => run(async () => {
    await api('POST', `${path}/${action}`, body);
    await load();
    return done;
  });

  return (
    <section>
      <div className="row between">
        <h1>Unanswered questions</h1>
        {spaces.length > 0 && <label className="inline">Knowledge space
          <select value={space} disabled={busy} onChange={e => setChosen(e.target.value)}>
            {spaces.map(name => <option key={name}>{name}</option>)}
          </select>
        </label>}
      </div>
      {result}
      {waiting.length > 0 && <>
        <h2>Answers written by people</h2>
        <p>These are not used yet. Check and correct each one before you approve it.</p>
        <ul className="list">
          {waiting.map(({ id, question, text }) => (
            <li key={id}>
              <AnswerForm question={question} text={text} busy={busy} save="Approve and use" other="Reject"
                onSave={(asked, answer) =>
                  send('teach', { question: asked, text: answer, suggestion: id }, 'Approved. It is used from now on.')}
                onOther={() => send('dismiss', { question, suggestion: id }, 'Rejected.')} />
            </li>
          ))}
        </ul>
        <h2>Questions without an answer</h2>
      </>}
      <p>Write the answer here, or teach a file that contains it. Names are not shown.</p>
      {items?.length === 0 && <p className="quiet">No unanswered questions in this space.</p>}
      <ul className="list">
        {items?.map(item => <Open key={item.timeUtc + item.question} item={item} busy={busy} send={send} />)}
      </ul>
    </section>
  );
}

function Open({ item, busy, send }: { item: Item; busy: boolean; send: Send }) {
  const [open, setOpen] = useState(false);
  if (open) return (
    <li><AnswerForm question={item.question} busy={busy} save="Teach" other="Cancel"
      onSave={(question, text) => send('teach', { question, text, asked: item.question }, 'Taught.')}
      onOther={() => setOpen(false)} /></li>
  );
  return (
    <li>
      <div><strong>{item.question}</strong>
        <small>{new Date(item.timeUtc).toLocaleString()} · {item.reason}</small></div>
      <div className="actions">
        <button disabled={busy} onClick={() => setOpen(true)}>Teach</button>
        <button disabled={busy} onClick={() => send('dismiss', { question: item.question }, 'Removed.')}>
          Remove</button>
      </div>
    </li>
  );
}

import { useEffect, useState } from 'react';
import { api } from './api';
import { useAction } from './ui';

interface Item { timeUtc: string; question: string; reason: string }

export function Unanswered({ spaces }: { spaces: string[] }) {
  const [chosen, setChosen] = useState('');
  const space = chosen || spaces[0] || '';
  const [items, setItems] = useState<Item[] | null>(null);
  const { run, result } = useAction();

  useEffect(() => {
    setItems(null);
    if (space) void run(async () =>
      setItems(await api<Item[]>('GET', `/admin/knowledge/spaces/${space}/unanswered`)));
  }, [space, run]);

  return (
    <section>
      <div className="row between">
        <h1>Unanswered questions</h1>
        {spaces.length > 0 && <label className="inline">Knowledge space
          <select value={space} onChange={e => setChosen(e.target.value)}>
            {spaces.map(name => <option key={name}>{name}</option>)}
          </select>
        </label>}
      </div>
      <p>Use these to decide what to teach next. Names are not shown.</p>
      {result}
      {items?.length === 0 && <p className="quiet">No unanswered questions in this space.</p>}
      <ul className="list">
        {items?.map((item, number) => (
          <li key={number}><div><strong>{item.question}</strong>
            <small>{new Date(item.timeUtc).toLocaleString()} · {item.reason}</small></div></li>
        ))}
      </ul>
    </section>
  );
}

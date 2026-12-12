import { useEffect, useState } from 'react';
import { api } from './api';
import { Field, useAction } from './ui';

export function Synonyms({ spaces }: { spaces: string[] }) {
  const [chosen, setChosen] = useState('');
  const space = spaces.includes(chosen) ? chosen : spaces[0]!;
  const [text, setText] = useState('');
  const { busy, run, result } = useAction();
  const path = `/admin/knowledge/spaces/${space}/synonyms`;

  useEffect(() => {
    void run(async () => {
      const saved = await api<{ groups: string[][] }>('GET', path);
      setText(saved.groups.map(group => group.join(', ')).join('\n'));
    });
  }, [path, run]);

  return (
    <form className="card" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        const groups = text.split('\n').map(line => line.split(',').map(word => word.trim())
          .filter(Boolean)).filter(group => group.length > 0);
        await api('PUT', path, { groups });
        return 'Saved.';
      });
    }}>
      <div className="row between">
        <h2>Words that mean the same</h2>
        <label className="inline">Knowledge space
          <select value={space} onChange={e => setChosen(e.target.value)}>
            {spaces.map(name => <option key={name}>{name}</option>)}
          </select>
        </label>
      </div>
      <Field label="One group on each line, with commas between words"
        hint="Example: vacation, leave, छुट्टी">
        <textarea rows={4} value={text} disabled={busy} onChange={e => setText(e.target.value)} />
      </Field>
      {result}
      <button disabled={busy}>Save words</button>
    </form>
  );
}

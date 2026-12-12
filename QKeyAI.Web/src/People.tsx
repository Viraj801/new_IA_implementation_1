import { useCallback, useEffect, useState } from 'react';
import { api, type Me, type Person } from './api';
import { Field, useAction } from './ui';

export function People({ me }: { me: Me }) {
  const [people, setPeople] = useState<Person[]>([]);
  const [editing, setEditing] = useState<Person | 'new' | null>(null);
  const { run, result } = useAction();
  const load = useCallback(async () =>
    setPeople(await api<Person[]>('GET', '/admin/users')), []);
  useEffect(() => { void run(load); }, [load, run]);

  if (editing)
    return <Editor person={editing === 'new' ? null : editing} me={me} onClose={saved => {
      setEditing(null);
      if (saved) void run(async () => { await load(); return saved; });
    }} />;

  return (
    <section>
      <div className="row between">
        <h1>People</h1>
        <button className="main" onClick={() => setEditing('new')}>Add a person</button>
      </div>
      {result}
      <ul className="list">
        {people.map(person => (
          <li key={person.id} className={person.isActive ? '' : 'off'}>
            <div><strong>{person.displayName}</strong>
              <small>{person.email}</small>
              <small>{!person.isActive ? 'Blocked' : person.role === 'admin' ? 'Administrator, all spaces'
                : person.spaces.length ? `May ask: ${person.spaces.join(', ')}` : 'No spaces yet'}</small>
            </div>
            <button onClick={() => setEditing(person)}>Edit</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Editor({ person, me, onClose }: {
  person: Person | null; me: Me; onClose: (saved?: string) => void;
}) {
  const [email, setEmail] = useState(person?.email ?? '');
  const [displayName, setDisplayName] = useState(person?.displayName ?? '');
  const [role, setRole] = useState(person?.role ?? 'user');
  const [isActive, setIsActive] = useState(person?.isActive ?? true);
  const [spaces, setSpaces] = useState(person?.spaces ?? []);
  const [password, setPassword] = useState('');
  const { busy, run, result } = useAction();
  const all = [...new Set([...me.spaces, ...spaces])].sort();

  return (
    <form className="card narrow" onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        const body = { email, displayName, role, isActive, spaces, password };
        if (!person) await api('POST', '/admin/users', body);
        else {
          await api('PUT', `/admin/users/${person.id}`, body);
          if (password) await api('POST', `/admin/users/${person.id}/password`, { password });
        }
        onClose(`Saved ${displayName}.`);
      });
    }}>
      <h1>{person ? `Edit ${person.displayName}` : 'Add a person'}</h1>
      <Field label="Name">
        <input value={displayName} onChange={e => setDisplayName(e.target.value)} required maxLength={100} />
      </Field>
      <Field label="Email">
        <input type="email" value={email} onChange={e => setEmail(e.target.value)} required
          disabled={person !== null} />
      </Field>
      {person?.id !== me.id && (
        <Field label={person ? 'New password' : 'Password'} hint={person
          ? 'Leave empty to keep the old one. Changing it signs the person out.'
          : 'At least 10 characters. Give it to the person privately.'}>
          <input type="password" value={password} onChange={e => setPassword(e.target.value)}
            required={!person} minLength={10} autoComplete="new-password" />
        </Field>
      )}
      <Field label="Role">
        <select value={role} onChange={e => setRole(e.target.value as Person['role'])}>
          <option value="user">User: can only ask</option>
          <option value="admin">Administrator: can teach and manage everything</option>
        </select>
      </Field>
      {role === 'user' && (
        <fieldset>
          <legend>May ask in these spaces</legend>
          {all.length === 0 && <small>Teach a file first to create a space.</small>}
          {all.map(name => (
            <label className="check" key={name}>
              <input type="checkbox" checked={spaces.includes(name)} onChange={e => setSpaces(
                e.target.checked ? [...spaces, name] : spaces.filter(space => space !== name))} />
              {name}
            </label>
          ))}
        </fieldset>
      )}
      {person && (
        <label className="check">
          <input type="checkbox" checked={isActive} onChange={e => setIsActive(e.target.checked)} />
          May sign in
        </label>
      )}
      {result}
      <div className="row">
        <button className="main" disabled={busy}>Save</button>
        <button type="button" disabled={busy} onClick={() => onClose()}>Cancel</button>
      </div>
    </form>
  );
}

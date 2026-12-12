import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api, type ModelVersion, type SharedSpace, type SharingStatus } from './api';
import { Field, Message, useAction } from './ui';

const ROLES: Record<string, string> = {
  owner: 'Owner', publisher: 'May read and publish', reader: 'May read',
};

export function Sharing() {
  const [status, setStatus] = useState<SharingStatus | null>(null);
  const [invitation, setInvitation] = useState<{ id: string; code: string; name: string } | null>(null);
  const [versions, setVersions] = useState<string[]>([]);
  const { busy, run, result } = useAction();

  useEffect(() => {
    void run(async () => setVersions((await api<ModelVersion[]>('GET', '/admin/models'))
      .filter(model => model.finished).map(model => model.version)));
  }, [run]);
  const load = useCallback(async () => setStatus(await api<SharingStatus>('GET', '/admin/network')), []);
  useEffect(() => { void run(load); }, [load, run]);
  // Another person is waiting at another PC, so this page follows along by itself.
  useEffect(() => {
    const timer = setInterval(() => { void load().catch(() => {}); }, 3000);
    return () => clearInterval(timer);
  }, [load]);

  const act = (work: () => Promise<unknown>, done = '') => run(async () => {
    await work();
    await load();
    return done;
  });
  if (!status) return <section><h1>Sharing</h1>{result}</section>;

  const own = status.spaces.filter(space => space.role === 'owner');
  const waiting = status.waiting.find(person => person.id === invitation?.id);
  return (
    <section>
      <div className="row between">
        <h1>Sharing</h1>
        <button className={status.on ? '' : 'main'} disabled={busy}
          onClick={() => act(() => api('PUT', '/admin/network/sharing', { on: !status.on }))}>
          {status.on ? 'Turn off sharing' : 'Turn on sharing'}</button>
      </div>
      {result}
      {status.problem && <Message kind="problem">{status.problem}</Message>}
      <div className="card">
        <p>Share approved knowledge and finished models with invited people on the same Wi-Fi. Chats, voices, recordings
          and passwords are never shared.</p>
        {status.on
          ? <p className="quiet">This PC's address: {status.addresses.join(' or ') || 'not connected to a network'}</p>
          : <p className="quiet">Sharing is off. What you already received still works. Before the first
            use, run scripts\allow-sharing.ps1 once on each PC.</p>}
      </div>

      {status.waiting.map(person => (
        <div className="card" key={person.id}>
          <h2>{person.name} wants to join {person.space}</h2>
          <p>Ask {person.name} which number is on their screen. It must be:</p>
          <p className="key">{person.number}</p>
          <div className="row">
            <button className="main" disabled={busy} onClick={() => act(async () => {
              await api('POST', `/admin/network/invitations/${person.id}/accept`);
              setInvitation(null);
            }, `${person.name} is now a member.`)}>The number is the same. Accept</button>
            <button className="danger" disabled={busy} onClick={() => act(async () => {
              await api('DELETE', `/admin/network/invitations/${person.id}`);
              setInvitation(null);
            }, 'Refused. If the numbers were different, someone else may know the code.')}>
              It is different. Refuse</button>
          </div>
        </div>
      ))}

      {status.on && invitation && !waiting && (
        <div className="card">
          <h2>Code for {invitation.name}</h2>
          <p className="key">{invitation.code}</p>
          <p>Tell it only to {invitation.name}. It works once, for 10 minutes. They open Sharing on
            their PC and type it under "Join a space". Keep this page open.</p>
          <button disabled={busy} onClick={() => act(async () => {
            await api('DELETE', `/admin/network/invitations/${invitation.id}`);
            setInvitation(null);
          })}>Cancel this code</button>
        </div>
      )}
      {status.on && !invitation && own.length > 0 &&
        <Invite spaces={own.map(space => space.space)} onMade={setInvitation} />}
      {status.on && <Join status={status} act={act} busy={busy} />}

      <h2>Spaces</h2>
      {status.spaces.length === 0 && <p className="quiet">Teach a file first to create a space.</p>}
      {status.spaces.map(space => <Space key={space.space} space={space}
        versions={versions} busy={busy} act={act} />)}
    </section>
  );
}

type Act = (work: () => Promise<unknown>, done?: string) => Promise<boolean>;

function Invite({ spaces, onMade }: {
  spaces: string[]; onMade: (made: { id: string; code: string; name: string }) => void;
}) {
  const [space, setSpace] = useState(spaces[0]!);
  const [name, setName] = useState('');
  const [role, setRole] = useState('reader');
  const { busy, run, result } = useAction();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const made = await api<{ id: string; code: string }>('POST', '/admin/network/invitations',
        { space, name, role });
      onMade({ ...made, name });
    });
  };
  return (
    <form className="card" onSubmit={submit}>
      <h2>Invite a person</h2>
      <div className="columns">
        <Field label="Name">
          <input value={name} onChange={e => setName(e.target.value)} required maxLength={100} />
        </Field>
        <Field label="Knowledge space">
          <select value={space} onChange={e => setSpace(e.target.value)}>
            {spaces.map(item => <option key={item}>{item}</option>)}
          </select>
        </Field>
        <Field label="What they may do">
          <select value={role} onChange={e => setRole(e.target.value)}>
            <option value="reader">Read: use the knowledge</option>
            <option value="publisher">Read and publish: also add and change files</option>
          </select>
        </Field>
      </div>
      {result}
      <button className="main" disabled={busy}>Make a code</button>
    </form>
  );
}

function Join({ status, act, busy }: { status: SharingStatus; act: Act; busy: boolean }) {
  const [code, setCode] = useState('');
  const [address, setAddress] = useState('');
  const joining = status.joining;
  const stop = () => act(() => api('DELETE', '/admin/network/join'));

  if (joining)
    return (
      <div className="card">
        <h2>Join {joining.space}</h2>
        {joining.problem ? <Message kind="problem">{joining.problem}</Message>
          : joining.done ? <Message kind="done">You are a member. The files arrive by themselves.</Message>
          : joining.agreed ? <Message kind="note">Waiting for the owner to accept.</Message> : <>
            <p>Compare this number with the owner's screen:</p>
            <p className="key">{joining.number}</p>
            <p>You will have this permission: {ROLES[joining.role]?.toLowerCase()}.</p>
          </>}
        <div className="row">
          {!joining.agreed && !joining.problem && <button className="main" disabled={busy}
            onClick={() => act(() => api('POST', '/admin/network/join/agree'))}>
            The number is the same</button>}
          <button disabled={busy} onClick={stop}>{joining.done || joining.problem ? 'Close' : 'Cancel'}</button>
        </div>
      </div>
    );
  return (
    <form className="card" onSubmit={event => {
      event.preventDefault();
      void act(() => api('POST', '/admin/network/join', { code, address }));
    }}>
      <h2>Join a space</h2>
      <div className="columns">
        <Field label="Code" hint="20 letters and numbers, from the owner of the space">
          <input value={code} onChange={e => setCode(e.target.value)} required maxLength={40}
            autoComplete="off" spellCheck={false} />
        </Field>
        <Field label="Address of the owner's PC" hint="Only if it is not found by itself. Example: 192.168.1.20:8602">
          <input value={address} onChange={e => setAddress(e.target.value)} maxLength={30} />
        </Field>
      </div>
      <button disabled={busy}>Join</button>
    </form>
  );
}

function SharedModels({ space, versions, busy, act }: {
  space: SharedSpace; versions: string[]; busy: boolean; act: Act;
}) {
  const path = `/admin/network/spaces/${space.space}/models`;
  const owner = space.role === 'owner';
  const left = versions.filter(version => !space.models.some(item => item.model === version));
  const [chosen, setChosen] = useState('');
  const version = left.includes(chosen) ? chosen : left[0];
  if (space.models.length === 0 && !(owner && version)) return null;
  return (
    <>
      <h3>Models</h3>
      <ul className="list">
        {space.models.map(item => (
          <li key={item.sha256}>
            <div><strong>{item.model}</strong>
              <small>{item.problem ?? (owner ? 'Shared with the members'
                : item.here ? 'Received. Open Model to use it' : 'Not yet received')}</small></div>
            {owner && <div className="actions">
              <button disabled={busy} onClick={() => act(() => api('DELETE', `${path}/${item.sha256}`),
                'Stopped. Members who already have it keep it.')}>Stop sharing</button>
            </div>}
          </li>
        ))}
      </ul>
      {owner && version && <div className="row">
        <select aria-label="Model to share" value={version} onChange={e => setChosen(e.target.value)}>
          {left.map(item => <option key={item}>{item}</option>)}
        </select>
        <button disabled={busy} onClick={() => act(() => api('POST', path, { version }),
          'Shared. Each member decides about using it.')}>Share this model</button>
      </div>}
    </>
  );
}

function Space({ space, versions, busy, act }: {
  space: SharedSpace; versions: string[]; busy: boolean; act: Act;
}) {
  const path = `/admin/network/spaces/${space.space}`;
  const others = space.members.filter(member => member.role !== 'owner');
  const change = (key: string, role: string) =>
    act(() => api('PUT', `${path}/members/${key}`, { role }), 'Saved.');
  const isShared = space.role !== 'owner' || others.length > 0;

  return (
    <div className="card">
      <div className="row between">
        <h2>{space.space}</h2>
        {space.role !== 'owner' && <button className="danger" disabled={busy} onClick={() => {
          if (confirm(`Leave "${space.space}" and delete its files from this PC?`))
            void act(() => api('DELETE', path), `You left ${space.space}.`);
        }}>Leave</button>}
      </div>
      {space.problem && <Message kind="problem">{space.problem}</Message>}
      {!isShared ? <p className="quiet">Only on this PC. Nobody has been invited.</p> : <>
        <p className="quiet">{space.lastTime
          ? `Last compared with another PC: ${new Date(space.lastTime).toLocaleString()}`
          : 'Not yet compared with another PC.'}</p>
        <ul className="list">
          {space.members.map(member => (
            <li key={member.key}>
              <div><strong>{member.name}{member.me ? ' (this PC)' : ''}</strong>
                <small>{ROLES[member.role]}{member.me ? '' : member.online ? ' · connected' : ' · not connected'}
                  {' '}· PC {member.key.slice(0, 16)}</small></div>
              {space.role === 'owner' && member.role !== 'owner' && <div className="actions">
                <button disabled={busy} onClick={() => change(member.key,
                  member.role === 'reader' ? 'publisher' : 'reader')}>
                  {member.role === 'reader' ? 'Let publish' : 'Only read'}</button>
                <button className="danger" disabled={busy} onClick={() => {
                  if (confirm(`Remove ${member.name}? They receive nothing new, but keep what they already have.`))
                    void change(member.key, 'removed');
                }}>Remove</button>
              </div>}
            </li>
          ))}
        </ul>
        <SharedModels space={space} versions={versions} busy={busy} act={act} />
      </>}
    </div>
  );
}

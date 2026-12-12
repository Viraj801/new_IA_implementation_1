import { useState } from 'react';
import { api, type Me } from './api';
import { Field, useAction } from './ui';

export function Account({ me, onSignedOut }: { me: Me; onSignedOut: () => void }) {
  const [current, setCurrent] = useState('');
  const [password, setPassword] = useState('');
  const { busy, run, result } = useAction();

  return (
    <section>
      <div className="row between">
        <div><h1>{me.displayName}</h1><p className="quiet">{me.email}</p></div>
        <button disabled={busy} onClick={() => run(async () => {
          await api('POST', '/logout');
          onSignedOut();
        })}>Sign out</button>
      </div>
      <form className="card narrow" onSubmit={event => {
        event.preventDefault();
        void run(async () => {
          await api('POST', '/password', { current, new: password });
          setCurrent('');
          setPassword('');
          return 'Password changed. Other devices were signed out.';
        });
      }}>
        <h2>Change password</h2>
        <Field label="Current password">
          <input type="password" value={current} onChange={e => setCurrent(e.target.value)} required
            autoComplete="current-password" />
        </Field>
        <Field label="New password" hint="At least 10 characters.">
          <input type="password" value={password} onChange={e => setPassword(e.target.value)} required
            minLength={10} autoComplete="new-password" />
        </Field>
        {result}
        <button className="main" disabled={busy}>Change password</button>
      </form>
    </section>
  );
}

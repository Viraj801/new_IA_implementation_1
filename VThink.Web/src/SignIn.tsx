import { useState, type FormEvent } from 'react';
import { api } from './api';
import { Field, useAction } from './ui';

export function SignIn({ needsSetup, isPublic, onDone }: {
  needsSetup: boolean; isPublic: boolean; onDone: () => Promise<void>;
}) {
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const { busy, run, result } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await (needsSetup ? api('POST', '/setup', { email, displayName, password })
        : api('POST', '/login', { email, password }));
      await onDone();
    });
  };

  return (
    <main className="centre">
      <form className="card narrow" onSubmit={submit}>
        <h1>{needsSetup ? 'Create the administrator' : 'Sign in to VThink.SI'}</h1>
        {needsSetup && <p>This account teaches the bot and adds other people.</p>}
        {needsSetup && (
          <Field label="Your name">
            <input value={displayName} onChange={e => setDisplayName(e.target.value)} required
              maxLength={100} autoComplete="name" />
          </Field>
        )}
        <Field label="Email">
          <input type="email" value={email} onChange={e => setEmail(e.target.value)} required
            autoComplete="username" />
        </Field>
        <Field label="Password" hint={needsSetup ? 'At least 10 characters.' : undefined}>
          <input type="password" value={password} onChange={e => setPassword(e.target.value)} required
            minLength={needsSetup ? 10 : undefined}
            autoComplete={needsSetup ? 'new-password' : 'current-password'} />
        </Field>
        {result}
        {isPublic && <small>Ask the administrator for an account. An administrator account works only on
          its own PC.</small>}
        <button className="main" disabled={busy}>{needsSetup ? 'Create account' : 'Sign in'}</button>
      </form>
    </main>
  );
}

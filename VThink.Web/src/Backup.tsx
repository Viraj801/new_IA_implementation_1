import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { api, type BackupStatus } from './api';
import { Field, Message, useAction } from './ui';

const when = (time: string) => new Date(time).toLocaleString(undefined,
  { dateStyle: 'medium', timeStyle: 'short' });
const size = (bytes: number) => `${Math.max(0.1, bytes / 1024 / 1024).toFixed(1)} MB`;

export function Backup() {
  const [status, setStatus] = useState<BackupStatus | null>(null);
  const [folder, setFolder] = useState('');
  const [automatic, setAutomatic] = useState(true);
  const [recoveryKey, setRecoveryKey] = useState('');
  const { busy, run, result } = useAction();

  const load = useCallback(async () => {
    const found = await api<BackupStatus>('GET', '/admin/backup');
    setStatus(found);
    setFolder(found.settings.folder ?? found.suggestion ?? '');
    setAutomatic(found.settings.automatic);
  }, []);
  useEffect(() => { void run(load); }, [load, run]);

  if (recoveryKey)
    return (
      <section>
        <h1>Write down the recovery key</h1>
        <Message kind="note">If this PC breaks, only this key can open your backups. Nobody can
          recover it for you.</Message>
        <div className="card">
          <p className="key">{recoveryKey}</p>
          <p>Write it on paper or print it. Keep it away from this PC and from the backup disk.</p>
          <button className="main" onClick={() => { setRecoveryKey(''); void run(load); }}>
            I have written it down</button>
        </div>
      </section>
    );
  if (!status) return <section><h1>Backup</h1>{result}</section>;

  const save = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api('PUT', '/admin/backup/settings', { folder, automatic, keep: status.settings.keep });
      if (!status.keyReady)
        setRecoveryKey((await api<{ recoveryKey: string }>('POST', '/admin/backup/key')).recoveryKey);
      await load();
      return 'Saved.';
    });
  };
  const backUp = () => run(async () => {
    try {
      await api('POST', '/admin/backup/run');
    } finally {
      await load();
    }
    return 'The backup is finished and was read back to check it.';
  });
  const ready = status.keyReady && status.settings.folder !== null;

  return (
    <section>
      <div className="row between">
        <h1>Backup</h1>
        {ready && <button className="main" disabled={busy || status.running} onClick={backUp}>
          Back up now</button>}
      </div>
      {busy && <Message kind="note">Working. A large backup can take a few minutes.</Message>}
      {result}
      {!result && !busy && status.last && !status.last.ok &&
        <Message kind="problem">The last backup failed on {when(status.last.timeUtc)}. {status.last.error}</Message>}
      {ready && status.sameDisk && <Message kind="note">This folder is on the same disk as your data. If
        that disk fails, you lose both. Choose a folder on another disk.</Message>}
      <form className="card" onSubmit={save}>
        <p>A backup holds your approved files, the trained model, chats, voices and accounts. It is
          encrypted.</p>
        <Field label="Backup folder" hint={status.suggestion
          ? `A folder on another disk is safest, for example ${status.suggestion}`
          : 'Connect an external disk and use a folder on it.'}>
          <input value={folder} onChange={e => setFolder(e.target.value)} required maxLength={250} />
        </Field>
        <label className="check">
          <input type="checkbox" checked={automatic} onChange={e => setAutomatic(e.target.checked)} />
          <span>Back up every day while VThink.SI is running. Keeps the newest {status.settings.keep}.</span>
        </label>
        <button className={ready ? '' : 'main'} disabled={busy}>
          {status.keyReady ? 'Save' : 'Set up backups'}</button>
      </form>
      {ready && <>
        <h2>Backups</h2>
        {status.backups.length === 0 && <p className="quiet">No backup has been made yet.</p>}
        <ul className="list">
          {status.backups.map(item => (
            <li key={item.name}><div><strong>{when(item.timeUtc)}</strong>
              <small>{item.name} · {size(item.bytes)}</small></div></li>
          ))}
        </ul>
        <small>To restore one, stop VThink.SI and run scripts\restore.ps1. The guide in the
          Documentation folder shows how.</small>
      </>}
    </section>
  );
}
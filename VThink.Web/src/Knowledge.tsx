import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { api, type Bundle, type DraftSummary } from './api';
import { Review } from './Review';
import { SignedHistory } from './SignedHistory';
import { Synonyms } from './Synonyms';
import { Field, Message, useAction } from './ui';

const TYPES = '.pdf,.docx,.xlsx,.pptx,.csv,.txt,.md,.png,.jpg,.jpeg,.webp';

export function Knowledge() {
  const [bundles, setBundles] = useState<Bundle[]>([]);
  const [drafts, setDrafts] = useState<DraftSummary[]>([]);
  const [reviewing, setReviewing] = useState<string | null>(null);
  const [replacing, setReplacing] = useState<Bundle | null>(null);
  const { busy, run, result } = useAction();

  const load = useCallback(async () => {
    const [newBundles, newDrafts] = await Promise.all([
      api<Bundle[]>('GET', '/admin/knowledge/bundles'),
      api<DraftSummary[]>('GET', '/admin/knowledge/drafts')]);
    setBundles(newBundles);
    setDrafts(newDrafts);
  }, []);
  useEffect(() => { void run(load); }, [load, run]);

  if (reviewing)
    return <Review draftId={reviewing} onClose={() => { setReviewing(null); void run(load); }} />;

  const change = (bundle: Bundle, action: string, done: string) => run(async () => {
    await api('POST', `/admin/knowledge/bundles/${bundle.bundleId}/${action}`);
    await load();
    return done;
  });
  const remove = (bundle: Bundle) => {
    if (!confirm(`Delete "${bundle.title}" and all its versions? This cannot be undone.`)) return;
    void run(async () => {
      await api('DELETE', `/admin/knowledge/bundles/${bundle.bundleId}`);
      await load();
      return `Deleted ${bundle.title}.`;
    });
  };
  const importBundle = (file: File) => run(async () => {
    const form = new FormData();
    form.append('file', file);
    await api('POST', '/admin/knowledge/bundles/import', form);
    await load();
    return 'Imported. Turn it on when you want the bot to use it.';
  });
  const spaces = [...new Set([...bundles, ...drafts].map(item => item.spaceId))].sort();

  return (
    <section>
      <h1>Knowledge</h1>
      {result}
      <Upload key={replacing?.bundleId ?? 'new'} spaces={spaces} replacing={replacing}
        onCancel={() => setReplacing(null)}
        onRead={draftId => { setReplacing(null); setReviewing(draftId); }} />

      {drafts.length > 0 && <>
        <h2>Waiting for your check</h2>
        <ul className="list">
          {drafts.map(draft => (
            <li key={draft.draftId}>
              <div><strong>{draft.title}</strong>
                <small>{draft.spaceId} · {draft.files.join(', ')}</small></div>
              <button onClick={() => setReviewing(draft.draftId)}>Check text</button>
            </li>
          ))}
        </ul>
      </>}

      <div className="row between">
        <h2>Approved</h2>
        <label className="file-button">Import a .vkb bundle
          <input type="file" accept=".vkb,.qkb" disabled={busy} onChange={e => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) void importBundle(file);
          }} />
        </label>
      </div>
      {bundles.length === 0 && <p className="quiet">Nothing is approved yet.</p>}
      <ul className="list">
        {bundles.map(bundle => (
          <li key={bundle.bundleId} className={bundle.active && !bundle.problem ? '' : 'off'}>
            <div>
              <strong>{bundle.title}</strong>
              <small>{bundle.spaceId} · version {bundle.version}
                {bundle.active ? '' : ' · off, not used for answers'}
                {bundle.readOnly ? ' · shared with you' : ''}</small>
              <small>{bundle.documents.map(document => document.fileName).join(', ')}</small>
              {bundle.problem && <Message kind="problem">{bundle.problem}</Message>}
            </div>
            <div className="actions">
              {!bundle.readOnly && <>
                <button disabled={busy} onClick={() => change(bundle, bundle.active ? 'deactivate' : 'activate',
                  bundle.active ? `${bundle.title} is off.` : `${bundle.title} is on.`)}>
                  {bundle.active ? 'Turn off' : 'Turn on'}</button>
                <button disabled={busy} onClick={() => { setReplacing(bundle); scrollTo(0, 0); }}>Replace</button>
                {bundle.previousVersion && <button disabled={busy}
                  onClick={() => change(bundle, 'rollback', 'Went back to the other version.')}>
                  Use version {bundle.previousVersion}</button>}
              </>}
              <a className="button" href={`/api/admin/knowledge/bundles/${bundle.bundleId}/export`}>Export</a>
              {!bundle.readOnly && <button className="danger" disabled={busy}
                onClick={() => remove(bundle)}>Delete</button>}
            </div>
          </li>
        ))}
      </ul>
      {spaces.length > 0 && <Synonyms spaces={spaces} />}
      <SignedHistory changes={bundles} />
    </section>
  );
}

function Upload({ spaces, replacing, onRead, onCancel }: {
  spaces: string[]; replacing: Bundle | null; onRead: (draftId: string) => void; onCancel: () => void;
}) {
  const [space, setSpace] = useState(replacing?.spaceId ?? '');
  const [title, setTitle] = useState(replacing?.title ?? '');
  const files = useRef<HTMLInputElement>(null);
  const { busy, run, result } = useAction();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const form = new FormData();
      form.append('space', space.trim().toLowerCase().replace(/\s+/g, '-'));
      form.append('title', title);
      if (replacing) form.append('bundleId', replacing.bundleId);
      for (const file of files.current?.files ?? []) form.append('files', file);
      const draft = await api<{ draftId: string }>('POST', '/admin/knowledge/drafts', form);
      onRead(draft.draftId);
    });
  };

  return (
    <form className="card" onSubmit={submit}>
      <h2>{replacing ? `Replace "${replacing.title}"` : 'Teach new files'}</h2>
      <div className="columns">
        <Field label="Files" hint="PDF, Word, Excel, PowerPoint, text or photos. Up to 100 MB each.">
          <input ref={files} type="file" multiple required accept={TYPES} />
        </Field>
        <Field label="Title" hint="For example: Leave policy">
          <input value={title} onChange={e => setTitle(e.target.value)} required maxLength={200} />
        </Field>
        <Field label="Knowledge space" hint="Each space is kept separate. For example: personal">
          <input value={space} onChange={e => setSpace(e.target.value)} required list="spaces"
            maxLength={41} disabled={replacing !== null} />
        </Field>
        <datalist id="spaces">{spaces.map(name => <option key={name} value={name} />)}</datalist>
      </div>
      {busy && <Message kind="note">Reading the files. Scans and photos can take a few seconds per
        page.</Message>}
      {result}
      <div className="row">
        <button className="main" disabled={busy}>Read files</button>
        {replacing && <button type="button" disabled={busy} onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  );
}

import { useEffect, useState } from 'react';
import { api, type Draft } from './api';
import { Message, useAction } from './ui';

export function Review({ draftId, onClose }: { draftId: string; onClose: () => void }) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [changed, setChanged] = useState<Set<number>>(new Set());
  const { busy, run, result } = useAction();
  const path = `/admin/knowledge/drafts/${draftId}`;

  useEffect(() => { void run(async () => setDraft(await api<Draft>('GET', path))); }, [path, run]);

  const edit = (file: number, passage: number, text: string) => {
    setDraft(old => old && {
      ...old,
      documents: old.documents.map((document, f) => f !== file ? document : {
        ...document,
        passages: document.passages.map((item, p) => p === passage ? { ...item, text } : item),
      }),
    });
    setChanged(old => new Set(old).add(file));
  };
  const save = async () => {
    for (const file of changed)
      await api('PUT', `${path}/files/${file + 1}`,
        { texts: draft!.documents[file]!.passages.map(passage => passage.text) });
    setChanged(new Set());
  };

  return (
    <section>
      <div className="row between">
        <h1>Check the text{draft ? `: ${draft.title}` : ''}</h1>
        <button disabled={busy} onClick={() => {
          if (changed.size === 0 || confirm('Leave without saving your changes?')) onClose();
        }}>Back</button>
      </div>
      <p>The bot will answer with these exact words. Correct any mistakes. To leave a part out,
        empty its box.</p>
      {draft?.documents.map((document, file) => (
        <div className="card" key={file}>
          <h2>{document.fileName}</h2>
          {document.warnings.map(warning => <Message kind="note" key={warning}>{warning}</Message>)}
          {document.passages.map((passage, number) => (
            <label className="field" key={number}>
              <span>{passage.place || `Part ${number + 1}`}</span>
              <textarea value={passage.text} disabled={busy}
                rows={Math.min(14, Math.max(2, Math.ceil(passage.text.length / 85)
                  + passage.text.split('\n').length - 1))}
                onChange={e => edit(file, number, e.target.value)} />
            </label>
          ))}
        </div>
      ))}
      <div className="bar">
        {result}
        <div className="row">
          <button className="main" disabled={busy || !draft} onClick={() => run(async () => {
            await save();
            await api('POST', `${path}/approve`);
            onClose();
          })}>Approve and use</button>
          <button disabled={busy || changed.size === 0} onClick={() => run(async () => {
            await save();
            return 'Saved. The bot will not use it until you approve.';
          })}>Save for later</button>
          <button className="danger" disabled={busy} onClick={() => {
            if (confirm('Delete this draft?')) void run(async () => {
              await api('DELETE', path);
              onClose();
            });
          }}>Delete draft</button>
        </div>
      </div>
    </section>
  );
}

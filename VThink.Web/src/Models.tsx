import { useCallback, useEffect, useState } from 'react';
import { api, type ModelVersion } from './api';
import { useAction } from './ui';

/** Which version of our own model writes the answers on this PC. */
export function Models() {
  const [models, setModels] = useState<ModelVersion[] | null>(null);
  const { busy, run, result } = useAction();

  const load = useCallback(async () => setModels(await api<ModelVersion[]>('GET', '/admin/models')), []);
  useEffect(() => { void run(load); }, [load, run]);

  const use = (model: ModelVersion) => {
    if (model.received && !model.previous && !confirm(
      `Use "${model.version}" from another PC? Ask a few questions you know the answer to afterwards. You can go back.`))
      return;
    void run(async () => {
      await api('POST', '/admin/models/activate', { version: model.version });
      await load();
      return `${model.version} now writes the answers.`;
    });
  };

  return (
    <section>
      <h1>Model</h1>
      {result}
      <p>The model chooses the sentence that answers a question, or says that it does not know.
        A new version is used only after you choose it here.</p>
      {models?.length === 0 && <p className="quiet">No model yet. Training has not saved one.</p>}
      <ul className="list">
        {models?.map(model => (
          <li key={model.version}>
            <div><strong>{model.version}</strong>
              <small>{[model.active ? 'In use' : model.previous ? 'Used before' : 'Not in use',
                model.received ? 'from another PC' : 'trained on this PC',
                ...(model.finished ? [] : ['early version, still learning'])].join(' · ')}</small></div>
            {!model.active && <div className="actions">
              <button disabled={busy} onClick={() => use(model)}>
                {model.previous ? 'Go back to this' : 'Use this'}</button>
            </div>}
          </li>
        ))}
      </ul>
    </section>
  );
}

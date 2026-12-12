import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type Me, type MyVoice, type Prompts, type Recording, type VoiceSummary } from './api';
import { playRecording, startRecording, toWav, type Recorder } from './sound';
import { Field, Message, useAction } from './ui';

export function Voice({ me }: { me: Me }) {
  const [voice, setVoice] = useState<MyVoice | null>(null);
  const [agreed, setAgreed] = useState(false);
  const { busy, run, result } = useAction();

  const load = useCallback(async () => setVoice(await api<MyVoice>('GET', '/voice')), []);
  useEffect(() => { void run(load); }, [load, run]);

  const create = () => run(async () => {
    await api('POST', '/voice', { consent: voice?.consent });
    await load();
  });
  const remove = () => {
    if (!confirm('Delete your voice, all your recordings and every message spoken with it? '
      + 'This cannot be undone.')) return;
    void run(async () => {
      await api('DELETE', '/voice');
      setAgreed(false);
      await load();
      return 'Your voice was deleted.';
    });
  };

  return (
    <section>
      <h1>Teach voice</h1>
      {result}
      {voice && !voice.exists && (
        <div className="card">
          <h2>Teach the bot to speak with your voice</h2>
          <p>Read short sentences aloud, or use everyday recordings of yourself. The bot joins your
            recorded words to speak its answers. Record only your own voice.</p>
          <label className="check">
            <input type="checkbox" checked={agreed} onChange={e => setAgreed(e.target.checked)} />
            <span>{voice.consent}</span>
          </label>
          <button className="main" disabled={busy || !agreed} onClick={create}>Start teaching</button>
        </div>
      )}
      {voice?.exists && <>
        <Record me={me} voice={voice} onChange={load} />
        <div className="row between">
          <div>
            <h2>Your recordings</h2>
            <small>{voice.minutes} minutes · {voice.wordCount} different words
              {voice.inUse ? ' · used for answers' : ''}</small>
          </div>
          <button className="danger" disabled={busy} onClick={remove}>Delete my voice</button>
        </div>
        {voice.recordings.length === 0 && <p className="quiet">Nothing is recorded yet.</p>}
        <ul className="list">
          {voice.recordings.map(item => <Saved key={item.recordingId} item={item} onChange={load} />)}
        </ul>
      </>}
      {me.isAdmin && <Voices changed={voice} />}
    </section>
  );
}

function Record({ me, voice, onChange }: { me: Me; voice: MyVoice; onChange: () => Promise<void> }) {
  const [space, setSpace] = useState(me.spaces[0] ?? '');
  const [prompts, setPrompts] = useState<Prompts | null>(null);
  const [text, setText] = useState('');
  const [sound, setSound] = useState<{ wav: Blob; url: string } | null>(null);
  const [recorder, setRecorder] = useState<Recorder | null>(null);
  const { busy, run, result } = useAction();
  const active = useRef<Recorder | null>(null);

  // The suggestions change with every recording, because each one teaches new words.
  useEffect(() => {
    let current = true;
    api<Prompts>('GET', `/voice/prompts${space ? `?space=${encodeURIComponent(space)}` : ''}`)
      .then(found => current && setPrompts(found)).catch(() => {});
    return () => { current = false; };
  }, [space, voice]);
  useEffect(() => () => { if (sound) URL.revokeObjectURL(sound.url); }, [sound]);
  useEffect(() => () => active.current?.cancel(), []);  // leaving the page turns the microphone off

  const use = async (source: Blob) => {
    const wav = await toWav(source);
    setSound({ wav, url: URL.createObjectURL(wav) });
  };
  const start = () => run(async () => {
    setSound(null);
    active.current = await startRecording();
    setRecorder(active.current);
  });
  const stop = () => run(async () => {
    const finished = recorder!.stop();
    active.current = null;
    setRecorder(null);
    await use(await finished);
  });
  const save = () => run(async () => {
    const form = new FormData();
    form.append('text', text);
    form.append('file', sound!.wav, 'recording.wav');
    const saved = await api<Recording>('POST', '/voice/recordings', form);
    setSound(null);
    setText('');
    await onChange();
    return saved.checked ? 'Saved. The bot can now use these words.'
      : 'Saved. Listen to each word below, then confirm the recording.';
  });
  const suggestions = [...(prompts?.prompts ?? []), ...(prompts?.starters ?? [])].slice(0, 8);

  return (
    <div className="card">
      <div className="row between">
        <h2>Record</h2>
        {me.spaces.length > 0 && (
          <label className="inline">Teach words for
            <select value={space} onChange={e => setSpace(e.target.value)}>
              {me.spaces.map(name => <option key={name}>{name}</option>)}
            </select>
          </label>
        )}
      </div>
      {!!prompts?.total && (
        <div>
          <progress value={prompts.ready} max={prompts.total} aria-label="Sentences the voice can speak" />
          <small>Your voice can speak {prompts.ready} of {prompts.total} sentences in {space}.</small>
        </div>
      )}
      {suggestions.length > 0 && (
        <fieldset>
          <legend>Choose a sentence to read, or write your own below</legend>
          <div className="prompts">
            {suggestions.map(line => (
              <button key={line} type="button" aria-pressed={text === line}
                disabled={recorder !== null} onClick={() => { setText(line); setSound(null); }}>
                {line}</button>
            ))}
          </div>
        </fieldset>
      )}
      <Field label="Words in the recording"
        hint="Exactly what is said, with numbers written as words. For example: twelve days.">
        <textarea rows={3} value={text} maxLength={5000} onChange={e => setText(e.target.value)} />
      </Field>
      <small>For the cleanest result, sit somewhere quiet, wait a second, and leave a short pause
        between words. Normal speech also works, but you then check each word.</small>
      {sound && <audio controls src={sound.url} aria-label="Your new recording" />}
      {busy && sound && <Message kind="note">Finding each word. A long recording can take up to a
        minute.</Message>}
      {result}
      <div className="row">
        {recorder
          ? <button className="main recording" disabled={busy} onClick={stop}>Stop recording</button>
          : <button className={sound ? '' : 'main'} disabled={busy} onClick={start}>
            {sound ? 'Record again' : 'Record'}</button>}
        {!recorder && (
          <label className="file-button">Choose a sound file
            <input type="file" accept="audio/*,video/webm,video/mp4" disabled={busy} onChange={e => {
              const file = e.target.files?.[0];
              e.target.value = '';
              if (file) void run(() => use(file));
            }} />
          </label>
        )}
        {sound && <button className="main" disabled={busy || !text.trim()} onClick={save}>Save</button>}
      </div>
    </div>
  );
}

function Saved({ item, onChange }: { item: Recording; onChange: () => Promise<void> }) {
  const { busy, run, result } = useAction();
  const path = `/voice/recordings/${item.recordingId}`;
  const change = (method: string, end = '') => run(async () => {
    await api(method, path + end);
    await onChange();
  });
  return (
    <li>
      <div>
        {item.checked ? <span>{item.text}</span> : <>
          <strong>Press each word. Do you hear that word, and only that word?</strong>
          <span className="words">
            {item.words.map((word, number) => (
              <button key={number} onClick={() => run(() =>
                playRecording(item.recordingId, word.start, word.end))}>{word.show}</button>
            ))}
          </span>
          <small>If a word is wrong, delete this recording and read it again with short pauses.
            Until you confirm, only the whole recording is used.</small>
        </>}
        {result}
      </div>
      <div className="actions">
        {!item.checked && <button className="main" disabled={busy}
          onClick={() => change('POST', '/confirm')}>All words are right</button>}
        <button onClick={() => run(() => playRecording(item.recordingId))}>Play</button>
        <button className="danger" disabled={busy} onClick={() => change('DELETE')}>Delete</button>
      </div>
    </li>
  );
}

/** Administrators choose whose voice speaks the answers. */
function Voices({ changed }: { changed: unknown }) {
  const [voices, setVoices] = useState<VoiceSummary[]>([]);
  const { busy, run, result } = useAction();
  const load = useCallback(async () =>
    setVoices(await api<VoiceSummary[]>('GET', '/admin/knowledge/voices')), []);
  useEffect(() => { void run(load); }, [load, run, changed]);

  const change = (method: string, path: string, done: string) => run(async () => {
    await api(method, `/admin/knowledge/voices/${path}`);
    await load();
    return done;
  });
  return <>
    <h2>Voice for answers</h2>
    {result}
    {voices.length === 0 && <p className="quiet">Nobody has taught a voice yet. Each person with an
      account can teach their own.</p>}
    <ul className="list">
      {voices.map(voice => (
        <li key={voice.voiceId}>
          <div><strong>{voice.name}</strong>
            <small>{voice.minutes} minutes · {voice.wordCount} different words
              {voice.inUse ? ' · used for answers' : ''}</small></div>
          <div className="actions">
            {voice.inUse
              ? <button disabled={busy} onClick={() => change('POST', 'off', 'Voice answers are off.')}>
                Stop using</button>
              : <button disabled={busy} onClick={() => change('POST', `${voice.voiceId}/use`,
                `Answers now use the voice of ${voice.name}.`)}>Use for answers</button>}
            <button className="danger" disabled={busy} onClick={() => {
              if (confirm(`Delete the voice of ${voice.name} and all its recordings? This cannot be undone.`))
                void change('DELETE', String(voice.voiceId), `Deleted the voice of ${voice.name}.`);
            }}>Delete</button>
          </div>
        </li>
      ))}
    </ul>
  </>;
}
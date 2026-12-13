import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, messageOf, type Answer, type HistoryItem, type Me, type Source } from './api';
import { Message } from './ui';
import { VoiceMessage } from './VoiceMessage';

interface Turn { question: string; answer?: Answer; problem?: string; isNew?: boolean }
type Format = 'script' | 'voice';

export function Chat({ me, onTeach }: { me: Me; onTeach: () => void }) {
  const [chosen, setChosen] = useState('');
  const space = me.spaces.includes(chosen) ? chosen : me.spaces[0] ?? '';
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [format, setFormat] = useState<Format>('script');
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!space) return;
    let current = true;
    setTurns([]);
    api<HistoryItem[]>('GET', `/history?space=${encodeURIComponent(space)}`)
      .then(items => current && setTurns(items.map(item => ({ question: item.question, answer: item }))))
      .catch(() => {});  // old messages are optional
    return () => { current = false; };
  }, [space]);

  // The braces matter: new browsers return a value here, which React would treat as clean-up.
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [turns]);

  const ask = async (event: FormEvent) => {
    event.preventDefault();
    const text = question.trim();
    if (!text || busy) return;
    setBusy(true);
    setQuestion('');
    setTurns(old => [...old, { question: text }]);
    let result: Partial<Turn>;
    try {
      result = { answer: await api<Answer>('POST', '/ask', { space, question: text, format }), isNew: true };
    } catch (error) {
      result = { problem: messageOf(error) };
    }
    setTurns(old => [...old.slice(0, -1), { question: text, ...result }]);
    setBusy(false);
  };

  if (!space)
    return (
      <section className="empty">
        <h1>Nothing to ask about yet</h1>
        {me.isAdmin ? <>
          <p>Upload a file, check its text and approve it. Then you can ask questions here.</p>
          <button className="main" onClick={onTeach}>Teach the bot</button>
        </> : <p>Ask your administrator to give you access to a knowledge space.</p>}
      </section>
    );

  return (
    <section className="chat">
      <div className="row between">
        <h1>Ask</h1>
        <label className="inline">Knowledge space
          <select value={space} disabled={busy} onChange={e => setChosen(e.target.value)}>
            {me.spaces.map(name => <option key={name}>{name}</option>)}
          </select>
        </label>
      </div>
      <div className="turns" aria-live="polite">
        {turns.length === 0 && <p className="quiet">Answers are copied word for word from approved
          files, with the source. You can ask in English, Hindi or Hinglish.</p>}
        {turns.map((turn, number) => (
          <article key={number}>
            <p className="question">{turn.question}</p>
            {turn.answer ? <Reply answer={turn.answer} isNew={turn.isNew} />
              : turn.problem ? <Message kind="problem">{turn.problem}</Message>
                : <p className="quiet">Reading the approved files…</p>}
          </article>
        ))}
        <div ref={end} />
      </div>
      <form className="ask" onSubmit={ask}>
        <select aria-label="Answer format" value={format} disabled={busy}
          onChange={e => setFormat(e.target.value as Format)}>
          <option value="script">Script</option>
          <option value="voice">Voice message</option>
        </select>
        <input aria-label="Your question" placeholder="Type your question" value={question}
          maxLength={500} onChange={e => setQuestion(e.target.value)} autoFocus />
        <button className="main" disabled={busy || !question.trim()}>Ask</button>
      </form>
    </section>
  );
}

function Reply({ answer, isNew }: { answer: Answer; isNew?: boolean }) {
  const voice = answer.voice && <VoiceMessage voice={answer.voice} text={answer.text} play={isNew} />;
  if (!answer.answered) return <div className="refusal">{voice ?? <p>{answer.text}</p>}</div>;
  return (
    <blockquote className={answer.conflict ? 'reply conflict' : 'reply'}>
      {voice ?? <p>{answer.text}</p>}
      <footer>{answer.sources.map((source, number) => <cite key={number}>{place(source)}</cite>)}</footer>
    </blockquote>
  );
}

function place(source: Source): string {
  const parts = [source.fileName];
  if (source.page) parts.push(`page ${source.page}`);
  if (source.sheet) parts.push(`sheet ${source.sheet}`);
  if (source.slide) parts.push(`slide ${source.slide}`);
  if (source.row) parts.push(`row ${source.row}`);
  if (source.heading) parts.push(source.heading);
  return parts.join(', ');
}

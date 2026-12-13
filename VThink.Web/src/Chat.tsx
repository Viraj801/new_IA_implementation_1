import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { api, messageOf, type Answer, type ChatAnswer, type ChatSummary, type Expected, type HistoryItem, type Me, type Source } from './api';
import { Chats } from './Chats';
import { TeachMe } from './TeachMe';
import { Message } from './ui';
import { VoiceMessage } from './VoiceMessage';

interface Turn { question: string; answer?: Answer; problem?: string; isNew?: boolean }
type Format = 'script' | 'voice';
const FEW = 6;

export function Chat({ me, onTeach }: { me: Me; onTeach: () => void }) {
  const [chosen, setChosen] = useState('');
  const space = me.spaces.includes(chosen) ? chosen : me.spaces[0] ?? '';
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [open, setOpen] = useState<string | null>(null);  // null is a new chat, kept with its first question
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [format, setFormat] = useState<Format>('script');
  const { expected, look } = useExpected(space);
  const shownSpace = useRef(space);
  shownSpace.current = space;
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const newest = useRef(0);  // an older reply must not replace what was opened after it

  const loadChats = useCallback(() => {
    const space = shownSpace.current;
    return api<ChatSummary[]>('GET', `/chats?space=${encodeURIComponent(space)}`)
      .then(found => { if (space === shownSpace.current) setChats(found); })
      .catch(() => {});  // people can ask without the list
  }, []);

  useEffect(() => {
    newest.current++;
    setOpen(null);
    setTurns([]);
    setChats([]);
    if (space) void loadChats();
  }, [space, loadChats]);

  const show = async (chat: string | null) => {
    const turn = ++newest.current;
    setOpen(chat);
    setTurns([]);
    if (!chat) {
      input.current?.focus();
      return;
    }
    try {
      const items = await api<HistoryItem[]>('GET', `/history?space=${encodeURIComponent(space)}&chat=${chat}`);
      if (turn === newest.current) setTurns(items.map(item => ({ question: item.question, answer: item })));
    } catch (error) {
      if (turn === newest.current) setTurns([{ question: '', problem: messageOf(error) }]);
    }
  };

  // The braces matter: new browsers return a value here, which React would treat as clean-up.
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [turns]);

  const send = (event: FormEvent) => {
    event.preventDefault();
    setQuestion('');
    void ask(question.trim());
  };

  const ask = async (text: string, asTyped = false) => {
    if (!text || busy) return;
    setBusy(true);
    setTurns(old => [...old, { question: text }]);
    newest.current++;
    let result: Partial<Turn>;
    try {
      const answer = await api<ChatAnswer>('POST', '/ask',
        { space, question: text, format, asTyped, chat: open ?? undefined });
      result = { answer, isNew: true };
      setOpen(answer.chat);
      void loadChats();
    } catch (error) {
      result = { problem: messageOf(error) };
    }
    setTurns(old => [...old.slice(0, -1), { question: text, ...result }]);
    setBusy(false);
    look();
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
    <div className="with-chats">
      <Chats space={space} spaces={me.spaces} chats={chats} open={open} busy={busy}
        onSpace={setChosen} onOpen={chat => void show(chat)} onChanged={loadChats} />
      <section className="chat">
        <h1>{chats.find(item => item.chat === open)?.title ?? 'New chat'}</h1>
        <div className="turns" aria-live="polite">
          {turns.length === 0 && <p className="quiet">Answers are copied word for word from approved
            files, with the source. You can ask in English, Hindi or Hinglish.</p>}
          {turns.map((turn, number) => (
            <article key={number}>
              {turn.question && <p className="question">{turn.question}</p>}
              {turn.answer?.understood && <p className="understood">
                I understood: <strong>{turn.answer.understood}</strong>
                {turn.isNew && <button disabled={busy} onClick={() => ask(turn.question, true)}>
                  Ask exactly as typed</button>}
              </p>}
              {turn.answer ? <Reply answer={turn.answer} isNew={turn.isNew} />
                : turn.problem ? <Message kind="problem">{turn.problem}</Message>
                  : <p className="quiet">Reading the approved files…</p>}
              {turn.answer && !turn.answer.answered && turn.isNew && <TeachMe space={space}
                isAdmin={me.isAdmin} question={turn.answer.understood ?? turn.question} onTaught={look} />}
              {!!turn.answer?.suggestions?.length && <Suggestions title="You can ask:"
                questions={turn.answer.suggestions} busy={busy} onAsk={ask} />}
            </article>
          ))}
          <div ref={end} />
        </div>
        {expected.questions.length > 0 ? <details className="expected" open={turns.length === 0}>
          <summary>Questions you can ask</summary>
          <Suggestions key={space} questions={expected.questions} busy={busy} onAsk={ask} />
        </details> : !expected.ready && <p className="quiet">Preparing questions you can ask…</p>}
        <form className="ask" onSubmit={send}>
          <select aria-label="Answer format" value={format} disabled={busy}
            onChange={e => setFormat(e.target.value as Format)}>
            <option value="script">Script</option>
            <option value="voice">Voice message</option>
          </select>
          <input ref={input} aria-label="Your question" placeholder="Type your question" value={question}
            maxLength={500} onChange={e => setQuestion(e.target.value)} autoFocus />
          <button className="main" disabled={busy || !question.trim()}>Ask</button>
        </form>
      </section>
    </div>
  );
}

/** Prepared in the background after a file changes, so look again until everything is ready. */
function useExpected(space: string) {
  const [expected, setExpected] = useState<Expected>({ ready: true, questions: [] });
  const [turn, setTurn] = useState(0);
  useEffect(() => setExpected({ ready: true, questions: [] }), [space]);
  useEffect(() => {
    if (!space) return;
    let timer = 0, current = true;
    const load = () => api<Expected>('GET', `/expected?space=${encodeURIComponent(space)}`)
      .then(found => {
        if (!current) return;
        setExpected(found);
        if (!found.ready) timer = window.setTimeout(load, 2000);
      })
      .catch(() => {});  // people can still type their own question
    void load();
    return () => { current = false; window.clearTimeout(timer); };
  }, [space, turn]);
  return { expected, look: () => setTurn(old => old + 1) };
}

function Suggestions({ title, questions, busy, onAsk }: {
  title?: string; questions: string[]; busy: boolean; onAsk: (question: string) => void;
}) {
  const [all, setAll] = useState(false);
  return (
    <div className="suggestions">
      {title && <small>{title}</small>}
      <div className="prompts">
        {questions.slice(0, all ? undefined : FEW).map(question => (
          <button key={question} disabled={busy} onClick={() => onAsk(question)}>{question}</button>
        ))}
        {questions.length > FEW && <button className="link" onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `Show all ${questions.length}`}</button>}
      </div>
    </div>
  );
}

function Reply({ answer, isNew }: { answer: Answer; isNew?: boolean }) {
  const voice = answer.voice && <VoiceMessage voice={answer.voice} text={answer.text} play={isNew} />;
  if (!answer.answered) return <div className="refusal">{voice ?? <p>{answer.text}</p>}</div>;
  return (
    <blockquote className={answer.conflict ? 'reply conflict' : 'reply'}>
      {voice ?? <p>{answer.text}</p>}
      {answer.sources.length > 0 && <footer>{answer.sources.map((source, number) => <cite key={number}>{place(source)}</cite>)}</footer>}
    </blockquote>
  );
}

export function place(source: Source): string {
  const parts = [source.fileName];
  if (source.page) parts.push(`page ${source.page}`);
  if (source.sheet) parts.push(`sheet ${source.sheet}`);
  if (source.slide) parts.push(`slide ${source.slide}`);
  if (source.row) parts.push(`row ${source.row}`);
  if (source.heading) parts.push(source.heading);
  return parts.join(', ');
}

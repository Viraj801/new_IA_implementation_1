import { useState, type FormEvent } from 'react';
import { api } from './api';
import { Field, Message, useAction } from './ui';

/** The files do not say it, so the person can write what is missing. */
export function TeachMe({ space, isAdmin, question, onTaught }: {
  space: string; isAdmin: boolean; question: string; onTaught: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [sent, setSent] = useState(false);
  const { busy, run, result } = useAction();

  const send = async (asked: string, text: string) => {
    const body = { question: asked, text };
    if (await run(async () => {
      if (isAdmin) await api('POST', `/admin/knowledge/spaces/${space}/teach`, { ...body, asked: question });
      else await api('POST', '/suggestions', { space, ...body });
    })) {
      setSent(true);
      onTaught();
    }
  };

  if (sent) return <Message kind="done">{isAdmin ? 'Thank you, I have learned it. Ask the question again.'
    : 'Thank you! I will use your answer after an administrator has checked it.'}</Message>;
  if (!open) return (
    <div className="row">
      <small>No approved file in this space answers this. Do you know the answer?</small>
      <button onClick={() => setOpen(true)}>Teach me</button>
    </div>
  );
  return (
    <div className="card">
      {result}
      <AnswerForm question={question} busy={busy} save={isAdmin ? 'Teach' : 'Send for checking'}
        hint={isAdmin ? 'Write full sentences. It will be used at once.'
          : 'Write full sentences. An administrator checks it before it is used.'}
        onSave={send} other="Cancel" onOther={() => setOpen(false)} />
    </div>
  );
}

export function AnswerForm({ question, text = '', hint, busy, save, onSave, other, onOther }: {
  question: string; text?: string; hint?: string; busy: boolean; save: string; other: string;
  onSave: (question: string, text: string) => void; onOther: () => void;
}) {
  const [asked, setAsked] = useState(question.slice(0, 200));
  const [answer, setAnswer] = useState(text);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onSave(asked.trim(), answer.trim());
  };
  return (
    <form className="editor" onSubmit={submit}>
      <Field label="Question">
        <input value={asked} maxLength={200} onChange={e => setAsked(e.target.value)} />
      </Field>
      <Field label="Answer" hint={hint}>
        <textarea rows={3} value={answer} maxLength={2000} placeholder="For example: The gym trainer is Ravi."
          onChange={e => setAnswer(e.target.value)} />
      </Field>
      <div className="actions">
        <button className="main" disabled={busy || !asked.trim() || !answer.trim()}>{save}</button>
        <button type="button" disabled={busy} onClick={onOther}>{other}</button>
      </div>
    </form>
  );
}

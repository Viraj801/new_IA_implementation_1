import { useState, type FormEvent } from 'react';
import { api, type ChatSummary } from './api';
import { useAction } from './ui';

/** The list beside the questions: a new chat, and the earlier chats of one space. */
export function Chats({ space, spaces, chats, open, busy, onSpace, onOpen, onChanged }: {
  space: string; spaces: string[]; chats: ChatSummary[]; open: string | null; busy: boolean;
  onSpace: (space: string) => void; onOpen: (chat: string | null) => void; onChanged: () => Promise<void>;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [shown, setShown] = useState(false);  // on a phone the list opens only when asked for
  const { busy: saving, run, result } = useAction();

  const choose = (chat: string | null) => {
    setEditing(null);
    setShown(false);
    onOpen(chat);
  };

  const remove = (item: ChatSummary) => {
    if (!confirm(`Delete the chat "${item.title}"? This cannot be undone.`)) return;
    void run(async () => {
      await api('DELETE', `/chats/${item.chat}?space=${encodeURIComponent(space)}`);
      if (item.chat === open) onOpen(null);
      await onChanged();
    });
  };

  const rename = (event: FormEvent<HTMLFormElement>, item: ChatSummary) => {
    event.preventDefault();
    const title = String(new FormData(event.currentTarget).get('title'));
    void run(async () => {
      await api('PUT', `/chats/${item.chat}`, { space, title });
      setEditing(null);
      await onChanged();
    });
  };

  return (
    <aside className={shown ? 'chats shown' : 'chats'}>
      <div className="row">
        <button className="main new-chat" disabled={busy} onClick={() => choose(null)}>+ New chat</button>
        <button className="show-chats" aria-expanded={shown} onClick={() => setShown(!shown)}>
          {shown ? 'Hide chats' : 'Chats'}</button>
      </div>
      <label className="field"><span>Knowledge space</span>
        <select value={space} disabled={busy} onChange={e => { setEditing(null); onSpace(e.target.value); }}>
          {spaces.map(name => <option key={name}>{name}</option>)}
        </select>
      </label>
      <nav aria-label="Recent chats">
        <h2>Recent chats</h2>
        {result}
        {chats.length === 0 && <small>Your chats in this space appear here.</small>}
        <ul>
          {chats.map(item => (
            <li key={item.chat} className={item.chat === open ? 'open' : undefined}>
              {editing === item.chat ? (
                <form onSubmit={event => rename(event, item)}
                  onKeyDown={event => event.key === 'Escape' && setEditing(null)}>
                  <input name="title" aria-label="Name of the chat" defaultValue={item.title}
                    required maxLength={80} autoFocus />
                  <div className="row">
                    <button className="link" disabled={saving}>Save</button>
                    <button type="button" className="link" onClick={() => setEditing(null)}>Cancel</button>
                  </div>
                </form>
              ) : <>
                <button className="chat-name" title={item.title} disabled={busy}
                  aria-current={item.chat === open ? 'true' : undefined}
                  onClick={() => choose(item.chat)}>{item.title}</button>
                {item.chat === open && <div className="row">
                  <button className="link" disabled={busy || saving}
                    onClick={() => setEditing(item.chat)}>Rename</button>
                  <button className="link" disabled={busy || saving}
                    onClick={() => remove(item)}>Delete</button>
                </div>}
              </>}
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  );
}

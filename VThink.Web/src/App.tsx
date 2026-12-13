import { useCallback, useEffect, useState } from 'react';
import { api, messageOf, session, type Me } from './api';
import { Account } from './Account';
import { Backup } from './Backup';
import { Chat } from './Chat';
import { Knowledge } from './Knowledge';
import { Models } from './Models';
import { People } from './People';
import { Questions } from './Questions';
import { Unanswered } from './Unanswered';
import { Sharing } from './Sharing';
import { SignIn } from './SignIn';
import { Message } from './ui';
import { Voice } from './Voice';

type Page = 'ask' | 'knowledge' | 'questions' | 'unanswered' | 'people' | 'voice' | 'model' | 'sharing' | 'backup' | 'account';

export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [needsSetup, setNeedsSetup] = useState(false);
  const [isPublic, setIsPublic] = useState(false);
  const [ready, setReady] = useState(false);
  const [problem, setProblem] = useState('');
  const [page, setPage] = useState<Page>('ask');

  const refresh = useCallback(async () => {
    try {
      setProblem('');
      const status = await api<{ needsSetup: boolean; isPublic: boolean }>('GET', '/status');
      setIsPublic(status.isPublic);
      setNeedsSetup(status.needsSetup);
      setMe(status.needsSetup ? null : await api<Me>('GET', '/me').catch(error => {
        if (error.status === 401) return null;
        throw error;
      }));
    } catch (error) {
      setProblem(messageOf(error));
    } finally {
      setReady(true);
    }
  }, []);

  const signedOut = useCallback(() => {
    setMe(null);
    setPage('ask');  // the next person must not land on this person's page
  }, []);

  useEffect(() => {
    session.onEnded = signedOut;
    void refresh();
  }, [refresh, signedOut]);

  if (!ready) return null;
  if (problem)
    return (
      <main className="centre">
        <Message kind="problem">{problem}</Message>
        <button onClick={refresh}>Try again</button>
      </main>
    );
  if (!me) return <SignIn needsSetup={needsSetup} isPublic={isPublic} onDone={refresh} />;

  const pages: [Page, string][] = [['ask', 'Ask']];
  if (me.isAdmin) pages.push(['knowledge', 'Knowledge'], ['questions', 'Questions'], ['unanswered', 'Unanswered'], ['people', 'People']);
  pages.push(['voice', 'Teach voice']);
  if (me.isAdmin) pages.push(['model', 'Model'], ['sharing', 'Sharing'], ['backup', 'Backup']);
  pages.push(['account', 'Account']);

  return (
    <>
      <header className="top">
        <strong className="brand">VThink.SI</strong>
        <nav aria-label="Pages">
          {pages.map(([name, label]) => (
            <button key={name} className="tab" aria-current={page === name ? 'page' : undefined}
              onClick={() => { setPage(name); void refresh(); }}>
              {label}
            </button>
          ))}
        </nav>
      </header>
      <main className={page === 'ask' ? 'wide' : undefined}>
        {page === 'ask' && <Chat me={me} onTeach={() => setPage('knowledge')} />}
        {page === 'knowledge' && <Knowledge />}
        {page === 'questions' && <Questions spaces={me.spaces} />}
        {page === 'unanswered' && <Unanswered spaces={me.spaces} />}
        {page === 'people' && <People me={me} />}
        {page === 'voice' && <Voice me={me} />}
        {page === 'model' && <Models />}
        {page === 'sharing' && <Sharing />}
        {page === 'backup' && <Backup />}
        {page === 'account' && <Account me={me} onSignedOut={signedOut} />}
      </main>
    </>
  );
}

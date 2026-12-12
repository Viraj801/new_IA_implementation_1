import { useEffect, useState } from 'react';
import type { VoiceResult } from './api';

/** A spoken answer. The script is shown instead whenever the answer could not be spoken. */
export function VoiceMessage({ voice, text, play }: { voice: VoiceResult; text: string; play?: boolean }) {
  const [url, setUrl] = useState('');
  const [gone, setGone] = useState(false);

  useEffect(() => {
    if (!voice.messageId) return;
    let address = '';
    let current = true;
    fetch(`/api/voice/messages/${voice.messageId}`)
      .then(reply => reply.ok ? reply.blob() : Promise.reject(new Error()))
      .then(sound => {
        if (!current) return;
        address = URL.createObjectURL(sound);
        setUrl(address);
      })
      .catch(() => current && setGone(true));
    return () => { current = false; URL.revokeObjectURL(address); };
  }, [voice.messageId]);

  if (!voice.messageId || gone)
    return <>
      <p>{text}</p>
      <div className="why">
        {gone ? 'This voice message is no longer stored.' : `Shown as script. ${voice.problem ?? ''}`}
        {!!voice.missing?.length && <> Words to record: <strong>{voice.missing.join(', ')}</strong></>}
      </div>
    </>;
  return (
    <div className="spoken">
      <audio controls autoPlay={play} src={url || undefined} aria-label="Voice message" />
      <details><summary>Show the script</summary><p>{text}</p></details>
    </div>
  );
}
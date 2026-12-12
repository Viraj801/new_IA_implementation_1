/** Recording and playing sound in the browser. Everything is turned into one plain format. */
const RATE = 24_000;
const LONGEST = 120;

export interface Recorder { stop: () => Promise<Blob>; cancel: () => void }

export async function startRecording(): Promise<Recorder> {
  if (!navigator.mediaDevices)
    throw new Error('Recording works only at http://localhost:8600 on this PC.');
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: false, autoGainControl: false, noiseSuppression: true },
    });
  } catch (error) {
    throw new Error((error as Error).name === 'NotFoundError'
      ? 'No microphone was found. Connect one, or choose a sound file.'
      : 'The browser may not use the microphone. Allow it next to the address bar and try again.');
  }
  const recorder = new MediaRecorder(stream, { audioBitsPerSecond: 128_000 });
  const parts: Blob[] = [];
  recorder.ondataavailable = event => parts.push(event.data);
  const finished = new Promise<Blob>(resolve => {
    recorder.onstop = () => {
      stream.getTracks().forEach(track => track.stop());
      resolve(new Blob(parts, { type: recorder.mimeType }));
    };
  });
  const stop = () => {
    if (recorder.state !== 'inactive') recorder.stop();
    return finished;
  };
  recorder.start();
  return { stop, cancel: () => void stop() };
}

/** Any sound the browser can open becomes one-channel 16-bit WAV. */
export async function toWav(source: Blob): Promise<Blob> {
  let sound: AudioBuffer;
  try {
    sound = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(await source.arrayBuffer());
  } catch {
    throw new Error('This sound file could not be opened. Use MP3, M4A, WAV, OGG or WEBM.');
  }
  if (sound.duration > LONGEST)
    throw new Error('A recording can be up to 2 minutes long. Cut a longer one into parts.');
  const data = new DataView(new ArrayBuffer(44 + sound.length * 2));
  const write = (place: number, text: string) =>
    [...text].forEach((letter, number) => data.setUint8(place + number, letter.charCodeAt(0)));
  write(0, 'RIFF');
  data.setUint32(4, 36 + sound.length * 2, true);
  write(8, 'WAVEfmt ');
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, RATE, true);
  data.setUint32(28, RATE * 2, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  write(36, 'data');
  data.setUint32(40, sound.length * 2, true);
  const channels = Array.from({ length: sound.numberOfChannels }, (_, n) => sound.getChannelData(n));
  for (let place = 0; place < sound.length; place++) {
    let value = 0;
    for (const channel of channels) value += channel[place]! / channels.length;
    data.setInt16(44 + place * 2, Math.max(-1, Math.min(1, value)) * 32767, true);
  }
  return new Blob([data], { type: 'audio/wav' });
}

let player: AudioContext | undefined;
let playing: AudioBufferSourceNode | undefined;
let loaded: { id: string; sound: AudioBuffer } | undefined;

/** Plays a saved recording, or one part of it. */
export async function playRecording(id: string, start = 0, end?: number): Promise<void> {
  player ??= new AudioContext();
  await player.resume();
  if (loaded?.id !== id) {
    const reply = await fetch(`/api/voice/recordings/${id}`);
    if (!reply.ok) throw new Error('The recording could not be played.');
    loaded = { id, sound: await player.decodeAudioData(await reply.arrayBuffer()) };
  }
  playing?.stop();
  playing = player.createBufferSource();
  playing.buffer = loaded.sound;
  playing.connect(player.destination);
  playing.start(0, start, end === undefined ? undefined : end - start);
}
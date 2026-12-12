"""Train the speech model of one voice, and compare it with the joined recordings.

Run: python -m AIEngine.voice.learn status
     python -m AIEngine.voice.learn train --voice 1
     python -m AIEngine.voice.learn compare --voice 1    a blind listening test
     python -m AIEngine.voice.learn use --voice 1        only after it won the test
     python -m AIEngine.voice.learn stop --voice 1       go back to joined recordings
"""
import argparse
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch

from ..config import data_root
from ..errors import VoiceError
from ..neural_network.optimizer import Adam, learning_rate
from . import audio, spectrum
from .speech_model import PAUSE, Example, SpeechModel
from .speech_text import spoken
from .store import VoiceStore

LEAST_MINUTES = 20
LONGEST = 600   # frames in one example
GAP = 4         # frames; a longer silence between words becomes a pause
PAIRS = 10      # questions in the listening test
NEEDED = 8      # wins needed; a coin would reach this only about 1 time in 18
BATCH = 8


def examples(voices: VoiceStore, voice: int) -> tuple[list[Example], list[Example], float]:
    """Training and held-out examples from checked recordings, and the minutes of speech."""
    train, held, frames = [], [], 0
    for number, (key, recording) in enumerate(sorted(voices.recordings(voice).items())):
        if not recording["checked"]:
            continue
        sound = audio.read_wav(voices.recording_path(voice, key).read_bytes())
        found = cut(recording["words"], spectrum.mel(sound))
        frames += sum(sum(example.frames) for example in found)
        (held if number % 10 == 9 else train).extend(found)
    return train, held, frames / 6000


def cut(words: list[dict], picture: np.ndarray) -> list[Example]:
    result, said, lengths, begin = [], [], [], None

    def finish(end):
        if said:
            result.append(Example(list(said), list(lengths), picture[begin:end]))
        said.clear()
        lengths.clear()

    place = 0
    for word in words:
        start = max(round(word["start"] / audio.HOP), place)
        end = min(round(word["end"] / audio.HOP), len(picture))
        if end - start < 3:  # no room for this word, so leave it out
            finish(place)
            continue
        if said and (start - place > 40 or sum(lengths) + end - start > LONGEST):
            finish(place)
        if not said:
            begin = start
        elif start - place > GAP:
            said.append(PAUSE)
            lengths.append(start - place)
        else:  # share out a tiny gap, so that no frame is lost
            start = place
        said.append(word["key"])
        lengths.append(end - start)
        place = end
    finish(place)
    return result


def train(voices: VoiceStore, voice: int, steps: int, least_minutes: float = LEAST_MINUTES,
          threads: int = 2, say=print) -> dict:
    learned, held, minutes = examples(voices, voice)
    if minutes < least_minutes or not held:
        raise VoiceError(f"This voice has {minutes:.1f} minutes of checked speech. A speech model "
                         f"needs at least {least_minutes:.0f}. Until then, joined recordings "
                         "sound better.")
    torch.set_num_threads(threads)
    letters = "".join(sorted({PAUSE, *(letter for e in learned + held for w in e.words
                                       for letter in w)}))
    every = np.concatenate([example.picture for example in learned])
    mean, spread = every.mean(axis=0), every.std(axis=0) + 1e-3
    model = SpeechModel(letters, mean, spread)
    adam, random_ = Adam(model.params), random.Random(0)
    learned.sort(key=lambda example: sum(example.frames))
    groups = [learned[n:n + BATCH] for n in range(0, len(learned), BATCH)]
    folder = voices.model_folder(voice)
    best, started = float("inf"), time.time()
    for step in range(1, steps + 1):
        loss = _loss(model, random_.choice(groups))
        loss.backward()
        adam.step(learning_rate(step, steps, 2e-3, 200))
        if step % 250 == 0 or step == steps:
            with torch.no_grad():
                check = float(np.mean([float(_loss(model, held[n:n + BATCH]))
                                       for n in range(0, len(held), BATCH)]))
            left = (time.time() - started) / step * (steps - step) / 60
            say(f"step {step} of {steps}, error {float(loss.detach()):.3f}, on unheard speech {check:.3f}, "
                f"about {left:.0f} minutes left")
            if check < best:
                best = check
                model.save(folder, {"steps": step, "error": check, "minutes": round(minutes, 1)})
    return {"error": best, "minutes": minutes}


def _loss(model: SpeechModel, group: list[Example]) -> torch.Tensor:
    drawn, times = model.run(group)
    total, count = torch.zeros(()), 0
    for row, example in enumerate(group):
        target = torch.from_numpy((example.picture - model.mean) / model.spread)
        total = total + (drawn[row, :len(target)] - target).abs().sum() / spectrum.BANDS
        count += len(target)
    lengths = torch.cat([times[row, :len(example.frames)] - torch.log(torch.tensor(
        example.frames, dtype=torch.float)) for row, example in enumerate(group)])
    return total / count + 0.2 * (lengths ** 2).mean()


def compare(voices: VoiceStore, voice: int, play, ask) -> dict:
    """Play sentences both ways in a hidden random order and count which one is preferred.

    The sentences are built from phrases of different recordings, as in real answers. Playing
    one whole recording would test nothing: no model sounds better than the person.
    """
    model, info = SpeechModel.load(voices.model_folder(voice))
    texts = sentences(voices, voice)
    if len(texts) < PAIRS:
        raise VoiceError("Record more sentences first. The test needs 10 different ones.")
    wins = 0
    for number, text in enumerate(texts[:PAIRS], 1):
        words = spoken(text).words
        pieces, _ = voices.plan(voice, words)
        pair = [voices.render(voice, words, pieces), model.speak(words)]
        # The same loudness, because louder sound always seems better.
        pair = [sound * 0.06 / max(np.sqrt(np.mean(sound ** 2)), 1e-6) for sound in pair]
        order = random.SystemRandom().sample([0, 1], 2)
        while (choice := ask(f"{number} of {PAIRS}: {text}\n"
                             "1 = first is better, 2 = second is better, Enter = play again: ",
                             lambda: [play(pair[kind]) for kind in order])) not in ("1", "2"):
            pass
        wins += order[int(choice) - 1] == 1
    result = {"wins": wins, "of": PAIRS, "passed": wins >= NEEDED}
    model.save(voices.model_folder(voice), {**info, "test": result})
    return result


def sentences(voices: VoiceStore, voice: int) -> list[str]:
    """New sentences that join the start of one recording with the end of another."""
    said = [[w["key"] for w in r["words"]] for r in voices.recordings(voice).values()
            if r["checked"] and len(r["words"]) >= 4]
    random.Random(0).shuffle(said)
    return [" ".join(a[:len(a) // 2][:6] + b[len(b) // 2:][:6])
            for a, b in zip(said, said[1:])]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m AIEngine.voice.learn", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    for name in ("train", "compare", "use", "stop"):
        command = commands.add_parser(name)
        command.add_argument("--voice", type=int, required=True, help="number shown by status")
        if name == "train":
            command.add_argument("--steps", type=int, default=12_000)
    args = parser.parse_args()
    voices = VoiceStore(data_root())
    try:
        if args.command == "status":
            for found in voices.voices():
                minutes = examples(voices, found["voiceId"])[2]
                print(f"voice {found['voiceId']}: {found['name']}, {minutes:.1f} of "
                      f"{LEAST_MINUTES} minutes of checked speech")
        elif args.command == "train":
            print(train(voices, args.voice, args.steps))
        elif args.command == "compare":
            result = compare(voices, args.voice, _play, _ask)
            print(f"The speech model was better in {result['wins']} of {result['of']}. "
                  + ("It may be used now." if result["passed"] else "Keep the joined recordings."))
        else:
            voices.use_model(args.voice, args.command == "use")
            print("Done")
        return 0
    except VoiceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def _play(sound: np.ndarray) -> None:
    import winsound
    winsound.PlaySound(audio.wav_bytes(sound), winsound.SND_MEMORY)
    time.sleep(0.6)


def _ask(text: str, play) -> str:
    play()
    return input(text).strip()


if __name__ == "__main__":
    sys.exit(main())

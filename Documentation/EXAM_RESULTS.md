# VThink.SI: Exam results

## Model `qkey-0.1`, 2026-12-13

Since doc-v1.10 this model is called `vthink-0.1`. It is the same model.

Our own model, 3.49 million numbers, trained from zero on this PC. The exam has 60 questions with an answer in the files and 60 without. It was written before training and was used once, after all settings were chosen with the practice questions.

| | Correct answers | Wrong sentence | Wrongly refused | Correct refusals |
|---|---|---|---|---|
| English | 19 of 20 | 1 | 0 | 18 of 20 |
| Hindi | 17 of 20 | 3 | 0 | 15 of 20 |
| Hinglish | 19 of 20 | 1 | 0 | 16 of 20 |
| **All** | **55 of 60 (92%)** | 5 | 0 | **49 of 60 (82%)** |
| Target | 80%: **met** | | | 95%: **missed** |
| Search only, no model | 60 of 60 | 0 | 0 | 42 of 60 |

What this means:

- When the files do not have the answer, the bot still shows an approved sentence about a similar subject in about 1 of 5 cases. It is a real sentence from a file, but it does not answer the question. **People should read the source.**
- The model refuses better than search alone (49 against 42) but chooses the sentence worse (55 against 60). Counting both, 104 of 120 against 102 of 120, the model adds little so far.
- With 60 questions of each kind, small differences can be chance.
- The exam files are short and clear. Real files can give lower scores.
- After looking at the mistakes, nothing was changed to improve this score.

The next model must be improved with new practice questions, never with the exam. Its mistakes have now been seen, so a fair test of the next model also needs new exam questions, written before that training.

### The same model after doc-v1.9

Counting the file name for every section changed the search, so the exam was run again to look for harm: 55 of 60 correct answers, as before, and 52 of 60 correct refusals (87%). The target of 95% is still missed. This second result is less trustworthy, because the mistakes of the first run had been seen. No setting was changed because of it.

## Acceptance check with the real model

The real API, login database, engine and model ran together on temporary files and accounts: 36 of 37 checks passed. The other one was `lift ki service kab hoti hai`, which was refused although the file had the answer. The same question in English was answered.

| Blueprint acceptance point | Result |
|---|---|
| Upload a PDF and an image; text is read | Passed |
| Valid `.qkb` bundle with manifest and checksums | Passed; a damaged bundle was refused |
| Copy a bundle to another drive, import and activate it | Passed, C: to D: and back |
| The answer names its source | Passed |
| No evidence gives the no-answer message | Passed for the 4 questions tried; the exam above gives the real rate |
| A user cannot change knowledge by chat or API | Passed |
| Removing one bundle keeps the model and other bundles | Passed |
| The search index can be rebuilt | Passed, after fixing a fault: when the index folder was deleted while the program ran, the next change failed |
| Text works before voice | Passed |
| No cloud service or remote database | Passed. Internet connections were blocked inside the engine, and it tried none. The PC itself was not disconnected |

Also passed: text in a file could not give orders, files that disagree were both shown, spaces stayed separate, and MySQL held only login and access data.

Through the website API, an answer took 0.03 seconds in the middle case and 0.22 seconds at most. The engine used up to 287 MB of memory.

Not checked here: real personal or company files, and speaking with a person's voice.

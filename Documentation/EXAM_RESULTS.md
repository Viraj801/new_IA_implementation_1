# VThink.SI: Exam results

## Model `vthink-0.2`, 2026-12-13

**Both targets were missed, and the model is no clear improvement. `vthink-0.1` stays in use.**

It continued from `vthink-0.1` with new examples in which the answer is missing (247,537 examples, 2 rounds, about 5 hours). A short trial before it lost more correct answers than the rule of 3 points allowed. The administrator was told this and approved the full training anyway.

The exam is new (`exam-2`): 60 questions with an answer in the files and 60 without. It was written before the training examples. Each model took it once, with settings chosen earlier from practice questions only.

| `vthink-0.2` | Correct answers | Wrong sentence | Wrongly refused | Correct refusals |
|---|---|---|---|---|
| English | 11 of 20 | 0 | 9 | 18 of 20 |
| Hindi | 15 of 20 | 2 | 3 | 16 of 20 |
| Hinglish | 8 of 20 | 1 | 11 | 20 of 20 |
| **All** | **34 of 60 (57%)** | 3 | 23 | **54 of 60 (90%)** |
| Target | 80%: **missed** | | | 95%: **missed** |
| Search only, no model | 42 of 60 | 2 | 16 | 53 of 60 |

| `vthink-0.1`, same exam | Correct answers | Wrong sentence | Wrongly refused | Correct refusals |
|---|---|---|---|---|
| English | 15 of 20 | 1 | 4 | 13 of 20 |
| Hindi | 18 of 20 | 2 | 0 | 13 of 20 |
| Hinglish | 14 of 20 | 3 | 3 | 16 of 20 |
| **All** | **47 of 60 (78%)** | 6 | 7 | **42 of 60 (70%)** |
| Search only, no model | 50 of 60 | 4 | 6 | 33 of 60 |

What this means:

- **The better refusals of 0.2 come mostly from a stricter setting, not from better understanding.** On the 168 practice questions, both models set to refuse at least 95% gave 56 of 84 correct answers: 0.2 refused 95% and 0.1 refused 96%. This setting of 0.1 was only calculated, not saved, and not tried on the exam.
- With its own setting, 0.2 gave fewer correct answers than search alone (34 against 42) for about the same refusals (54 against 53).
- `vthink-0.1` scored lower on this exam than on the first one (78% and 70%, against 92% and 82%). The first exam was easier, or kinder by chance. The new numbers are a more careful guide.
- The self-test during training barely moved after the first 2,000 of 15,472 steps, except for everyday rules made by our own generator (55% to 96% answered). That gain did not carry over to the exam. More of the same training is unlikely to help.
- The mistakes were not looked at, and no setting was changed after the exam.

## Both models with the same strictness (doc-v1.17), 2026-12-13

Both settings were chosen by the same rule with practice questions: at least 90% refused.

| | Practice: correct | Practice: refused | `exam-2`: correct | `exam-2`: wrong sentence | `exam-2`: refused |
|---|---|---|---|---|---|
| `vthink-0.1`, in use | 67 of 84 | 76 of 84 | 42 of 60 | 5 | 49 of 60 |
| `vthink-0.2`, can be chosen | 64 of 84 | 77 of 84 | 42 of 60 | 4 | 49 of 60 |

- The two models are equally good here. 0.2 was better in English (16 of 20 correct, against 13), and 0.1 in Hinglish (12 against 10) and Hindi (17 against 16). Such small differences can be chance.
- `exam-2` had been used before for both models, so this is less trustworthy than a first result.
- Setting of `vthink-0.2`: `model 1.0, coverage 8, least 5.0, least_coverage 0.5, search_only_coverage 0.6`.

## `vthink-0.1` made stricter (doc-v1.16), 2026-12-13

The same model with a stricter setting. The setting in use is the middle row.

| Setting | Practice: correct | Practice: refused | `exam-2`: correct | `exam-2`: wrong sentence | `exam-2`: refused |
|---|---|---|---|---|---|
| Before | 71 of 84 | 72 of 84 | 47 of 60 (78%) | 6 | 42 of 60 (70%) |
| **At least 90% refused, in use** | 67 of 84 | 76 of 84 | **42 of 60 (70%)** | 5 | **49 of 60 (82%)** |
| At least 95% refused, given up | 56 of 84 | 81 of 84 | 31 of 60 | 3 | 53 of 60 |

- Both targets (80% and 95%) are still missed.
- On the exam, the bot now refuses 7 more questions that the files cannot answer, and loses 5 correct answers.
- At 95%, only 4 of 20 English exam questions were answered correctly. The practice questions showed the same weakness (13 of 30, against 24 before), and the setting in use was chosen with them.
- `exam-2` has now been used three times for this model, and its result for 95% was known when 90% was chosen. The numbers are therefore less trustworthy than a first result. The next model needs a new exam.
- Earlier setting, to put it back: `model 1.0, coverage 2, least 1.0, least_coverage 0.4, search_only_coverage 0.4`. Setting in use: `model 1.0, coverage 8, least 6.5, least_coverage 0.4, search_only_coverage 0.6`.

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

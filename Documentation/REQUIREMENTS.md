# VThink.SI: Requirements

**Version:** doc-v1.17 | **Date:** 2026-12-13

VThink.SI answers questions only from files an administrator has approved. The full original text is in [blueprint/](blueprint/QKey_AI_Architecture_Workflow_and_Requirements.pdf).

## Functional requirements

| ID | Requirement |
|---|---|
| FR-01 | An admin can upload, inspect, activate, deactivate, update and delete knowledge |
| FR-02 | Inputs: PDF, scanned PDF, images, Word, Excel, other supported Office files, Markdown |
| FR-03 | Extract text and metadata, use OCR for scans, keep file and page or sheet references |
| FR-04 | Store files, indexes, models, chats and audio on the configured SSD path |
| FR-05 | Create, validate, version, export, import, back up, restore and remove `.vkb` bundles |
| FR-06 | Search active bundles and return passages with sources |
| FR-07 | Answer only from retrieved, approved passages |
| FR-08 | With no evidence, say: "I don't have this information in my approved knowledge base." |
| FR-09 | Exactly two answer formats: text/script and voice message |
| FR-10 | Train, evaluate, version, save, load and roll back our own model |
| FR-11 | Record bundle changes, processing status, sources, answer status and admin actions |
| FR-12 | Only permitted administrators can change knowledge |

## Core rules

- The model starts from random weights. No pretrained weights, pretrained tokenizer or outside AI service.
- Adding or deleting a document does not retrain the base model.
- Questions and answers work without internet.

## Decisions: model, voice and languages (doc-v1.1)

- **Every answer shown is the output of our own model.** The bot never presents a plain search result as the model's answer.
- The model may only write words that continue text in the retrieved evidence, so it cannot invent facts.
- **The voice is taught from people's recordings.** Anyone the admin invites can record. Each person has a separate voice profile, gives consent and can have it deleted. No Windows or other outside voice is used.
- Recordings teach the voice, not facts. Each recording needs matching text.
- Languages: English, Hindi and Hinglish.
- Offline Tesseract OCR is allowed, only for reading images.
- Several technologies may be used where each is the best fit.
- Use cases: personal, organisation, company and expert. Each has its own knowledge space, and search never crosses spaces.

## Decisions: storage (doc-v1.2)

This changes the blueprint's "no database server" rule for login only.

| MySQL `vthink_auth` | Local SSD `C:\VThinkData` |
|---|---|
| Users and password hashes | Original files, extracted text, `.vkb` bundles |
| Roles | Search index, tokenizer, model checkpoints |
| Which user may use which knowledge space (IDs only) | Conversations, voice recordings, audio answers |
| Login sessions and login history | Knowledge change log |

- No document text, question, answer or recording is written to MySQL.
- On this PC only C: is an SSD. Backups go to D:, which is a separate hard disk.

## Decisions: name (doc-v1.5)

- The product is called **VThink.SI**. Its earlier name was QKey AI, which the blueprint still uses.
- Technical names stayed the same until doc-v1.10, see below.

## Decisions: services and team (doc-v1.6)

- A group of people must be able to build and manage the product together.
- The product is divided into services. Each has one job, one owner, its own data, its own tests and a written API contract.
- The services are Gateway, Identity, Knowledge, Answer, Voice and Backup. Training is a separate job.
- All earlier decisions stay: our own model, local data on the SSD, and MySQL for login only.
- The move happens step by step, and the product works after every step. See [TEAM.md](TEAM.md).
- One person builds it now, and six or more may join later (doc-v1.7). Borders, contracts and checks are made first. Services are taken out as people join.

## Decisions: private shared network (doc-v1.8)

- Approved knowledge and finished models may be shared between PCs. Chats, voices, accounts and keys never are.
- Only invited people, on the same Wi-Fi. Sharing is off until an administrator turns it on.
- Every change to knowledge is signed and linked to the change before it. Changed or unsigned knowledge is not used.
- No public blockchain, coin or mining, because private data must stay private and a person must be able to delete their voice.
- This changes the earlier rule "this PC only" for the sharing service alone. The website stays on this PC, unless it is opened to the local network (doc-v1.14) or to the internet (doc-v1.13). See [NETWORK.md](NETWORK.md).

## Decisions: documentation (doc-v1.4)

Your command -> new document version -> tag -> implement -> record the result.

- A command that changes requirements creates the next `doc-vX.Y` tag. Questions do not.
- A finished build stage gets a `stage-N` tag.
- Runtime data, passwords and recordings are never committed to Git.

## Decisions: topics and sections (doc-v1.9)

People often type a topic, such as "technical skills" or "about Viraj", and not a full question.

- A topic gets the **whole matching section** of an approved file. A question such as "when", "where" or "how many" still gets one exact sentence.
- A section matches by its heading. The name of the file or its title alone gets the beginning of that file.
- If several sections match equally, our model chooses one. If only one matches, its heading decides. The text is copied from the file, and the source is shown.
- If no heading matches, the normal question steps apply, including "I don't have this information".
- Headings in PDF files are recognised by capital letters or larger letters. Files taught before this change must be taught again to get headings.

## Decisions: technical names (doc-v1.10)

"QKey" is replaced by "VThink" everywhere, also in technical names and stored data.

| Before | Now |
|---|---|
| `QKeyAI.API`, `QKeyAI.API.Tests`, `QKeyAI.Web` | `VThink.API`, `VThink.API.Tests`, `VThink.Web` |
| `C:\QKeyAIData` | `C:\VThinkData` |
| `%LOCALAPPDATA%\QKeyAI` | `%LOCALAPPDATA%\VThink` |
| MySQL `qkey_ai_auth`, user `qkey_ai` | `vthink_auth`, user `vthink` |
| `.qkb` bundles | `.vkb` bundles |
| Model `qkey-0.1` | `vthink-0.1` |

- Data is **copied** to the new names and checked. The old folder, keys and database are removed only when the administrator asks for it.
- Old `.qkb` bundles and old backups can still be opened. Only new names are written.
- The blueprint, old document versions, old command log rows, exam records and people's own files and chats keep the old name.

## Decisions: corrected questions, expected questions and prepared answers (doc-v1.11)

**Correction of the question**

- Spelling and simple grammar of a typed question are corrected before the search, in English, Hindi and Hinglish.
- The corrected question is shown, with a button to ask exactly what was typed. A wrong correction must never be hidden.
- A word changes only if it is unknown and one word from the approved files is clearly the closest. Numbers never change.
- Answers are never corrected. They stay word for word as in the approved file.
- It uses our own rules and a word list made from our own training text, not an outside service. It is not a complete grammar checker.

**Expected questions and prepared answers**

- VThink.SI prepares questions that people are likely to ask, from the headings and sentences of the active files.
- Our own model answers each one. A question is kept only if the model answers it from the place the question was made from.
- People see these questions on the Ask page, and related ones when an answer was refused. They see only questions from spaces they may use.
- The administrator sees each question with its prepared answer and source, and can hide it or add a question.
- When the files or the model change, everything is prepared again. Pressing a question always asks the model again, so an old answer is never shown.

## Decisions: basic replies and teaching from a question (doc-v1.12)

**Basic replies in every space**

- A greeting, "who are you", "what can you do", "thanks" and "bye" get a short friendly reply in English, Hindi or Hinglish. "Hi" is answered with "How can I help you?", the names of the files in that space, and questions to press.
- These replies are fixed sentences, not output of the model, and show no source. They are the only exception to the rule of doc-v1.1, and they never state a fact from a file.
- Only a message that is nothing but a greeting gets such a reply. A real question always goes to the approved files.

**Teach me**

- When the files do not answer a question, the bot says so and offers **Teach me**: anyone who may use that space can write the missing answer.
- What a person writes is only a suggestion. It is never used for answers until an administrator has checked, corrected if needed, and approved it. FR-12 stays as it is.
- An administrator who writes the answer approves it at the same time.
- An approved answer becomes normal knowledge of that space, with the question as its heading. It is in the signed history and can be turned off, replaced or deleted. Teaching the same question again replaces the old answer.
- Suggestions are stored on the local SSD, not in MySQL.

## Decisions: public website and phones (doc-v1.13)

- VThink.SI can be opened from any phone or PC on the internet, after signing in. This is **off** until the administrator turns it on, and can be turned off at once.
- Nobody can create an account alone. The administrator creates every account and chooses its spaces.
- The program and all data stay on this PC. The site works only while this PC is on, awake and connected.
- The connection uses Tailscale Funnel, an outside service. It passes encrypted traffic on and needs the administrator's own Tailscale account. Questions, answers and the AI itself use no outside service, and still work without internet on this PC.
- Public visitors use a separate entrance with stricter rules:
  - **No administration.** Administrator accounts cannot sign in there, and set-up is closed. Knowledge, people, models and backups are managed only on this PC.
  - Only encrypted connections, only the one public address, and fewer attempts per minute.
  - Wrong passwords for an administrator are not counted there, so strangers cannot lock the administrator out.
- On a phone, the page can be added to the home screen. There is no separate phone app.
- The source code is not published by this decision.

## Decisions: website on the local network (doc-v1.14)

- Phones and PCs on the same Wi-Fi or cable network can open the website and sign in. This replaces the internet as the way to reach VThink.SI from other devices. The internet entrance of doc-v1.13 stays in the program, but closed.
- It is **off** until the administrator runs `scripts\lan.ps1 -On`, and `-Off` closes it. No outside service is used, and no internet is needed.
- The program and all data stay on this PC, which must be on and awake.
- Only encrypted connections. This PC makes its own certificate, which no outside company confirms, so every device shows a warning the first time. Without encryption, anyone on the Wi-Fi could read passwords.
- Visitors get the same stricter rules as from the internet: no administration, no administrator sign-in, no set-up, and fewer attempts per minute.
- Only devices with a private address on the same network. Windows must call the network **Private**; on public networks the firewall keeps the door shut.

## Decisions: separate chats (doc-v1.15)

- Each person has separate chats in every knowledge space, as in other chat programs. **New chat** starts an empty one.
- A list beside the questions shows the recent chats of the chosen space, newest first. A chat can be opened, continued, renamed and deleted.
- A chat is named after its first real question, not after a greeting.
- Only the person who wrote a chat can see, rename or delete it. As before, administrators see refused questions without names.
- Deleting removes the questions, answers and voice messages of that chat from the SSD, and its refused questions from the **Unanswered** list. Backups made earlier still hold them. Suggestions sent with **Teach me** stay.
- Questions asked before this version appear together as one chat named "Earlier questions".
- Every question is still answered on its own from the approved files. The model does not remember earlier questions of the chat, so "and on Sunday?" does not work as a follow-up.
- Chats stay on the local SSD, not in MySQL.

## Decisions: a stricter bot (doc-v1.16)

- `vthink-0.1` stays the model in use. `vthink-0.2` is not used, because it was no clear improvement.
- The bot must be surer before it answers. A wrong answer is worse than "no answer", so it is accepted that it refuses more questions, also some that the files do answer.
- The setting is chosen with the practice questions only: at least 90% of the unanswerable ones refused, then the most correct answers. 95% was tried first and given up: the bot then answered only 13 of 30 English practice questions, against 24 before. The target for a future model stays 95%.
- The earlier setting is written down in EXAM_RESULTS.md, so it can be put back.
- Topics such as "technical skills", greetings and **Teach me** work as before.

## Decisions: both models can be tried (doc-v1.17)

- `vthink-0.2` is added to the **Model** page, so the administrator can use it and compare it with `vthink-0.1`. This replaces "`vthink-0.2` is not used" of doc-v1.16.
- `vthink-0.1` stays in use until the administrator chooses another model. Switching changes the answers for everyone, and one press goes back.
- `vthink-0.2` gets its setting by the same rule as `vthink-0.1`: at least 90% of the unanswerable practice questions refused.
- `vthink-0.1-language` only learned language. It cannot answer questions and cannot be chosen.

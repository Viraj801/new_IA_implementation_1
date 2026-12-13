# VThink.SI: Services

**Version:** doc-v1.12 | **Date:** 2026-12-13

This is the target design. Paths marked * already exist in the present program under a similar name. The exact requests of today are in `contracts/`, see [TEAM.md](TEAM.md).

## Rules for every service

| Topic | Rule |
|---|---|
| Address | `http://127.0.0.1:<port>/v1/...`, this PC only |
| Key | Every request carries `X-Service-Key`. Each service has its own key, made new at every start |
| Who is asking | `X-User-Id` and `X-User-Role`, set only by the Gateway and passed on between services |
| Tracing | `X-Request-Id`, made by the Gateway, passed on and written in every log line |
| Errors | `{"error": "message for people", "code": "machine_name"}` with a correct HTTP status |
| Health | `GET /health` = running. `GET /ready` = able to work now |
| Waiting | Each call has a time limit: 5 seconds normally, 60 for speaking, 60 minutes for reading files |
| Logs | Time, request ID, path, status and duration. Never questions, answers, passwords or keys |
| Changes | Adding a field is allowed. Removing or renaming one needs `/v2`, and `/v1` stays until nobody uses it |

## 1. Gateway (C#, port 8600)

**Job:** the only door. Serves the web pages, checks the session and access, limits requests, and passes them on.
**Owns:** no data. **Calls:** every service.

The browser uses `/api/...`. The Gateway adds the user number itself, so nobody can ask for another person's data. It checks access to the knowledge space before passing on a question.

## 2. Identity (C#, port 8610)

**Job:** who a person is and what they may do.
**Owns:** MySQL `vthink_auth`. **Calls:** nothing.

| Request | Purpose |
|---|---|
| `POST /v1/sessions` * | Sign in |
| `POST /v1/sessions/check` | For the Gateway: session key to user, role and spaces |
| `DELETE /v1/sessions/current` * | Sign out |
| `POST /v1/setup` * | Create the first administrator |
| `GET POST PUT /v1/users` * | Manage people |
| `POST /v1/users/{id}/password` * | Set a password |

## 3. Knowledge (Python, port 8620)

**Job:** turn files into approved, searchable knowledge.
**Owns:** `Knowledge/`, `SearchIndex/`, `Working/`. **Calls:** nothing.

| Request | Purpose |
|---|---|
| `POST /v1/drafts` * | Read uploaded files, with OCR if needed |
| `GET PUT DELETE /v1/drafts/{id}` * | Check and correct text |
| `POST /v1/drafts/{id}/approve` * | Build and activate a bundle |
| `GET /v1/bundles` *, `POST /v1/bundles/{id}/{action}` * | List, turn on or off, roll back |
| `POST /v1/bundles/import` *, `GET /v1/bundles/{id}/export` * | Move bundles |
| `GET PUT /v1/spaces/{space}/synonyms` * | Words with the same meaning |
| `POST /v1/search` | Space and question to passages, with source and coverage |
| `GET /v1/spaces/{space}/passages` | All active passages, for voice suggestions |

## 4. Answer (Python, port 8630)

**Job:** question to answer, using only evidence.
**Owns:** `Conversations/`. **Reads:** the active model in `Models/`. **Calls:** Knowledge, Voice.

| Request | Purpose |
|---|---|
| `POST /v1/ask` * | Question, space, format (`script` or `voice`) and chat to answer and sources. Without a chat, a new one starts |
| `GET /v1/chats` * | One person's chats in one space |
| `PUT DELETE /v1/chats/{chat}` * | Rename or delete one of them |
| `GET /v1/history` * | The messages of one chat |
| `GET /v1/spaces/{space}/unanswered` * | Refused questions, without names |
| `POST /v1/suggestions` * | A person's answer to a refused question |
| `GET /v1/spaces/{space}/suggestions` *, `POST /v1/spaces/{space}/teach` *, `POST /v1/spaces/{space}/dismiss` * | Check, approve or reject suggestions. Approving uses Knowledge |
| `GET /v1/expected` * | Questions the files of one space can answer |
| `GET POST /v1/spaces/{space}/questions` * | The same with prepared answers; hide or add a question |
| `GET /v1/models` *, `POST /v1/models/activate` * | List the model versions and choose one |

Knowledge does not answer: reply 503, never guess. Voice does not answer: return the script with the reason.

## 5. Voice (Python, port 8640)

**Job:** learn a voice from recordings and speak answers.
**Owns:** `Audio/`. **Calls:** Knowledge.

| Request | Purpose |
|---|---|
| `GET POST DELETE /v1/voices/me` * | A person's own voice and consent |
| `POST /v1/voices/me/recordings` * | Add a recording with its words |
| `GET /v1/voices/me/suggestions` * | Sentences worth recording |
| `GET /v1/voices` *, `POST /v1/voices/{id}/use` * | Administrator chooses the voice |
| `POST /v1/speak` | Text to a voice message, or the words that are missing |
| `GET /v1/messages/{id}` * | Play a voice message |

## 6. Backup (Python, port 8650)

**Job:** encrypted copies on another disk, and restoring them.
**Owns:** backup settings and the key. **Calls:** Identity, Knowledge, Answer, Voice.

| Request | Purpose |
|---|---|
| `GET /v1/backups` *, `POST /v1/backups` * | List, and back up now |
| `PUT /v1/settings` *, `POST /v1/key` * | Folder, schedule and recovery key |

Every service that owns data offers `GET /v1/backup-copy`: a complete copy made at one moment. Backup does not need to know what is inside. Answer also hands over the saved models, because Training is not running at that time.

## 7. Network (Python, port 8660; other PCs use 8602)

**Job:** share spaces with invited PCs on the same Wi-Fi. See [NETWORK.md](NETWORK.md).
**Owns:** its settings and `Models/shared/`. **Calls:** Knowledge, which keeps the bundles and the signed history. It adds received models to `Models/`.

| Request | Purpose |
|---|---|
| `GET /v1/status` *, `PUT /v1/sharing` * | State, turn on or off |
| `POST /v1/invitations` *, `POST /v1/invitations/{id}/accept` * | Invite and accept a person |
| `POST /v1/join` *, `POST /v1/join/agree` * | Join another PC's space |
| `PUT /v1/spaces/{space}/members/{key}` * | Change or remove a member |
| `POST /v1/spaces/{space}/models` *, `DELETE /v1/spaces/{space}/models/{fingerprint}` * | Share a finished model, or stop |

Today it runs inside the AI engine, like the other Python areas.

## Training (Python, a job)

**Job:** train, test and save a model version. Runs by command, and not at all in daily use.
**Owns:** `Models/`. It writes complete versions only, and so does Network for received ones. Answer loads a version after checking its checksums.

## Shared libraries

Shared code is kept small, because a change here affects everyone. It needs two reviewers.

| Library | Contents today | Used by |
|---|---|---|
| `vthink_service` | key check, errors, health, logging, safe file writing | all Python services |
| `vthink_text` | `retrieval/words.py`, sentence splitting from `ingestion/passages.py` | Knowledge, Answer, Voice |
| `vthink_model` | `neural_network/`, `tokenizer/`, `inference/prompt.py` | Answer, Training, Voice |

## Example: a question with a voice answer

```
Browser   -> Gateway    POST /api/ask
Gateway   -> Identity   who is this, and which spaces?      not allowed -> 403
Gateway   -> Answer     POST /v1/ask
Answer    -> Knowledge  POST /v1/search                     best passages
Answer                  our model chooses a sentence or "no answer", then the support check
Answer    -> Voice      POST /v1/speak                      words missing -> script
Answer                  saves the chat
Gateway   -> Browser    answer, source and voice message number
```

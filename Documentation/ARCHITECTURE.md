# VThink.SI: Architecture

**Version:** doc-v1.10 | **Date:** 2026-12-13

VThink.SI is being divided into small services, so that several people can work at the same time. Each service has one job, one owner, its own data and its own tests.

- What each service does and how to call it: [SERVICES.md](SERVICES.md)
- Sharing between invited PCs: [NETWORK.md](NETWORK.md)
- Who does what, and how the team works: [TEAM.md](TEAM.md)

## Target: services

```
                         Browser  (React pages)
                                  |
                                  v   http://localhost:8600
                 +------------------------------------+
                 |  GATEWAY  (C#)                     |
                 |  the only door: session, access,   |
                 |  request limits, web pages         |
                 +--+--------+--------+--------+---+--+
                    |        |        |        |   |
        +-----------+        |        |        |   +-------------+
        v                    v        v        v                 v
 +-------------+   +--------------+ +-------------+ +-----------+ +------------+
 | IDENTITY    |   | KNOWLEDGE    | | ANSWER      | | VOICE     | | BACKUP     |
 | C#   :8610  |   | Python :8620 | | Python :8630| | Py  :8640 | | Py  :8650  |
 | people,     |   | files, OCR,  | | our model,  | | recordings| | encrypted  |
 | roles,      |   | bundles,     | | evidence,   | | speaking  | | copies     |
 | sessions    |   | search       | | chats       | |           | |            |
 +------+------+   +------+-------+ +------+------+ +-----+-----+ +-----+------+
        |                 |                |              |             |
        v                 v                v              v             v
     MySQL          Knowledge/        Conversations/    Audio/      other disk
   login only       SearchIndex/      Models/ (reads)
                    Working/               ^
                                           |
                                  +--------+---------+
                                  | TRAINING (Python)|   a job, not a service:
                                  | writes Models/   |   runs only when needed
                                  +------------------+

 Between services:  ANSWER -> KNOWLEDGE  search for passages
                    ANSWER -> VOICE      speak an answer
                    VOICE  -> KNOWLEDGE  sentences worth recording
                    BACKUP -> all        a copy of the data each one owns
```

## Five rules

1. **One owner for each piece of data.** A service never opens another service's folder or database. It asks through the API.
2. **The contract comes first.** The API file in `contracts/` is agreed and reviewed before code is written.
3. **Only the Gateway can be reached from the browser.** The other services listen on this PC only and need a key.
4. **One service may fail without stopping the rest.** If Voice is down, the answer is shown as script.
5. **MySQL holds login and access only.** This has not changed.

## Why six services and not more

The PC has 2 processor cores and about 12 GB of memory, and every service needs some of both. The borders follow the data: wherever two parts must change the same data together, they stay in one service.

| Considered | Decision |
|---|---|
| Search on its own | Stays in Knowledge. The index is built from its bundles, and deleted knowledge must disappear from search at once |
| Chats on their own | Stay in Answer, the only part that writes them |
| OCR on its own | Stays in Knowledge. Split it later if reading scans slows other work |
| Message queue, Kubernetes | Not needed on one PC. They add work without solving a present problem |
| Docker | Optional later, for servers. On Windows, scripts start the services directly, and the voice and backup keys use Windows features |

## Today

The same jobs are done by two programs. This works, and it is the starting point:

| Program | Contains today | Becomes |
|---|---|---|
| `VThink.Web` | all pages | stays, with one folder for each area |
| `VThink.API` | login, access, sending requests on | Gateway and Identity |
| `AIEngine` | everything else in one process | Knowledge, Answer, Voice, Backup and the Training job |

`AIEngine` is already divided into folders with few links between them, so this is a careful move and not a rewrite. The steps are in [TEAM.md](TEAM.md).

## Technology

| Part | Choice |
|---|---|
| Gateway, Identity | C# / ASP.NET Core 10 |
| Knowledge, Answer, Voice, Backup, Training | Python 3.13, with NumPy and PyTorch basic tensor operations |
| Login data | MySQL 9.3 |
| Web pages | React + TypeScript |

C, C++ and Java are not needed now. A service can be rewritten in another language later without changing the others, as long as it keeps its contract.

## Bundle format (`.vkb`)

A ZIP-compatible data file, never run as a program:

```
manifest.json      format, version, bundle ID, knowledge space, document list
metadata.json      title and description
original/          the uploaded files
extracted/         text read from each file
assets/            page images, when needed
checksums.sha256   SHA-256 of every other file
```

Checksums detect damage and accidental changes. They do not prove who made a bundle, so import only bundles from people you trust.

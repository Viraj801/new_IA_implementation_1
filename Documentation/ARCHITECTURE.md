# VThink.SI: Architecture

**Version:** doc-v1.5 | **Date:** 2026-12-13

```
        ADMIN                    USER                 VOICE TEACHER
 (upload, approve)     (ask: script / voice)        (record speech)
          |                       |                        |
          +-----------------------+------------------------+
                                  v
                 +----------------------------------+
                 |  QKeyAI.Web    (React)           |
                 +----------------+-----------------+
                                  v
                 +----------------------------------+      +--------------------+
                 |  QKeyAI.API    (C# .NET 10)      |----->| MySQL              |
                 |  login, roles, permission check  |      | LOGIN + ACCESS     |
                 +----------------+-----------------+      | ONLY               |
                                  | this PC only           +--------------------+
                                  v
 +--------------------------------------------------------------------------+
 |  AIEngine  (Python)                                                      |
 |                                                                          |
 |  File readers + OCR --> Bundle manager --> Search index (BM25)           |
 |                                                  |                       |
 |                                                  v                       |
 |  Voice engine <-- Support check <-- OUR MODEL <-- Evidence check         |
 |                                        ^                                 |
 |                        Tokenizer + training (from scratch)               |
 +------------------------------------+-------------------------------------+
                                      v
 +--------------------------------------------------------------------------+
 |  LOCAL SSD   C:\QKeyAIData                                               |
 |  Knowledge (.qkb) | SearchIndex | Models | Conversations | Audio         |
 +------------------------------------+-------------------------------------+
                                      v
                        Backups on D: (separate hard disk)
```

Only AIEngine writes bundles, indexes and models. It has no database connection.

## Technology

| Part | Choice |
|---|---|
| Model, training, voice, file reading, search | Python (NumPy, then PyTorch basic tensor operations) |
| Login, permissions, public API | C# / ASP.NET Core 10 |
| Login and access data | MySQL 9.3 |
| Web pages | React + TypeScript |

C, C++ and Java are not needed now. C++ is added only if measurements show a slow part.

## Bundle format (`.qkb`)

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

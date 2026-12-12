# QKey AI: Requirements

**Version:** doc-v1.0 | **Date:** 2026-12-12

QKey AI answers questions only from files an administrator has approved. The full original text is in [blueprint/](blueprint/QKey_AI_Architecture_Workflow_and_Requirements.pdf).

## Functional requirements

| ID | Requirement |
|---|---|
| FR-01 | An admin can upload, inspect, activate, deactivate, update and delete knowledge |
| FR-02 | Inputs: PDF, scanned PDF, images, Word, Excel, other supported Office files, Markdown |
| FR-03 | Extract text and metadata, use OCR for scans, keep file and page or sheet references |
| FR-04 | Store files, indexes, models, chats and audio on the configured SSD path |
| FR-05 | Create, validate, version, export, import, back up, restore and remove `.qkb` bundles |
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

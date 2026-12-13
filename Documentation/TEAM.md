# VThink.SI: Working as a team

**Version:** doc-v1.8 | **Date:** 2026-12-13

## Who owns what

| Area | Owns | Skills |
|---|---|---|
| A. Platform | Gateway, Identity, MySQL, start scripts, automatic checks | C#, MySQL, security |
| B. Knowledge | Knowledge service: readers, OCR, bundles, search | Python |
| C. AI model | Answer service, Training job, exam | Python, PyTorch, machine learning |
| D. Voice | Voice service, speech model | Python, sound |
| E. Web | All pages | React, TypeScript |
| F. Safety and quality | Backup service, security checks, full tests, guide | Python, testing |

An owner reviews every change in their area and keeps its contract correct. Others may still change it through review.

| Team size | Suggested split |
|---|---|
| 1 (now) | All areas, one at a time. See "Growing from one person" |
| 2 | A + E + F, and B + C + D |
| 3 | A + F, B + E, and C + D |
| 4 | A + F, B, C + D, and E |
| 6 | one area each |
| More than 6 | A second person in the busiest areas first: C, then B, then E. Keep six areas and six owners |

Each area needs a second person who understands it, so that work continues when the owner is away.

## Growing from one person

Separate services help people work side by side. For one person they mostly add work: more programs to start, watch and repair. So the borders are made now, and each service is taken out when somebody is ready to own it.

| People | What to do |
|---|---|
| 1 (now) | Steps 0 to 2 below: exam, contracts, automatic checks, shared libraries. An automatic check stops one area from using the inside of another. The product still runs as two programs |
| 2 or 3 | Take out Voice, then Answer (steps 3 and 4). New people start in the area they will own |
| 4 to 6 | Take out the rest (steps 5 to 8). Each area has its own owner |
| More than 6 | Pairs in the busiest areas. Split a service again only when two people keep getting in each other's way |

Working alone, still use branches, automatic checks and pull requests. The history then explains the project to the people who join later.

## Folders

```
contracts/            one OpenAPI file for each service
services/
    gateway/  identity/                  C#
    knowledge/  answer/  voice/  backup/ Python
training/             the training job
libs/                 vthink_service, vthink_text, vthink_model
web/                  React pages, one folder for each area
scripts/              setup, start, test, restore
tests/                tests across services
Documentation/
```

Every service folder has the same shape: `README.md`, `src/`, `tests/` and its own list of packages. One repository holds everything, so a contract and the code on both sides can change together.

## From idea to finished work

1. **Issue:** what is needed and how we will know that it works.
2. **Contract:** if an API changes, change `contracts/` first. The calling team approves it.
3. **Branch:** `voice/short-name`. Nobody works directly on `main`.
4. **Build** against a stand-in of the other services. Nobody has to wait for another team.
5. **Pull request:** small, reviewed by the area owner, all checks green.
6. **Merge** and delete the branch. `main` must always start and work.

**Finished means:** tests cover it, the contract and documents are updated, logs hold no private data, errors are worded for people, and the full test passes.

A change to the requirements still gets a new document version and tag before the code, as before.

## Contracts and borders today

| Where | What it holds |
|---|---|
| `AIEngine/api/` | The requests of each area, one file each. `service.py` only joins them |
| `contracts/*.json` | The agreed requests and answers of Knowledge, Answer, Voice and Backup, in OpenAPI form. They describe today's addresses; `/v1` starts when a service is taken out |
| `tests/test_contracts.py` | Fails when the program and a contract differ |
| `VThink.API.Tests/Contracts.cs` | The stand-in engine refuses a request that is in no contract |
| `tests/test_borders.py` | Fails when an area uses the inside of another. The list `AGREED` holds the few uses that are allowed until that service is taken out |

To change a contract on purpose, change the code, run `python -m AIEngine.contracts`, and let the calling area review the difference. The requests between the web pages and the C# API have no contract file yet.

Run every check with `scripts\check.ps1`. After a push, GitHub runs the same checks from `.github/workflows/checks.yml`.

## Tests

| Level | Checks | Runs |
|---|---|---|
| Unit | One service, with stand-ins | On every change, under 2 minutes |
| Contract | Service and caller both match `contracts/` | On every change |
| Together | All services, temporary database and data | Before merging to `main` |
| Exam | Model answers and refusals | Before a new model is activated |

**Nobody trains or tunes with `exam.txt`.** Otherwise its score means nothing.

## Safety rules

- Never put passwords, keys, recordings, chats or real documents in Git. Develop with `samples/` only.
- Each person uses their own PC, data folder and database. Nobody copies another person's `C:\VThinkData`.
- Keep the GitHub repository private, turn on two-step sign-in, and protect `main` so that it accepts only reviewed changes.
- A recording is personal data. Use one only with that person's consent, and only for their voice.

## Moving from today's program to services

One step at a time. Steps 0 to 2 belong to one person, and the others follow as people join. After each step the whole product works and can be released.

| Step | Work | Owner | Finished when |
|---|---|---|---|
| 0 | Complete stages 3 to 6: train, take the exam, record the scores | C, F | There is a tested version to compare with |
| 1 | `contracts/`, automatic checks, stand-ins. **Done**, except branch protection, which is switched on in GitHub | A | A change that breaks a test cannot be merged |
| 2 | Move shared code to `libs/`. The borders are checked now; the files move after training and the exam | B, C | All present tests pass unchanged |
| 3 | Take out **Voice**, which has the fewest links | D | With Voice stopped, script answers still work |
| 4 | Take out **Answer** | C | Exam scores are exactly the same as in step 0 |
| 5 | What remains becomes **Knowledge** | B | Search results are the same as before |
| 6 | Take **Identity** out of the API; the rest becomes the Gateway | A | All login and access tests pass |
| 7 | **Backup** uses `backup-copy` from each service | F | A full restore test passes |
| 8 | Measure memory, speed and starting on a normal PC | F | Figures are recorded and accepted |

Steps 3 and 6 can run at the same time after step 2. Areas D and E can add features during the whole move.

## The first day for a new member

1. Read the [guide](GUIDE.md), then [ARCHITECTURE.md](ARCHITECTURE.md) and the part of [SERVICES.md](SERVICES.md) for your area.
2. Run `scripts\setup.ps1`, `scripts\setup-database.ps1` and `scripts\start.ps1`.
3. Teach `samples/company_rules.md` and ask about it. Answers need a trained model; ask area C for one.
4. Run the tests. All must pass before you change anything.
5. To understand the AI, follow the order in which it was built: `foundations/neuron.py`, `foundations/network.py`, `tokenizer/`, `neural_network/`, `training/`, `inference/`.

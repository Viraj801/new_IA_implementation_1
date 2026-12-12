# VThink.SI: Command log

Each command that changes requirements becomes a document version with a matching Git tag.
To open an old version: `git show doc-v1.0:Documentation/REQUIREMENTS.md`

| Version | Date | Command (summary) | Documents changed |
|---|---|---|---|
| doc-v1.0 | 2026-12-12 | Build an AI bot that answers only what the admin teaches; original blueprint PDF | REQUIREMENTS, blueprint |
| doc-v1.1 | 2026-12-12 | Bot answers what our model produces; anyone can teach the voice by recording; multiple technologies allowed | REQUIREMENTS |
| doc-v1.2 | 2026-12-12 | Database server only for login and access; taught data on the local SSD | REQUIREMENTS |
| doc-v1.3 | 2026-12-12 | Give the architecture and workflow | ARCHITECTURE, WORKFLOWS |
| doc-v1.4 | 2026-12-12 | Manage documentation: take each command as a version, tag it, then implement | REQUIREMENTS, COMMAND_LOG |
| doc-v1.5 | 2026-12-13 | Change the product name from QKey AI to VThink.SI | REQUIREMENTS, ARCHITECTURE, WORKFLOWS |
| doc-v1.6 | 2026-12-13 | Architecture for a team, designed as small services | ARCHITECTURE, SERVICES, TEAM, REQUIREMENTS |
| doc-v1.7 | 2026-12-13 | One person now, six or more later: plan the growth | TEAM, REQUIREMENTS |
| doc-v1.8 | 2026-12-13 | Protected, shared network for invited people on the same Wi-Fi, with ideas from Bitcoin | NETWORK, REQUIREMENTS, ARCHITECTURE |

## Build status

| Stage | Work | Status | Test result |
|---|---|---|---|
| 0 | Documents, log and tags | Done | Tags doc-v1.0 to doc-v1.4 created |
| 1 | Neural network basics and `.qkb` bundles | Done (tag `stage-1`) | 34 of 34 automated tests passed. Neuron learned AND. Damaging every byte of a sample bundle never let changed content through |
| 2 | File readers, OCR, search, tokenizer | Done (tag `stage-2`) | 89 of 89 automated tests passed. Two sample Hindi/English PDFs: 184 of 184 words read correctly. Not yet tested on your own files |
| 3 | Our model answers from files | Code done; model is training | Exam not taken yet |
| 4 | MySQL login, C# API, web pages | Built; needs the stage 3 model before it is complete | 11 of 11 API tests and a full browser run passed, using a temporary database and a stand-in model |
| 5 | Voice messages from recordings | Built; needs a person's recordings and the stage 3 model before it is complete | 45 of 45 voice tests and 12 of 12 API tests passed, and a full browser run with a pretend microphone and stand-in answers. Word finding in flowing speech: 82% of 218 words cut within 0.06 s, measured on computer-made English speech, so a person checks each word. Not yet tested with people or Hindi speech |
| 6 | Backup, encryption, hardening, guide | Built; the full acceptance check follows when the stage 3 model is ready | 12 of 12 backup tests and 13 of 13 API tests passed. On a temporary copy, a deleted file, a chat and the accounts all came back after a restore. The recovery key alone also opened the backup. No known vulnerable web or API packages. The live data folder is protected by Windows permissions but not encrypted. Use from other devices is not included |
| 7 | Our own speech model (research) | Code done; first proof passed. Not yet tested with a person's voice | 50 of 50 voice tests passed. Proof with 19.4 minutes of computer-made English speech: a speech recogniser picked the right sentence out of 20 for all 20 new sentences, with 0.92 certainty against 0.99 for the original sound. Joined recordings could not say any of these 20. This is an easy test and does not show that the voice sounds natural. Real use needs at least 20 minutes of one person's speech and 8 wins out of 10 in a listening test |
| 8 | Move to services (doc-v1.6, v1.7) | Step 1 done. The files of step 2 move after training. Services are taken out as people join | 215 of 215 engine tests, the web check and 13 of 13 API tests passed with `scripts\check.ps1`. A contract changed on purpose was noticed by both sides. The GitHub checks are written but have not run yet, because nothing was pushed |
| 9.1 | Signed, linked history on one PC (doc-v1.8) | Done | 195 of 195 engine tests and 13 of 13 API tests passed. Replaced bundles, a changed catalog, and changed, cut, reordered or unknown history lines were all noticed. Shown correctly in a browser at desktop and phone width. The list of words that mean the same and unapproved drafts are not signed |
| 9.2 | Owners, members and invitations | Done, with the pages of 9.3 | 211 of 211 engine tests passed. Refused: a stranger without the code, a used code, an expired code, a false owner, a PC in the middle, and changes by a reader. Each of 13 protections was broken on purpose, and the tests now notice every one. Tested with separate folders and keys on one PC, not yet between two real PCs |
| 9.3 | Sharing on the same Wi-Fi, and removing members from 9.4 | Built; a test between two real PCs is still needed | 235 of 235 engine tests, the web check and 13 of 13 API tests passed. Two separate programs on one PC joined with a code, and showed the same knowledge again after one was stopped by force. A new file arrived by itself after 30 seconds. Refused: strangers, removed members, a PC that passes messages on, false files and false histories. Each of 14 protections was broken on purpose, and the tests notice every one. Not yet tested: a real Wi-Fi, the announcements of a router, and `allow-sharing.ps1` |
| 9.4 | Sharing finished models (removing members was done in 9.3) | Built; a test between two real PCs is still needed | 246 of 246 engine tests, the web check and 13 of 13 API tests passed with `scripts\check.ps1`. A member received a model from the owner, and another member received it while the owner was off. It was not used until an administrator chose it. More than 30 kinds of harmful or damaged model files were refused. Each of 19 protections was broken on purpose; the tests missed 5 at first, and after new tests they notice every one. Tested with small untrained models, because the main model is still training. The pages were checked with example data |
| 9.5 | Security review and a test with real people | Review done, and its 15 findings fixed. **The test with two real PCs is still open**, see [PEOPLE_TEST.md](PEOPLE_TEST.md) | 22 attacks were written as tests before any fix, and 20 of them worked. Now all are stopped. 274 of 274 engine tests, the web check and 13 of 13 API tests passed with `scripts\check.ps1`. Each of 24 new protections was broken on purpose; the tests missed 5 at first, and after better tests they notice every one. Not tested: the new firewall rules, because they need an administrator, and a real Wi-Fi. The review was made by the same AI that wrote the code. See [SECURITY_REVIEW.md](SECURITY_REVIEW.md) |

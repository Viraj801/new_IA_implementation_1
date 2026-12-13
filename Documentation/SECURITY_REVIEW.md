# VThink.SI: Security review of sharing

**Part:** 9.5 | **Date:** 2026-12-13 | **Code reviewed:** part 9.4 (`6a8cf97`)

The review asked one question: what can a stranger on the Wi-Fi, a member or the owner of a space do to another person's PC with a changed program?

**Result:** nobody could read knowledge without permission in normal use, or put false knowledge into a space. But a member could stop another PC from working. All findings below are fixed, and each has a test in `AIEngine/tests/test_attacks.py`.

**Limit of this review:** it was made by the same AI assistant that wrote the code. Before using VThink.SI for very sensitive data, ask a person with security experience to review it too.

## Findings

| # | Who | What they could do | Level | Fix |
|---|---|---|---|---|
| 1 | Publisher, or the owner of a joined space | Sign a change with the largest possible counter. The next change on another PC then broke its **whole** history, and all its knowledge was switched off | High | A counter may not run far ahead. Each PC also checks its own line before writing it |
| 2 | Anyone who gives you a bundle | A title of more than 1,000 characters had the same effect after importing | High | Long and unreadable titles are refused |
| 3 | Any member, also a reader | Send history without end, and fill the disk and memory | High | Only lines that can count are taken. A publisher has a limit, and others get their turn |
| 4 | Any member | Answer one letter at a time. Sharing with everyone else stopped, also the news that somebody was removed | High | Every answer has a total time limit. The history of all members is read before any file |
| 5 | Publisher | Share a file with wrong details inside. Searches that found it could fail | Medium | Page, row, sheet and heading are checked |
| 6 | Any member | Cause an unexpected error that stopped the round for everyone | Medium | A problem with one PC never stops the others |
| 7 | Stranger on the Wi-Fi | Announce a false address for a member, so that the PCs lost each other | Medium | Announcements are signed. Old ones are not accepted again |
| 8 | Stranger on the Wi-Fi | Open many silent connections, so that members got no answer | Medium | At most 10 connections for each PC. Silent ones are closed after 15 seconds |
| 9 | Windows' own question | Turning on sharing on a public network made Windows ask. "Allow" opened **every** port of Python to everyone there | Medium | Sharing stays off on public networks. `allow-sharing.ps1` also blocks its ports there |
| 10 | Stranger on the Wi-Fi | Fill the list of found PCs, so that new people were not found | Low | Old entries of strangers make room |
| 11 | Any member | Claim that another member has two histories | Low | Only a signed line counts as proof |
| 12 | Publisher who knows the fingerprint of a private file | Receive that file from another space | Low | A file is given only for its own space |
| 13 | A member that is behind | Make a restored PC continue too early, which splits its history | Low | Only a member with at least as many of our lines counts |
| 14 | Owner of a joined space | Use a name that Windows keeps for itself, such as `nul`. Joining then never ended | Low | Such names are refused |
| 15 | Nobody yet | `cryptography` 46 has published weaknesses. We do not use the named functions, but it also contains an older OpenSSL | Low | Version 50.0.1 or newer is required |

Also checked, without a finding: packages of the website and the login service, secrets in the whole Git history, permissions of the data and key folders, and which addresses the programs listen on.

## What remains

- **A publisher is trusted.** They can delete or change the shared files of that space, and fill the disk until 1 GB is free. Remove them if they misuse it. Everything stays in the signed history.
- **A slow member can hold up files**, if they send just fast enough (100 KB a second). News of removed members still arrives at the start of each round, but the round waits for the file.
- **A stranger can always disturb a Wi-Fi.** They can make sharing fail, but not read or change anything.
- **After restoring a backup**, a member that hides newer changes can still mislead the restored PC. Wait until all members were online once before changing a shared space.
- **MySQL listens on all addresses of this PC.** No Windows rule that opens it was found. To be safer, set `bind-address=127.0.0.1` in MySQL's `my.ini`.
- A program in your own Windows account, and members who copy text on purpose, cannot be stopped. See [NETWORK.md](NETWORK.md).

## Still to do

The test with two real PCs: [PEOPLE_TEST.md](PEOPLE_TEST.md). Part 9.5 is finished when its results are recorded.

# VThink.SI: Private shared network

**Version:** doc-v1.8 | **Date:** 2026-12-13

People who are invited, on the same Wi-Fi, share approved knowledge and the AI model. There is no central server. The design takes three ideas from Bitcoin: signatures, a linked history, and copies held by the members. It uses no coin, no mining and no public chain.

## What is shared

| Shared, encrypted, only with members of that space | Never leaves its PC |
|---|---|
| Approved `.qkb` bundles | Chats and questions |
| The linked history of approvals | Voice recordings and voice messages |
| Finished model versions | Accounts, passwords and keys |

## Parts

```
   PC 1 (owner)  <------ encrypted, same Wi-Fi ------>  PC 2 (member)
        ^                                                    ^
        +------------------->  PC 3 (member)  <--------------+

   Each PC:  own signing key  +  signed bundles  +  linked history  +  own model
```

### 1. Signatures
Each PC makes its own Ed25519 key. Windows protects the secret half. Every approval, update, switch on or off, and removal is signed. A changed or unsigned bundle is never used for answers.

### 2. Linked history
Each history entry holds the fingerprint of the bundle and of the entry before it. Changing, removing or reordering an old entry breaks the links. The PC also remembers the newest entry, so cutting off the end is noticed.

Each PC writes only its own chain in each space. Entries carry a counter, so all PCs reach the same result without mining: for each bundle the highest counter wins, and the key decides a tie.

### 3. Members
- The person who creates a space owns it. The owner's signed entries say who is a member, and who may publish.
- An invitation is a code of 20 letters and numbers for one person. It works once and for 10 minutes. Both PCs must prove that they know the code, without sending it. So a stranger on the Wi-Fi can neither join nor pretend to be the owner.
- Both people compare a 6-digit number on their screens before the new member is accepted. If someone stole the code and stands between the two PCs, the numbers are different.
- A member is a **reader** or a **publisher**. Every PC checks this by itself from the owner's signed entries. Entries from anyone else are ignored.
- When the owner stops a publisher, entries the owner already had stay valid. Later ones are ignored, even with an old date.
- A space has one owner. If the owner's PC is lost, restoring its backup brings the knowledge back, but a new PC has a new key, so members must be invited again.
- Two spaces with the same name are never mixed. A person who already has a space named `company` cannot join another one with that name.

### 4. Sharing between PCs
- Off until an administrator turns it on. Only private networks are allowed, never the internet. On a network that Windows calls Public, it does not start.
- Connections use TLS 1.3, and both sides must show a known key.
- Copies travel encrypted and are kept only by members of that space. So the separate key for each space, planned earlier, is not needed.
- The server's certificate is made with the PC's own signing key. The caller signs each request for that one PC, so a signature cannot be used anywhere else.
- Every half minute a PC asks the members it can reach what they have, and takes what it lacks. Nothing is sent unasked. Any member can pass on the changes of another, so the owner's PC may be off.
- PCs announce themselves on the Wi-Fi, with a signature, so nobody can announce a false address for another PC. This shows others on that Wi-Fi that VThink.SI runs here, but nothing more. If a router does not pass on announcements, the owner's address can be typed.
- Every answer has a time limit, and every PC has a limit of connections and history lines. So one slow or harmful PC cannot stop the others.
- After restoring a backup, a shared space can be read but not changed until the PC has met another member that knows at least as many of its changes. Otherwise one PC would have two different histories.
- A received bundle is used only after its signature, history, checksums and the publisher's permission are all correct.

### 5. Sharing models
- Only the owner of a space can share a finished model in it. The signed history holds its fingerprint, so a member who passes it on cannot change it.
- A model is one file with exactly four parts: description, numbers, tokenizer and decision settings. It contains no training text and no notes about how it was made.
- It is only data and never a program. Before it is kept, names, sizes, shapes and values are checked, and it must calculate one small question. A file that fails is refused and not fetched again until the program restarts.
- It never replaces a model of this PC. With the same name, it gets a longer name.
- It is never used by itself. An administrator chooses it on the **Model** page and can go back.
- The checks stop harmful files, not bad answers. A model can still be poor, so test it with questions you know the answer to.
- Anyone who has the model can copy it. A model may remember pieces of its training text, so do not share one that was trained on private text.

### 6. Removing a member
Every member refuses requests from the removed PC as soon as it has heard of the removal. Until then, a member that was offline could still pass on what it has. They may keep what they already had. No system can take back a copy from another person's PC.

## What it protects against

| Danger | Protection |
|---|---|
| A PC or disk fails | Other members hold copies of shared knowledge. Chats and voices still need a backup |
| Someone changes a file or the history | Signatures and links. The file is no longer used |
| A stranger on the Wi-Fi listens or joins | Encryption, invitation codes and known keys |
| A harmful model file | Only the owner can share one, and every part is checked before it is kept |
| A false bundle from a member without permission | The publisher's permission is checked by every PC |

It does **not** protect against a program running in your own Windows account, a member who copies text on purpose, or an administrator who approves a wrong file. A signature proves which PC approved a file, not that the file is true.

## Ports

| Port | Use | Open to |
|---|---|---|
| TCP 8602 | Encrypted sharing | Private networks, only while sharing is on |
| UDP 8603 | Announcements | The same |
| 8600, 8601 | Website and AI engine | This PC only |

`scripts\allow-sharing.ps1` opens the two ports in the Windows firewall, for this program, on private networks and for the same network only. It also blocks both ports on public networks.

The attacks that were tried, and what remains, are in the [security review](SECURITY_REVIEW.md).

## Build order

| Part | Work | Finished when |
|---|---|---|
| 9.1 | Signatures and linked history on one PC | Every kind of change made outside the program is noticed |
| 9.2 | Owners, members and invitations | A stranger and a used code are both refused |
| 9.3 | Sharing on the same Wi-Fi, as a seventh service, **Network** | Two PCs show the same knowledge after one was offline |
| 9.4 | Removing members, sharing models | A removed member receives nothing new |
| 9.5 | Security review and a test with real people | Findings are fixed and recorded, and [two real PCs](PEOPLE_TEST.md) were tested |

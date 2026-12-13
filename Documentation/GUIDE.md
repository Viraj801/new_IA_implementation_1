# VThink.SI: Simple guide

VThink.SI answers only from files you approve. If the answer is not there, it says so.

## Start and stop

Run this in the project folder and keep the window open:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```
The website opens at http://localhost:8600. Press Ctrl+C in the window to stop.

## Teach a file

1. Open **Knowledge**, choose the files, and give a title and a knowledge space, such as `personal`.
2. Press **Read files**. Check the text and correct any mistakes. Photos and scans need the most care.
3. Press **Approve and use**. The bot can now use the file.

To update a file, use **Replace**. To pause it, use **Turn off**.

## Ask a question

1. Open **Ask** and choose the same knowledge space on the left.
2. Choose **Script** or **Voice message**, type the question in English, Hindi or Hinglish, and press **Ask**.

Press one of the **Questions you can ask**, or type a **question** or a **topic**. Spelling mistakes are corrected: the page shows what it understood, and **Ask exactly as typed** skips the correction.

| You type | You get |
|---|---|
| A topic: `technical skills`, `about Viraj`, `leave policy` | The whole section with that heading, or the beginning of the file with that name |
| A question: `How many years of experience?`, `office kab khulta hai` | One sentence from the file |

Sections need headings. In Word use heading styles. In a PDF, headings in capital or larger letters are recognised. PDF files taught before version doc-v1.9 have no headings: open **Knowledge**, press **Replace** beside the file, upload it again and approve it.

Always check the source shown under the answer. The bot copies a sentence from your file, but it can choose the wrong sentence.
Since doc-v1.16 the bot refuses more often when it is not sure. If it misses something it should know, use words from the file, or link words with the same meaning under **Knowledge**.

**Chats:** press **+ New chat** for a new subject. Your earlier chats of that space are listed under **Recent chats**; on a phone, press **Chats** to see them. Open one to continue it, or to **Rename** or **Delete** it. Only you can see your chats.

Write every question in full. The bot does not use earlier questions of the chat, so "and on Sunday?" does not work.

Say **Hi** or ask **what can you do** to see what a space can answer.

## Teach an answer that is missing

1. When the bot says it does not have the information, press **Teach me** and write the answer in full sentences.
2. **An administrator's** answer is used at once. **Other people's** answers wait until an administrator has checked them.
3. The administrator opens **Unanswered**, corrects the text if needed, and presses **Approve and use** or **Reject**. Questions nobody has answered yet can be taught there too.

A taught answer appears under **Knowledge** with its question as the title, where it can be turned off or deleted. To correct it, teach the same question again with the new answer.

## Check the expected questions

After you approve a file, VThink.SI prepares questions people are likely to ask, and its answers. The first time takes a few seconds, or longer for a large book. Open **Questions** to check them:

- **Hide** a question that is wrong or not useful.
- **Add** a question of your own. If the files do not answer it, people do not see it, and you know what to teach next.

Clear sentences and headings give good questions. Badly scanned pages give few or none.

## Teach a voice

Open **Teach voice**, agree to the terms, and read the suggested sentences with a short pause between words. An administrator then chooses **Use for answers**. If a word was never recorded, the bot shows the script and names the word.

## Add people

Open **People**, add the person, and choose the spaces they may ask. Give them the password privately. Users can ask questions and teach their own voice. Only administrators can teach files, add people and make backups.

## Open it on other devices on your Wi-Fi

Phones and PCs on the same Wi-Fi can open the website. It is off until you turn it on, and works only while this PC is on and awake.

**Prepare once**

1. Open **People** and make an ordinary account for each person, also one for your own phone. Choose only the spaces that person may read.
2. In Windows, set your Wi-Fi to **Private network**: Settings > Network & internet > Properties of the network. Do this only at home or in your own office.
3. Run `powershell -ExecutionPolicy Bypass -File scripts\lan.ps1 -On` and allow the change. If Windows itself asks whether VThink.API may use the network, press **Cancel**.
4. Restart VThink.SI with `powershell -ExecutionPolicy Bypass -File scripts\start.ps1 -Rebuild`. The window shows the address.

**On the other device**

1. Connect to the same Wi-Fi and open the address, such as `https://192.168.1.5:8606`. Type `https://` too.
2. The first time, the device warns that the connection is not private, because this PC made the certificate itself. On your own Wi-Fi, choose **Advanced** or **Show details**, and continue.
3. Sign in with the ordinary account. Administrator accounts work only on this PC.

**If it does not open**

- The address changes when this PC joins another network. See it with `powershell -ExecutionPolicy Bypass -File scripts\lan.ps1`.
- Guest networks often keep devices apart. Use the normal Wi-Fi.
- If the Wi-Fi is the hotspot of a phone, that phone itself may not reach this PC. Try another device on the hotspot.

To close it again, use `-Off` in place of `-On`.

## Open it over the internet

Use this only if people must reach VThink.SI from outside your Wi-Fi.


This is off until you turn it on. People need an account from you, and the site works only while this PC is on and awake.

**Prepare once**

1. Install Tailscale from https://tailscale.com/download and sign in with your own account. In its admin page, turn on MagicDNS and HTTPS certificates. Check there that Funnel is allowed for your account.
2. Open **People** and make an ordinary account for each person, also one for your own phone. Choose only the spaces that person may read, and give everyone a different, long password.
3. Run `scripts\public.ps1 -On`, read the warning, and type `YES`. Then restart VThink.SI with `scripts\start.ps1 -Rebuild`.

**On the phone**

1. Open the address the script showed, which begins with `https://`, and sign in.
2. To get an icon: on Android, open the Chrome menu and choose **Add to Home screen**. On iPhone, press **Share** in Safari and choose **Add to Home Screen**.

**Good to know**

- Administrator accounts do not work over the internet. Teaching files, people, models and backups stay on this PC.
- Wrong passwords lock an ordinary account for 10 minutes, so a stranger who knows somebody's email can disturb that person.
- If a phone is lost, turn the account off under **People**. It ends at once.
- To close the site: `scripts\public.ps1 -Off`. To see whether it is open: `scripts\public.ps1`.

## Share with other PCs

Invited people on the same Wi-Fi can use the same approved knowledge. Chats, voices, recordings and passwords are never shared.

Once on each PC:
1. Run `powershell -ExecutionPolicy Bypass -File scripts\allow-sharing.ps1` and allow the change. The Wi-Fi must be set to **Private network** in Windows. Do this only at home or in your own office. If Windows itself asks whether Python may use the network, press **Cancel**: its rule would open too much.
2. Open **Sharing** and press **Turn on sharing**.

To invite a person:
1. On your PC, enter their name and the space, and press **Make a code**. Tell the code only to them.
2. On their PC, they open **Sharing** and type it under **Join a space**.
3. Both screens show a number. If it is the same, they confirm and you accept. If it is different, refuse.

New and changed files then arrive by themselves, normally within a minute. A **reader** can use the knowledge, and someone who may **publish** can also add and change files. **Remove** stops new files, but the person keeps what they already have.

The list of words that mean the same is not shared.

### Share a model

The owner of a space can give a finished model to its members: open **Sharing**, choose the model under the space, and press **Share this model**. A member then opens **Model** and presses **Use this**. Nothing changes until they do. Ask a few questions you know the answer to. If the answers are worse, press **Go back to this** beside the earlier model.

**Stop sharing** means that nobody new receives it. Members who already have it keep it.

## Back up

1. Open **Backup** and choose a folder on **another disk**. An external disk that you unplug is safest.
2. Press **Set up backups** and **write the recovery key on paper**. Keep it away from this PC and from the backup disk.
3. Press **Back up now**. After that, a backup is made every day while VThink.SI is running.

Without this PC's Windows account or the recovery key, nobody can open a backup. To see the key again on this PC:
```powershell
.\.venv\Scripts\python.exe -m AIEngine.backup key
```

## Restore

Check a backup at any time. This changes nothing:
```powershell
.\.venv\Scripts\python.exe -m AIEngine.backup check "D:\VThinkBackups\vthink-20261213-120000.backup"
```
To bring it back, stop VThink.SI first, then run:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\restore.ps1 "D:\VThinkBackups\vthink-20261213-120000.backup"
```
It replaces the files, chats, voices and accounts with those in the backup. Your present data is kept in a folder named `C:\VThinkData.before-restore-...`. Delete that folder yourself when you no longer need it.

On a new PC, run `setup.ps1` and `setup-database.ps1` first. The restore then asks for the recovery key.

## Move your data to the new names (once)

Version doc-v1.10 replaced the old name QKey. Your data must be copied to the new names once:

1. Open **Backup** and press **Back up now**. Then close VThink.SI.
2. Run `powershell -ExecutionPolicy Bypass -File scripts\rename-data.ps1` and type the MySQL administrator password.
3. Start with `scripts\start.ps1 -Rebuild` and sign in again.

The old data stays in `C:\QKeyAIData`. If all is well after a week, run `scripts\rename-data.ps1 -RemoveOld`. It shows what will be removed and asks before doing it.

## Keep it safe

- The website works only on this PC. Other devices on the Wi-Fi cannot open it. Only **Sharing**, if you turn it on, talks to the PCs of people you invited.
- Other Windows accounts on this PC cannot open the data folder, except administrators.
- Every change to approved knowledge is signed by this PC. **Knowledge > Signed history** shows who changed what. If a file was changed outside VThink.SI, the bot stops using it and the page tells you.
- The signature protects against changed files. It cannot stop a harmful program that runs in your own Windows account.
- Backups are encrypted. The data folder on this PC is **not**. If the PC could be stolen, turn on **Device encryption** or BitLocker in Windows Settings, under **Privacy & security**, if your PC offers it.

## When something goes wrong

| Message | What to do |
|---|---|
| No model is active yet | Training has not finished. Wait for it, or try an early model with the `preview` command |
| The AI engine is not running | Close the window and run `start.ps1` again |
| The login database is not available | Start the Windows service `MySQL93` |
| I don't have this information in my approved knowledge base | Check the knowledge space, and that the file is approved and turned on |
| This bundle was changed outside VThink.SI | Delete it and teach the file again, or restore a backup |
| The signed history of your knowledge does not match | Restore a backup. If you have none, stop VThink.SI and run `.\.venv\Scripts\python.exe -m AIEngine.ledger accept`. It turns all knowledge off. Check each file, then turn it on again |
| The shared model cannot be used | The file is damaged or made for another version of VThink.SI. Update VThink.SI on both PCs. Your present model is not affected |
| Windows treats this network as Public, so sharing stays off | At home or in your own office, set this Wi-Fi to **Private network** in Windows Settings. Never do it in a cafe, hotel or station |
| The other PC was not found | Both PCs need the same Wi-Fi, set to Private, with sharing on and `allow-sharing.ps1` run once. Phone hotspots often keep devices apart: type the address, or use a normal router |
| This PC was restored from a backup and may be behind | Turn on sharing and wait until another member's PC is on |
| One PC of this space has two different histories | Its newest changes are ignored. The member leaves the space and is invited again. If it is the owner's PC, ask for help before changing anything |
| The backup folder is not there | Connect the backup disk |
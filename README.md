# VThink.SI

A local AI bot that answers only from files an administrator has approved, using our own model trained from scratch.

- [Simple guide](Documentation/GUIDE.md)
- [Requirements](Documentation/REQUIREMENTS.md)
- [Architecture](Documentation/ARCHITECTURE.md)
- [Services](Documentation/SERVICES.md)
- [Private shared network](Documentation/NETWORK.md)
- [Security review](Documentation/SECURITY_REVIEW.md) and [test with real people](Documentation/PEOPLE_TEST.md)
- [Working as a team](Documentation/TEAM.md)
- [Workflows](Documentation/WORKFLOWS.md)
- [Command log and build status](Documentation/COMMAND_LOG.md)
- [Exam results of our model](Documentation/EXAM_RESULTS.md)

## Set up

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

The first run installs Python and Tesseract and needs internet. Windows may ask for permission.

## Use the website

Run once. MySQL asks for its administrator password:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup-database.ps1
```

Run each time you want to use VThink.SI, and keep the window open:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

The website opens at http://localhost:8600. The first visit creates the administrator.
MySQL stores only login and access data. After changing the web pages, add `-Rebuild`.

### Teach a voice

1. Open **Teach voice**, agree to the terms, choose a sentence and record it. A sound file of everyday speech also works, with its words typed exactly.
2. Leave a short pause between words. Normal speech is cut by estimate, so press each word to check it, then confirm.
3. An administrator chooses **Use for answers**.
4. On **Ask**, choose **Voice message**.

An answer is spoken only if every word in it has been recorded. Otherwise the script is shown with the words still to record.
Recordings stay in `C:\VThinkData\Audio`. Deleting a voice also deletes every message spoken with it.

The commands below teach files and search without the website.

## Teach files and search them

```powershell
# 1. Read files. This makes a draft and prints where its text is saved.
.\.venv\Scripts\python.exe -m AIEngine.knowledge read "C:\path\policy.pdf" "C:\path\staff.xlsx" --space company --title "HR"

# 2. Open the printed text files, correct any mistakes, and save.

# 3. Approve the draft. Nothing can be found before this.
.\.venv\Scripts\python.exe -m AIEngine.knowledge approve draft_xxxxxxxxxxxx

# 4. Search.
.\.venv\Scripts\python.exe -m AIEngine.knowledge search "chutti kitni milti hai" --space company
```

Supported: PDF, DOCX, XLSX, PPTX, CSV, TXT, MD, PNG, JPG and WEBP. Save old DOC, XLS and PPT files in the new format first.

Words with the same meaning can be linked:

```powershell
.\.venv\Scripts\python.exe -m AIEngine.knowledge synonym "vacation" "leave" "छुट्टी" --space company
```

Search shows matching passages. `ask` in place of `search` gives an answer from our own model, once a model is active.

## Share with other PCs

Invited people on the same Wi-Fi can use the same approved knowledge and finished models. See the [guide](Documentation/GUIDE.md).

## Back up and restore

Set up backups on the **Backup** page. Restoring, and using the recovery key on a new PC, are explained in the [guide](Documentation/GUIDE.md).

## Other commands

```powershell
.\.venv\Scripts\python.exe -m AIEngine.bundles --help        # export, import, roll back, delete
.\.venv\Scripts\python.exe -m AIEngine.foundations.neuron    # lesson: one neuron learns AND
.\.venv\Scripts\python.exe -m AIEngine.foundations.network   # lesson: a small network learns XOR
.\.venv\Scripts\python.exe -m AIEngine.models --help         # model versions
.\.venv\Scripts\python.exe -m pytest                         # AI engine tests
powershell -ExecutionPolicy Bypass -File scripts\test-api.ps1  # login and permission tests
powershell -ExecutionPolicy Bypass -File scripts\check.ps1     # every check, before saving to main
.\.venv\Scripts\python.exe -m AIEngine.voice.learn status    # own speech model, needs 20 minutes of speech
```

Data is stored in `C:\VThinkData`. Set `VTHINK_DATA_ROOT` to use another folder.

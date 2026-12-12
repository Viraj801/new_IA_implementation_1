# QKey AI

A local AI bot that answers only from files an administrator has approved, using our own model trained from scratch.

- [Requirements](Documentation/REQUIREMENTS.md)
- [Architecture](Documentation/ARCHITECTURE.md)
- [Workflows](Documentation/WORKFLOWS.md)
- [Command log and build status](Documentation/COMMAND_LOG.md)

## Set up

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

The first run installs Python and Tesseract and needs internet. Windows may ask for permission.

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

Search shows matching passages. Answers written by our own model come in stage 3.

## Other commands

```powershell
.\.venv\Scripts\python.exe -m AIEngine.bundles --help        # export, import, roll back, delete
.\.venv\Scripts\python.exe -m AIEngine.foundations.neuron    # lesson: one neuron learns AND
.\.venv\Scripts\python.exe -m AIEngine.foundations.network   # lesson: a small network learns XOR
.\.venv\Scripts\python.exe -m pytest                         # all tests
```

Data is stored in `C:\QKeyAIData`. Set `QKEYAI_DATA_ROOT` to use another folder.

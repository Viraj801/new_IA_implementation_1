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

## Try stage 1

```powershell
.\.venv\Scripts\python.exe -m AIEngine.foundations.neuron    # one neuron learns AND
.\.venv\Scripts\python.exe -m AIEngine.foundations.network   # a small network learns XOR
.\.venv\Scripts\python.exe -m AIEngine.bundles --help        # knowledge bundles
.\.venv\Scripts\python.exe -m pytest                         # all tests
```

Bundle commands store data in `C:\QKeyAIData`. Set `QKEYAI_DATA_ROOT` to use another folder.

Stage 1 stores files safely but does not read their text or answer questions yet.

# Evaluation questions

- `exam.txt`: 60 answerable and 60 unanswerable questions. **Never train on it or choose settings with it.** It was committed before the model was trained.
- `practice.txt`: separate documents and questions, used to choose settings.

Format: `# title`, `## heading`, then text. After `---`, each line is
`language | words the answer must contain | question`. A `-` means the files do not contain the answer.
Languages: `en` English, `hi` Hindi, `hl` Hinglish.

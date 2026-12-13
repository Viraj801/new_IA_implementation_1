# Evaluation questions

- `exam.txt`: 60 answerable and 60 unanswerable questions. **Never train on it or choose settings with it.** It was committed before the model was trained.
- `exam-2.txt`: the exam for `vthink-0.2`, with the same rule. It was committed before the training examples of that model were written. The first exam is now only used to notice harm, because its mistakes have been read.
- `practice-2.txt`: 120 more practice questions on other subjects.
- `practice.txt`: separate documents and questions, used to choose settings.

Format: `# title`, `## heading`, then text. After `---`, each line is
`language | words the answer must contain | question`. A `-` means the files do not contain the answer.
Languages: `en` English, `hi` Hindi, `hl` Hinglish.

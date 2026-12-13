# VThink.SI: Workflows

**Version:** doc-v1.12 | **Date:** 2026-12-13

## A. Admin teaches the bot
```
Sign in -> Choose knowledge space -> Upload PDF / photo / Word / Excel / MD
  -> Check file type and size
  -> Read text (OCR for photos and scans)
  -> ADMIN CHECKS AND CORRECTS THE TEXT
  -> Split into passages -> Build .vkb -> Verify checksums
  -> Activate -> Update search index -> Ready for questions
```

## B. User asks a question
```
Question + format (Script or Voice)
  -> API checks login and knowledge space access
  -> Only a greeting or "what can you do"? --- YES ---> fixed friendly reply
  -> Correct the spelling and simple grammar; show the corrected question
       ("Ask as typed" skips this step)
  -> A topic that matches a section heading or a file name?
       YES -> our model chooses if several match -> show the whole section + source
       NO  -> continue
  -> Search finds the best passages
  -> Enough evidence? --- NO ---> "I don't have this information in my
        |                          approved knowledge base."
       YES                                 ^
        v                                  |
  Our model writes the answer              |
  using only words from the evidence       |
        v                                  |
  Answer supported? ------ NO -------------+
        |
       YES
        +--> Script: text + source file and page
        +--> Voice:  audio message + source
        v
  Save conversation on SSD
```

A refusal also shows up to three related questions that the files can answer.

### Teach me: adding what is missing
```
"I don't have this information" -> Teach me -> person writes the answer
  -> Administrator? --- YES ---> saved as approved knowledge
       NO
        v
  Suggestion waits (never used for answers)
  -> Administrator checks and corrects it on the Unanswered page
       APPROVE -> approved knowledge, with the question as heading
       REJECT  -> deleted
```

### Expected questions and prepared answers
```
Files or model changed
  -> Make questions from headings and sentences of the active files
  -> OUR MODEL answers each question
  -> Answer comes from the same place? --- NO ---> drop the question
       YES
        v
  Ask page: questions to press       Questions page (admin): question,
  (pressing one asks the model)      answer, source, hide, add
```

## C. Our model is trained
```
Licensed English + Hindi text -> Our tokenizer -> Random starting weights
  -> Learn next-word prediction
  -> Learn question + evidence -> answer, or "no answer"
  -> Test on unseen questions
       pass -> activate new version
       fail -> keep old version
```

## D. Voice is taught
```
Person gives consent -> Reads sentences, or records speech and types the words
  -> Recording saved in that person's voice profile on SSD
  -> Our code joins recorded words -> Voice message
       word not recorded? -> show script and list the missing word
  -> Later: our own speech model replaces this if it sounds better
```

## E. Login
```
Email + password -> C# API -> MySQL checks user, role and allowed spaces
  -> Admin: teach and manage  |  User: chat only
```

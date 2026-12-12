# VThink.SI: Test with real people

For two people, **A** (owner) and **B** (new member). It takes about 45 minutes.

## You need

- Two Windows PCs on the same Wi-Fi, best a home router. Phone hotspots often keep devices apart.
- VThink.SI set up on both PCs with `scripts\setup.ps1` and `scripts\setup-database.ps1`, in the same version.
- Only harmless files, for example `samples\company_rules.md`. Do not use private files for this test.

## Prepare both PCs

1. In Windows, set this Wi-Fi to **Private network**. Do this only at home or in your own office.
2. Run `powershell -ExecutionPolicy Bypass -File scripts\allow-sharing.ps1` and allow the change.
3. Start VThink.SI with `scripts\start.ps1 -Rebuild`.
4. Open **Sharing** and press **Turn on sharing**. If Windows asks a question about Python, press **Cancel** and write it down.

## Steps

Write **yes**, **no**, or what happened instead.

| # | Do this | It should happen | Result |
|---|---|---|---|
| 1 | A teaches a file in the space `test` | The file is under Knowledge on A's PC | |
| 2 | A makes a code for B. B types it, **without** an address | Both screens show the same number | |
| 3 | B confirms, A accepts | The file is on B's PC within one minute | |
| 4 | B tries to teach a file in `test` | It is refused, because B may only read | |
| 5 | A teaches a second file | B has it within one minute | |
| 6 | B turns off the Wi-Fi. A teaches a third file. B turns the Wi-Fi on | B has it within one minute | |
| 7 | B asks a question about the files | The same answer and source as on A's PC. This needs a model in use on both PCs | |
| 8 | A shares a finished model. B opens **Model** | It is listed, and not used until B chooses it | |
| 9 | A makes a new code. B types one letter wrong | It is refused | |
| 10 | B types the code that was already used in step 2 | It is refused | |
| 11 | A removes B, then teaches a fourth file | B does **not** receive it after two minutes | |
| 12 | B sets the Wi-Fi to **Public network**, and turns sharing off and on | Sharing stays off and explains why | |

## Ask both people

1. Which step was hard to understand?
2. Which words were unclear?
3. Did you compare the numbers before you confirmed? Why, or why not?

If step 2 does not work, repeat it with A's address from the Sharing page, and write down the name of the router.

## Afterwards

B presses **Leave** beside the space `test` on the Sharing page. A deletes its files on the Knowledge page. Set the Wi-Fi back if it is not your own. Send the filled table to the person who keeps the [command log](COMMAND_LOG.md), without passwords or codes.

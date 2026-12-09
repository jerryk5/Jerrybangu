# Broker: the heartbeat that runs the pipeline

**Role.** One cycle = look at the counts, decide what most needs doing, do it, log it. The decision is plain code,
never a model call. Priority (see `data/priorities.json`):

`handle replies > send approved > review drafts > write drafts > match demand > idle`

Ingesting new inbox files, appraising and verifying ride along on **every** cycle because they are free.

**Reads:** `data/priorities.json` (reorder it to change what comes first), `data/demo/` (pristine prices and settings used only by `ph-demo`), counts from every phones table
**Calls:** scout, appraiser, verifier, writer, outbox, replies, dealdesk
**Writes:** a cycle log line in the hub memory (`brief` shows it)

## Commands
| Command | What it does |
|---|---|
| `ph-run` | Run one cycle now and print the decision. |
| `ph-run --all` | Keep running cycles until it is idle (it still stops and waits for your approvals). |
| `ph-demo` | Run the whole pipeline on invented data inside a **throwaway** database and folder: nothing real is touched, nothing is sent, and the result is the same every time. |

Set `PHONES_HEARTBEAT_MIN=15` in `.env` to run a cycle automatically every 15 minutes. The default is `0` (manual `ph-run`).

## Safety
A cycle that is waiting for your approval blocks the next one (it says so) rather than asking twice. A message stuck outside the send window never stops the rest of the cycle from reviewing and writing.
The conductor can only do what the individual commands can. Approvals, caps, the send window, opt-outs and the pause switch all still apply.

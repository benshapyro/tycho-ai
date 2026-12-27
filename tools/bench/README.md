# Benchmarks

Measurement tools from the latency spike ([issue #1](https://github.com/benshapyro/tycho-ai/issues/1)). They are not part of the app. Some call paid APIs with your own keys; each section says which. Results stay in the git-ignored `recordings/` folder.

Install the extra packages these tools need with `uv sync --group bench`.

| Benchmark | Script | Keys |
|---|---|---|
| Speech-to-text | `engines/*.py`, `report.py` | none |
| Fast-path commands | `commands_report.py` | none |
| Speech model's graphics memory | `gpu_memory.py` | none |
| Look-up times (live UEX and Wiki API) | `lookup_times.py` | none |
| Live voice services side by side | `live_voice.py` | openai, google, elevenlabs |
| The local game library against the online look-ups (#740) | `library_times.py` | none |
| What learning the player's words would do (#51) | `learning_report.py` | none |
| Language model ("brain") | `brain_report.py` | `anthropic`, optionally `cerebras` |
| Fast router (Jev) | `jev_report.py` | `typesafe` |
| Voices | `tts/elevenlabs_tts.py`, `tts/kokoro_tts.py`, `tts/design_voices.py` | `elevenlabs` for the ElevenLabs scripts |

Store a key with `uv run python -m tycho.credentials set <name>`. The tools that read your keybinds look for the game in the default install folder; set `TYCHO_SC_ROOT` to the folder that contains `LIVE` if yours is elsewhere.

## Speech-to-text

Each engine is a self-contained script with its own isolated environment ([PEP 723](https://peps.python.org/pep-0723/)), so engines with conflicting dependencies never meet, and none of them touch Tycho's own dependencies. The first run of each downloads several GB.

Runs speech-to-text engines on clips recorded with `tools/spike/record.py` and compares accuracy and speed.

```powershell
$r = "recordings/<session>"
uv run --script tools/bench/engines/onnx_asr_engine.py $r                     # Parakeet TDT v2, GPU
uv run --script tools/bench/engines/onnx_asr_engine.py $r --model nemo-parakeet-tdt-0.6b-v3
uv run --script tools/bench/engines/onnx_asr_engine.py $r --device cpu
uv run --script tools/bench/engines/onnx_asr_engine.py $r --device cpu --int8   # the 8-bit model (#188)
uv run --script tools/bench/engines/faster_whisper_engine.py $r              # Whisper large-v3-turbo
uv run --script tools/bench/engines/qwen_asr_engine.py $r                    # Qwen3-ASR-1.7B
uv run python tools/bench/report.py $r --misses
uv run python tools/bench/commands_report.py $r      # what each transcript would do, with your keys
```

`commands_report.py` scores every transcript against [`tools/spike/expected.toml`](../spike/expected.toml): **right**, **slow** (handed to the language model when the fast path should have caught it) or **wrong** (the wrong action, or acting when it should have asked). Wrong must stay at zero. It then lists the key each command would press with your own keybinds, read from your game install.

Models go to `%LOCALAPPDATA%\tycho\models`. Set `TYCHO_MODELS` to put them elsewhere, and `UV_CACHE_DIR` and `HF_HOME` to move the package and download caches.

### 8-bit (int8) Parakeet (#188)

`--int8` loads the 8-bit copy of the model from the same repository, about a quarter of the size. Measured on 2026-11-16 on the maintainer's PC (RTX 4080 Laptop, 32 threads), Star Citizen closed, the 30 clips of `2026-10-30_070326`:

| Parakeet TDT v2 | p50 ms | p90 ms | exact | exact + lexicon | VRAM MB |
|---|---|---|---|---|---|
| full, graphics card (what Tycho uses) | 23 | 30 | 26/30 | 29/30 | 3515 |
| **int8, processor** | **388** | **516** | **27/30** | **29/30** | **0** |
| full, processor | 560 | 719 | 26/30 | 29/30 | 0 |
| int8, graphics card | 535 | 882 | 27/30 | 29/30 | 441 |

int8 on the processor is about 30% faster than the full model there, and as accurate (it heard "Cutlass" where the full model heard "cut list"). int8 on the graphics card is the slowest: most of its 8-bit operations have no CUDA kernel, so ONNX Runtime moves the work back and forth. That evening's GPU crashes in Star Citizen and Lichii, with Tycho's model holding 3 GB of the same card, are why this was measured: the next step is a run with the game open.

### Graphics memory

```powershell
uv run python tools/bench/gpu_memory.py $r               # with Star Citizen closed
uv run python tools/bench/gpu_memory.py $r --with-game   # with it open, to see it share the card
```

Loads Parakeet on the graphics card with ONNX Runtime's default CUDA settings and with Tycho's lean ones (`LEAN_CUDA` in `src/tycho/stt/parakeet.py`), each in a process of its own, and reports load time, warm latency (p50, p90) and the card's memory in use above where it started. Measured on 2026-11-04 with the game closed: 3.5 GB with the defaults, 3.0 GB lean, the same speed and the same transcripts. A third setting, `split`, also runs the preprocessor and the small decoder on the processor (`SMALL_PARTS_ON_CPU`): 2.8 GB, but slower with the card idle (p50 298 ms against 240). It's off until a run with `--with-game` shows whether it helps when the decoder's many small GPU calls would wait behind the game's frames.

### Load time (`stt_load.py`)

```powershell
uv run python tools/bench/stt_load.py   # with the game closed; processor only
```

Splits loading the speech model on the processor (13.7 to 15.9 s of a 16.8 s start on the maintainer's PC, 26 and 27 November 2026) into importing ONNX Runtime and onnx-asr, each ONNX session and the warm-up, then times the 8-bit encoder's session at each graph optimisation level and from a graph saved after optimising, each in a process of its own. It checks the encoder's output on one fixed input against today's, so a faster load that would change what's heard shows as `DIFFERS`. Tycho keeps the loaded model across a game switch or a restart from the window, so only the first start pays the load.

## What's measured

- **WER:** word error rate against the phrase you were asked to say, ignoring case and punctuation.
- **exact:** clips transcribed word-for-word.
- **terms:** game words (ArcCorp, mobiGlas, Cutlass and so on) that survived, ignoring spaces. "Arc Corp" counts as a hit, because a fuzzy matcher can recover it; "Art Corp" doesn't.
- **p50 / p90 ms:** time to transcribe a whole clip after release, median of 3 runs. This is an upper bound for streaming engines, which do most of the work while you're still talking.
- **VRAM MB:** rough, from `nvidia-smi` before and after loading. Noisy when the game is running.
- **game:** whether Star Citizen was running, which matters for both speed and VRAM.

Results are written next to the clips, in `recordings/<session>/results/`, and stay local.

## The product brain (#45)

```powershell
uv run python tools/bench/tycho_eval.py                 # every case in src/tycho/packs/star-citizen/eval/cases.toml
uv run python tools/bench/tycho_eval.py --tag log       # only the cases from play logs
uv run python tools/bench/tycho_eval.py --tag tile --cards recordings/cards  # and save each card as the Tile draws it
uv run python tools/bench/tycho_eval.py --pack star-citizen  # a game pack's own cases (ADR 18)
uv run python tools/bench/tycho_eval.py --pack wow-forever  # an advisor pack: no keybinds, only its own look-ups (#326)
uv run python tools/bench/tycho_eval.py --provider openrouter --model deepseek/deepseek-v4
uv run python tools/bench/tycho_eval.py --adapter-check  # Haiku directly, then through OpenRouter
uv run python tools/bench/tycho_eval.py --provider openrouter --model openai/gpt-oss-120b --host cerebras  # one host only
```

Runs each case through Tycho's own path: the lexicon, the fast path, then `ClaudeBrain` and `commands_for`, with your real keybinds. Grades what Tycho would press (after "confirm"), fails any dangerous press that wouldn't be asked about first, and fails answers to questions marked `answer = true` that only point elsewhere ("check the wiki"). The bar is zero wrong presses and Claude's picks at p50 <= 1.5 s. It also grades how each answer was reached (#148): every request's calls to Claude (about 1-1.5 s each), the look-ups it used, and any that came back as errors, which Claude tends to retry. A case can set `max_calls`, `tools`, `no_tools` and `no_errors`, and the summary gives the mean calls a request. About 5 cents a run. Add a case whenever a play log shows a miss.

Side by side (`--jobs`, 16 by default): the cases are split across jobs, each the eval in a process of its own with its own scratch files, look-up counters and cost log, so no case sees another's. The first job warms the brain's cache alone and the rest start once it's ready, and the results, summary and traces are joined in the cases' order as one run. On 14 December 2026 (Star Citizen, 425 cases, Haiku 5.5 through OpenRouter, Ben's keybinds) one at a time took 19 min 32 s, 418 passed and 0 were wrong presses; 16 jobs took 1 min 39 s (11.8x), 418 passed, 0 wrong presses, with the same latency per request (acting p50 1,321 ms against 1,428). 8 jobs took 2 min 39 s. Each job takes about 160 MB, so use `--jobs 4` with the game running, and `--jobs 1` for one at a time, as before. `--cards` needs `--jobs 1`.

Across models (#192): `--provider openrouter --model <id>` runs the same cases through `OpenRouterBrain`, with the OpenRouter key (`uv run python -m tycho.credentials set openrouter`). It has no web search, so web cases fail as such. Each results line names the provider and model, and the run ends with a `summary` line. Cost comes from OpenRouter's own report for each call (an act ends its call early, so its cost is looked up afterwards by the generation's id), or from OpenRouter's price list when a reply reports none; the summary says how many came from where. Cost an hour of play is the cost a brain request times `--per-hour` (30 brain requests an hour, a placeholder until play logs measure it). `--adapter-check` runs Haiku directly and through OpenRouter with no web search and compares them: far apart means the adapter is wrong, not the model. By default OpenRouter picks who serves a model, mostly on price; `--host <slug>` (repeatable, tried in order) pins it with no fallback, and `--sort latency` asks for the fastest host instead (#267). The two can't go together: OpenRouter's docs don't say whether a sort reorders pinned hosts, so the eval refuses the pair (#275). Every request also asks only for hosts that keep no data (`data_collection: deny`, #488), so `--host` naming a host that keeps data fails with "no endpoints": that's the privacy setting, not a broken host (#497). Each result's `hosts` lists who served each call, the meta and summary lines carry the `route` sent, and the summary counts calls by host. Paid: ask first.

Traces (#282): every brain request also gets a line in `recordings/tycho_eval.traces.jsonl`, with its case: the calls, tool calls, look-ups, timings, tokens and cost. Play writes the same lines to the logs folder with `TYCHO_TRACE=1`. Read them with `traces.py` (free):

```powershell
uv run python tools/bench/traces.py runs                     # the runs in the eval's trace file
uv run python tools/bench/traces.py summary --results recordings/tycho_eval.results.jsonl
uv run python tools/bench/traces.py diff --run 2026-11-12T01 --run 2026-11-12T02
uv run python tools/bench/traces.py summary $env:LOCALAPPDATA\tycho\logs\traces.jsonl  # a play session
```

Off the PC, in a cloud thread (#262): export the keybinds once on the PC, for free, then point the eval at the file. The export holds your bound actions, the game's activation modes and your own `commands.toml`, and nothing secret.

```powershell
uv run python tools/bench/tycho_eval.py --export-keybinds recordings/keybinds.json   # on the PC
uv run python tools/bench/tycho_eval.py --keybinds keybinds.json --adapter-check      # anywhere
```

Where Credential Manager has no key, the eval takes `ANTHROPIC_API_KEY` and `OPENROUTER_API_KEY` from the environment (the cloud environment's secrets). Only the eval does this: Tycho itself keeps keys in Credential Manager. Keys are never printed. The Wiki API (`api.star-citizen.wiki`), UEX (`api.uexcorp.uk`) and `openrouter.ai` must be allowed in the cloud environment's network access. A cost OpenRouter never reports is counted in the summary ("N call(s) had no cost reported") rather than dropped (#261).

## Language model

```powershell
uv run python tools/bench/brain_report.py src/tycho/packs/star-citizen/eval/cases.toml --runs 2 --effort low
uv run python tools/bench/brain_report.py src/tycho/packs/star-citizen/eval/cases.toml --models claude-haiku-5-5 cerebras:gpt-oss-120b
uv run python tools/bench/brain_report.py recordings/<session>   # the recorded phrases, via a speech-to-text engine's transcripts
```

Each request gets your bound actions as a cached briefing. Answers are graded against [`cases.toml`](../../src/tycho/packs/star-citizen/eval/cases.toml): the expected kind of answer (actions, look-up, reply), actions that must be pressed, and actions that must never be (a global list covers eject, self-destruct, quantum and jump engage, jettison, respawn and firing). Nothing is pressed. Every run prints its estimated cost. Results go to `recordings/<pack id>.cases.results.jsonl` (Star Citizen's were `recordings/cases.results.jsonl` before [#323](https://github.com/benshapyro/tycho-ai/issues/323): rename that file once to keep comparing with them).

## Fast router (Jev)

```powershell
uv run python tools/bench/jev_report.py src/tycho/packs/star-citizen/eval/cases.toml --runs 2
```

Asks Jev, in one request per case, for the mode, the control category, the action in each category, whether the request has several parts, and explicit-danger checks. It logs the raw answers and prints how many requests Jev would handle, and how many it gets wrong, at each confidence threshold.

Since [#24](https://github.com/benshapyro/tycho-ai/issues/24), each action is described by what it does, what it isn't for and how it's said, with an "other" way out, and every choice's options come in an order shuffled from `--seed` (`--no-shuffle` for a fixed order). The report gives Jev's mode accuracy against each case's `mode` label (ADR 10), how often it is confident and wrong, the non-commands it called a command, how often it picks whichever option came first, and latency p50 and p90 for the router ([#193](https://github.com/benshapyro/tycho-ai/issues/193)). Re-grade a log without new requests with `--replay recordings/jev.results.jsonl`. For the re-test, do two runs with different seeds.

## Voices

```powershell
uv run python tools/bench/tts/elevenlabs_tts.py recordings/voices                      # the stock voice set
uv run python tools/bench/tts/elevenlabs_tts.py recordings/voices --voice name=VOICE_ID --model eleven_v4_turbo
uv run --script tools/bench/tts/kokoro_tts.py recordings/voices --threads 2              # local, free
uv run python tools/bench/tts/design_voices.py recordings/voices/designs                 # needs a paid ElevenLabs plan
```

Lines come from [`voice_lines.txt`](../spike/voice_lines.txt) and [`voice_lines_character.txt`](../spike/voice_lines_character.txt). ElevenLabs costs about half a credit per character on Flash and v4 Turbo; lines already generated are skipped, so a re-run never pays twice.

## Web search services compared, all through OpenRouter (#365)

```powershell
uv run --group bench python tools/bench/search_compare.py                  # Tycho's search, Exa, Parallel, Perplexity; 40 questions, judged
uv run --group bench python tools/bench/search_compare.py --modes tycho,parallel --limit 10
```

The same forty questions and reference answers as `web_trial.py` below, with one OpenRouter key (`OPENROUTER_API_KEY`) for everything. `tycho` is Tycho's own `WebSearch`, unchanged, as players have it (the sites, then the open web): OpenRouter passes Anthropic's search and fetch tools through its Anthropic-shaped endpoint. `exa`, `parallel` and `perplexity` are one Haiku request with OpenRouter's web plugin on that engine, answered with the open web's brief. Firecrawl is left out because OpenRouter refuses it under zero data retention. A Sonnet judge grades against the references. One round costs about $2.20 in all (22 Nov 2026). Results: [`docs/research/web-search-services.md`](../../docs/research/web-search-services.md).

## Web search: sites first, then the open web (#354, #360)

```powershell
uv run python tools/bench/web_trial.py                          # sites vs the fallback, 40 questions, 2 rounds, judged
uv run python tools/bench/web_trial.py --modes fallback --rounds 1 --compare recordings/web_372.jsonl   # a change, beside an earlier run
uv run python tools/bench/web_trial.py --modes sites,fallback,open,read --rounds 1
uv run python tools/bench/web_trial.py --limit 5 --judge none   # a quick look
```

Forty questions: the "where is" and "how do I" requests from a play session, news, answers that live in a page's body, and the "what do players think" kind that live in Reddit threads and blogs. Each goes through `WebSearch` in each mode: `sites` (`web_search_open = false`), `fallback` (as players have it, `web_search_open`: the sites first, then the open web and a page read when they have no clear answer), `open` (the open web every time) and `read` (the open web told to read a page).

A stronger Claude (`JUDGE`) grades each question's answers side by side, shuffled so it can't tell the modes apart: right, partial, wrong or none. By default it grades against the question's reference answer in [`web_references.toml`](web_references.toml), about 1 cent a question; a question with no reference stays ungraded. `--judge search` has it search the web itself instead, about 8 cents a question, which cost most of the 12 Nov run. The references were written from that run's graded answers and haven't been checked in the game: the news and opinion ones date first, so update them when the game changes. `--compare` grades an earlier run's answers (its JSONL) beside the new ones as "(before)", so a change to one mode is measured without paying for the other again.

It prints each answer with its time, searches, pages read, cost, stop reason and grade, then a summary per mode and how often a question got the same grade in every round, and appends every new row to `recordings/web_trial.jsonl`. Spot-check the judge by reading some answers yourself. A failed grading leaves that question ungraded and the run goes on. It stops starting new work at `--budget` dollars (5 by default); a fallback-only round costs about $1.10 plus about $0.25 of judging, on the Anthropic key Tycho stores or `ANTHROPIC_API_KEY`.

## The local game library against the online look-ups (#740, #690)

`library_times.py` asks the same 27 place questions (said as a player says them, with their system) through the library's copy of the game's map list and through UEX's terminal list, grades each against the name the map knows, and times building the copy, opening it from disk, and each question, cold and warm. Free, no keys; it writes only to a temporary folder.

Measured 13 December 2026, patch 4.10.3-LIVE.13165946, 5 rounds, from a cloud container:

| | Places known | Right | Wrong | Not found | First question | Then (median) |
|---|---|---|---|---|---|---|
| **Library (the game's list, kept)** | **579** | **27** | **0** | **0** | **0.04 s** | **0.5 ms** |
| UEX's terminal list | 184 | 22 | 1 | 4 | 1.4 s | 2.3 ms |

Building the copy took 0.7 s (11 pages of the Wiki API's `/api/locations`, four at a time; slowest 1.0 s) and opening it at the next start 1.7 ms. UEX missed Grim HEX, Klescher Rehabilitation Facility, Security Post Kareah and the comm arrays, and named Checkmate "Checkmate Station". Both are free, so the cost per question is $0.

## What learning the player's words would do (#51)

Free: no model, no key, no game. It runs Tycho's own learner, rule book and fast path.

```powershell
uv run python tools/bench/learning_report.py                        # the pack's eval cases
uv run python tools/bench/learning_report.py --log tycho.jsonl      # a play session's own log
```

Without `--log` it plays the pack's eval cases as a player who says yes to every offer: each request for one command that the fast path can't match today is shown to the learner as the brain pressing it, what the learner offers is learned through the real write path, and then every case, every fast-path expectation (`tools/spike/expected.toml`) and every line of ordinary speech is routed again. **Wrong presses after learning** must stay at zero; `tests/test_learning_eval.py` holds that on every push. On 13 December 2026: 428 cases, 27 the slow way, 11 learned, 16 refused by the rules (11 of them sentences over five words), 0 wrong.

With `--log` it replays a session's log (one kept with `keep_transcripts` on) and prints what Tycho would have offered, and how long presses took by way of the brain and on the fast path. On the maintainer's two sessions of 26 and 27 November it finds three: "binding mode" and "miny mode" for mining mode, and "cross landing" for request landing; presses by way of the brain took 2,777 ms at the median, fast-path presses 245 ms.

## Live voice services side by side

`live_voice.py` plays the 20 lines in `live_lines.toml` to each live voice service as a microphone would, and reports how soon each answers, whether it asked Tycho when it had to, whether it made an answer up, and whether it passed Tycho's reply on. Tycho is a stand-in that waits `--tycho-seconds` (1.2 by default) and gives each line's fixed reply, so nothing is pressed and no game is needed.

It has not been run against the real services yet: the adapters (`live_voice_services.py`) were written from each provider's documents on 14 December 2026, and the cloud has no keys for them. The first run on the PC is expected to find wrong guesses; `recordings/live_voice.events.jsonl` keeps every event each service sent.

```
uv run python -m tycho.credentials set openai      # asks for the key, hidden
uv run python -m tycho.credentials set google
uv run python tools/bench/live_voice.py --make-audio
uv run --with websockets --with google-genai python tools/bench/live_voice.py --only gear-polite
uv run --with websockets --with google-genai python tools/bench/live_voice.py
```

- **Paid.** `--make-audio` speaks the lines once with the ElevenLabs key Tycho already has (about 600 characters). A full run is two to three minutes of talk a service: under 50 cents for all three at list prices. Try one line with `--only` first.
- **ElevenLabs needs an agent** made once in the maintainer's account: the instructions in `live_voice.INSTRUCTIONS`, George's voice, PCM at 16 kHz in and out, and one client tool `ask_tycho` with a text parameter `request` that waits for its answer. Pass its id with `--elevenlabs-agent`. An agent's own model can't be Tycho's brain: ElevenLabs calls a custom model at a web address, and Tycho's brain runs on the player's PC.
- **The lines are spoken by a voice model**, not a person at a microphone in a noisy room. The second step, once one service is ahead, is the maintainer talking to it.

### Talking to one yourself

`live_talk.py` is the second step: the maintainer at his own microphone, talking to one service, with Tycho's real path behind it (the game's words, the built-in phrases, the brain the settings pick with its look-ups, then the session's own planning and safety gate). Nothing is pressed: what Tycho would have pressed is printed. Wear headphones, or the service hears itself.

```
uv run --with websockets python tools/bench/live_talk.py gpt-live
uv run --with websockets python tools/bench/live_talk.py elevenlabs-agent --elevenlabs-agent AGENT_ID
```

It ends by itself after `--minutes` (10 by default), or on Ctrl+C. Paid: the service by the minute and the brain as in play; ten minutes is under a dollar. The talk loops (`converse` in `live_voice_services.py`) follow the adapters that ran on 14 December 2026, and the maintainer talked to both on 15 December 2026.

The talk runs on a copy of Tycho's settings folder, so a look-up that writes (the fleet, the notes about the player) can't change the real files; `--real-files` turns that off. The brain is asked for an answer made for the ear, a sentence or two; `--answers as-written` gives the answers play gets.

# 15. Knowledge: look-ups, sources and the player's fleet

Date: 2026-11-01 · Status: accepted; amended the same day after the source checks ([research](../research/knowledge-sources-and-tools.md)), and on 2026-11-13 for web search's open-web fallback (item 4)

## Context

The brain answers game questions from what Claude learned in training, plus a hand-kept facts sheet (`brain/facts.md`) in the briefing. That isn't enough. The two worst answers so far were both ship facts: the Andromeda called an Aegis ship (it's an RSI Constellation), and the Caterpillar called poor for solo hauling because the sheet suggested its Command Module was bought separately. A hand-kept sheet can't cover 200+ ships, live prices, items or blueprints.

The architecture lists Knowledge as stage 3 ("trade, loadout and location questions answered with a cited source"), and ADR 8 says outside services connect through MCP. This decides how Knowledge is built, with Ben's answers to the open questions (1 November 2026).

## Decision

**Look-ups are tools inside the brain, in a loop.** Claude can ask for a look-up, Tycho runs it and returns the result, and Claude answers. This needs the groundwork in [#54](https://github.com/benshapyro/tycho-ai/issues/54) first: a provider-neutral tool registry where each tool is either an *act* (a press) or a *look-up*, one request object for the brain, and a time budget for the loop. An act still leaves the loop at once and goes through `commands_for` and the safety gate.

**Tycho's own sources are built-in tools, not MCP.** They're faster, need no extra process, can be tested with fakes, and work offline from local copies. MCP stays for connections players add themselves (ADR 8). Tycho's data could be offered as an MCP server later.

**v1 covers ships, trade prices, and items and blueprints:**

| Tool | Source | Fetched |
|---|---|---|
| Ships | Star Citizen Wiki API; UEX Corp for ships still in concept | A local copy, refreshed each patch |
| Trade | UEX Corp | Live, saved for a few minutes (UEX itself updates hourly) |
| Items and blueprints | Star Citizen Wiki API; starcitizen.tools for prose | A local copy, refreshed each patch |
| Web search | Anthropic's web search tool, in a request of its own: Star Citizen sites first, then the open web when they have no clear answer (item 4) | Live, one or two requests |

How often data changes decides how it's fetched: specs change each patch, prices each hour.

**The local copy is built on each player's PC.** The Wiki API asks for credit and forbids commercial use, and publishes no licence for its data, so the repository never holds a copy. Tycho downloads one on first run and when a new patch goes live (about 300 paged requests), into one read-only SQLite file per patch in the player's app data folder.

**Ship data: measure two designs and keep the better one.** (a) the local copy behind a look-up tool, which adds a second Claude call; (b) a compact table of every ship in the cached briefing, which needs no loop but roughly triples the briefing. The eval decides, on accuracy, wait time and cost.

*Result (1 November 2026, 12 ship questions, patch 4.10.2):* the look-up tool, 12/12 right at a 2.0 s median; the table, 9/12 at 1.8 s (it can't hold shops, insurance or loaners without growing further); Claude's memory alone, 4/12. **Tycho uses the look-up.** `tools/bench/tycho_eval.py --ships table` re-runs the comparison each patch.

**Waiting.** If a look-up takes longer than about 0.7 s, Tycho says a short filler line ("Checking UEX…") and then answers. After about 4 s it gives up and says so honestly.

**Sources.** Tycho names the source out loud only when freshness matters: prices and web answers ("UEX says 3,240 at Area18, as of an hour ago"). Ship and item specs are just answered. The full source is always logged.

**UEX access.** UEX's price and route endpoints need no token today (120 requests a minute), so trade works out of the box. A player can add their own UEX token, stored with `tycho.credentials` (Windows Credential Manager), and Tycho sends it when present. Tycho never ships a key. If UEX starts requiring one, trade answers say so.

**The player's fleet.** v1 includes a hand-edited list of the ships the player owns, in the player profile (part of [#59](https://github.com/benshapyro/tycho-ai/issues/59)). It goes in the cached briefing, so questions like "can my Cutlass carry this?" need no look-up.

**Look-up results are untrusted.** Anyone can edit a wiki page. A result can only shape what Tycho says, never what it presses: presses come only from the command list, through the safety gate (ADR 10, ADR 13). Web results come back encrypted and can't be checked, so after one the brain may not press at all in that request; the player asks again or confirms by voice.

**How the tools are built** follows the rules in the [research note](../research/knowledge-sources-and-tools.md): the same tools on every request so the cache holds, free-text names resolved in code, compact results with their source and age, parallel look-ups, and at most three calls to Claude in four seconds.

**Not in v1:** live game state from `Game.log` (current ship and location), places, and fleet import from other tools. They're recorded here as later sources.

## Order of work

Each is its own pull request, measured with the brain eval:

1. The #54 groundwork: tool loop, request object, look-up budget. The eval must show no change.
2. Ships: the local copy and look-up tool, and the briefing-table alternative; keep the better one. New eval cases for makers, crew and cargo.
3. Ships still in concept (the Galaxy, the Kraken), from UEX's vehicle list, in the same local copy and marked as not in the game. The game files only hold ships that are in the game.
4. Web search, for news the sources don't hold yet: newly revealed ships, upcoming patches, the roadmap. Moved ahead of trade (2026-11-02): players ask what's coming more than they ask prices.

   **Result (2 November 2026).** Web search is a look-up like the others (`knowledge/web.py`): when Claude calls it, Tycho makes a separate Claude request with Anthropic's search tool, one search, limited to robertsspaceindustries.com, starcitizen.tools, uexcorp.space, erkul.games, sc-craft.tools and scmdb.net, with its own brief (one or two sentences, official word first, no leaks or fan estimates). Measured against offering Anthropic's tool in the brain's own request:

   | | Acting median | A search answer |
   |---|---|---|
   | No web search | 1.60 s | none |
   | **Separate request (kept)** | **1.63 to 1.67 s** | 7 to 8.5 s, 20 to 45 words |
   | Search tool in the brain's request | 1.91 to 1.94 s | about 5.3 s, 45 to 66 words |

   The built-in tool cost every command about 0.3 s, searched or not, so it lost. While a search runs, Tycho says a short filler line ("Let me check."), kept as audio after the first time, and the brain gets 12 s from the search's start instead of the usual 8 s. Nothing is pressed in a request after a search. A search costs about 1.2 cents. On by default; `web_search = false` turns it off. The open web brought fan sites and leaked dates, and the community tool sites are mostly browser apps a search can't see into, but listing them costs nothing.

   **Update (13 November 2026, #354, #360, #372, #374): the open web as a fallback, on by default (Ben).** A play session (#353) asked where things are and how to do things, which the sites rarely answer clearly: 5 requests, no usable answer. Now the search asks the game pack's sites first and has the answer start with FOUND, PARTIAL or NONE. Anything short of FOUND goes to a second request on any site, with up to two searches and two page reads. That request is told what the sites said, trusts RSI's patch notes and the community wiki over guides and forum posts, and tags its own answer. The sites' answer stands if the open web does no better, fails, or would pass the search's 25 s limit. Reddit's pages are never read, because its terms restrict automated access; its search snippets are used. Players' answers say "players report". Nothing is pressed after either request, as before. `web_search_open = false` keeps to the sites.

   Measured with `tools/bench/web_trial.py`: 38 questions (where things are, how to do things, news, what players think), graded by Sonnet 5.5 against fixed reference answers (`web_references.toml`), one round:

   | | Right | Partial | Wrong | None | Median | Cost |
   |---|---|---|---|---|---|---|
   | Sites only | 12 | 19 | 5 | 2 | 4.5 s | about 1.2 cents |
   | **Sites, then the open web (kept)** | **16** | **16** | **5** | **1** | **11 s** | **about 3 cents** |

   About 4 more right answers with no more wrong ones, for about 6 s more and about 2 cents more on the 31 of 38 questions that went wider. The earlier run, graded by a judge searching for itself, had shown 3 against 5 wrong; graded against the same references, both have 5, so that gap was the judge. Its notes are where the references came from, and nobody has checked them in the game. The brain gets 27 s once a search starts (32 s at most) instead of 12 s. Searching the open web every time, or always reading a page, did no better than the fallback and was slower (12 November, #360). Only Star Citizen's pack has `[web]` sites today, and the search's briefs name Star Citizen, so another game with sites needs its own wording; World of Warcraft has none, so it has no web search (ADR 18).
   **Update (22 November 2026, #365): Perplexity's search through OpenRouter, for players with an OpenRouter key (Ben).** `tools/bench/search_compare.py` ran the search above beside OpenRouter's web plugin on Exa, Parallel and Perplexity, on the same 40 questions, graded against the same references (`docs/research/web-search-services.md`). The plugin searches once with the question and puts five results in one Haiku request, which answers with the open web's brief: no second request, no page reads.

   | | Right | Wrong | Median | Cost |
   |---|---|---|---|---|
   | Sites, then the open web (above) | 14 | 6 | 10.1 s | about 3 cents |
   | **Perplexity through OpenRouter (kept; average of 2 rounds)** | **18.5** | **6** | **1.5 s** | **about 0.6 cents** |
   | Parallel through OpenRouter | 20 | 7.5 | 3.3 s | about 0.6 cents |
   | Exa through OpenRouter | 15.5 | 6 | 2.6 s | about 0.75 cents |

   So a player with an OpenRouter key, whoever runs their brain, searches through it (`knowledge/web_plugin.py`): Haiku on Anthropic only, never a host that keeps data (#488), with Perplexity's search. It allows 8 s. `web_search_open = false` keeps it to the pack's sites (`include_domains`). Answers are cleaned of links and markdown before they're spoken. A player with only an Anthropic key keeps the search above. A player with only an OpenRouter key, who had no web search before (#112), now has it. Perplexity had the fewest wrong answers with Exa, and was the fastest; Parallel had a few more right but more wrong. Firecrawl is refused under zero data retention, and Google's search API closes on 1 January 2027. The query goes to OpenRouter and Perplexity; nothing is pressed after a search, as before.
   **Note (23 November 2026, [#535](https://github.com/benshapyro/tycho-ai/pull/535), [#538](https://github.com/benshapyro/tycho-ai/issues/538), Ben): shorter limits for the open-web search.** The limits above (25 s for the search; 27 s for the brain once a search starts, 32 s at most) are now 18 s, 23 s and 28 s. The slowest search measured took 16.4 s, so the brain still has 5 s to answer after the slowest allowed search when the search starts within 5 s of the question; a later start leaves less, because 28 s caps the whole request.

5. Trade: the UEX tool and token, with the filler line.

   **Result (2 November 2026).** Two look-ups sharing one set of UEX data (`knowledge/trade.py`, `trade_lookup.py`): `commodity_prices` (where to sell highest and buy cheapest, or the price at one place; raw ore is priced at refineries) and `trade_routes` (what to buy at a place and where to sell it, ranked by profit per SCU, or by profit for the cargo when the player gives it or names a ship). The commodity and terminal lists load at startup; prices and routes are fetched when asked (0.2 to 0.6 s) and reused for 10 minutes. Commodity and place names are matched in code: an exact word beats a near miss ("laranite" is not Caranite), a whole name beats part of one ("Pyro" is the system, not Pyro Gateway), and a planet beats its orbit. UEX starts routes only from a terminal, a planet or an orbit, so a route from a station, city or outpost asks about each of its terminals at once. Answers name UEX once and say a price's age only when it's over 6 hours old (Ben). No token and no filler line: reads are open, and answers come in about 3 s, without a search. Eval: 5 trade cases, 10/10 over two runs.
6. The player's fleet in the profile.

   **Result (2 November 2026).** The player says it (Ben chose voice plus a file over FleetYards or hangar-export imports, which can come later; he keeps his fleet on ccu.game, whose export format is still to be seen). An `update_fleet` tool (`knowledge/fleet.py`) adds and removes ships, matched against the ship data, so the fleet holds the game's names, and sets the ship being flown. The fleet is kept in `%APPDATA%\tycho\fleet.toml`, which the player can edit by hand. The ship being flown lasts until the player says otherwise or Tycho restarts (Ben). Ships are compared by what their names mean, so a hand-written "Prospector" is the data's "MISC Prospector". Each request's header carries the fleet and the ship being flown, with each ship's role and cargo, next to the date, outside the cached briefing; so "what should I haul?" uses the real cargo space without a ship look-up. Nothing here presses a key. Eval: 6 fleet cases, 6/6; full eval 127/128, 0 wrong presses.
7. Items and blueprints.

   **Result (2 November 2026).** Live, not a local copy (Ben): the API has 7,084 base items at about 8 KB each and can't send names only, so a copy would be about 60 MB a patch. `item_lookup` (`knowledge/items.py`, `item_lookup.py`) asks `/api/v2/items` with a name filter, which matches a substring exactly as written, so each name is tried in a few spellings at once ("fs9" as "fs-9", "arrow head" as "arrowhead", "p4 ar" as "p4-ar", the distinctive word alone) and the results are ranked in code (the shared `text.name_score`: an exact word beats a near miss; words for the kind of item, "quantum drive" or "cooler", don't count against a name; liveries and cargo boxes are left out). It keeps the facts players ask about for each kind: FPS weapons, armor, ship weapons, shields, quantum drives, power plants and coolers, plus where to buy it (UEX prices via the Wiki) and its crafting recipe (ingredients, time, how it's unlocked). A query the API hasn't seen before can take 10 s or more, so each is given 2.5 s and left out after that. Names that could be a ship or an item ("the Gallant") go to one look-up, then the other: the briefing says so, and the ship look-up's miss suggests item_lookup. Eval: 5 item cases, 5/5 in three of four runs (the Gallant once answered "no ship by that name" instead of trying items); full eval 131/133, 0 wrong presses.

   **Update (7 November 2026, #153).** Both look-ups now ask the Wiki API's unified search (`GET /api/search?filter[query]=...`, `wiki.search`): up to five names each of vehicles, items, blueprints, commodities, locations and missions whose name or class name holds the words, about 0.3 s, 60 a minute. It matches a substring, not near misses ("galant" and "fs9" find nothing), so it doesn't fix misspellings; what it fixes is the wrong look-up. Live, `item_lookup("Cutlass Black")` answered with the Cutlass Black Plushie, so the item look-up asks the search alongside its spellings and says `is_a_ship` when a ship fits at least as well as any item; it also rescues a miss (an item the spellings timed out on, or the closest names across ships and items). `ship_lookup` asks it only on a miss, within 1.5 s, and says `is_an_item` ("the Gallant" is the Gallant Rifle); if the search is slow or down, the miss stands. The paths moved from `/api/v2/*` to the unversioned `/api/*`: the same answers byte for byte, and the ones in the API's OpenAPI spec (the deprecated endpoints are the `POST .../search` ones, which Tycho never used).

## Terms

Checked 1 November 2026 (details in the research note):

- **UEX:** personal, non-commercial use; no attribution required.
- **Star Citizen Wiki API:** credit api.star-citizen.wiki; no commercial use. It covers vehicles (310), items (12,617) and blueprints (1,617).
- **starcitizen.tools:** CC BY-SA 4.0. Stored text keeps that licence and is credited.
- Tycho is free, so the non-commercial terms fit. A paid version would need these revisited.
- The credits screen and README name all three, and say Tycho isn't affiliated with Cloud Imperium Games.

## Consequences

- Answers that need a look-up take about 1–3 s longer than today's 1.1 s. The filler line covers the wait; local copies keep most look-ups to milliseconds.
- Local copies need refreshing each patch, which joins the facts sheet in the patch-day routine ([#51](https://github.com/benshapyro/tycho-ai/issues/51)).
- Web search costs about 1 cent a search, on top of the request, and about 3 cents when it falls back to the open web (most "where is" and "how do I" questions), which also takes about 11 s instead of 4.5 s.
- Trade depends on UEX keeping anonymous reads open.
- First run downloads the local copy, which takes a minute or two.

## Amendment, 13 December 2026: the local game library, answered from first

*Status: accepted. The maintainer set the direction on 28 November 2026 ("a local database Tycho controls is the main source, the websites the backup and refresh, proven by benchmarks first", [#740](https://github.com/benshapyro/tycho-ai/issues/740)) and approved the 1.1 plan that builds it on 13 December 2026. The maintainer approved this text on 13 December 2026 ("ADRs ok", #753).*

**Context.** The ship data is already a local copy per patch. Everything else is asked online when the player asks: 0.35 to 1.34 s a question in `tools/bench/lookup_times.py` (13 December 2026), and nothing at all when a site is down. A local copy answers in milliseconds and works offline.

**Decision.**

- **Tycho keeps a local game library** on the player's PC: one read-only SQLite file per kind of data and per patch, in its data folder, built from the same sources (the Star Citizen Wiki API first), never in the repository, as above. A question is answered from the library first. The source is the refresh (each new patch, when Tycho checks at its first use) and the backup (while the first copy downloads, or when there's none).
- **A kind of data moves to the library only after a benchmark** in `tools/bench/` shows it's at least as right as the online look-up and faster or cheaper. Prices stay online: they change by the hour.
- **Places are the first kind** (route places, ADR 3's amendment of the same day). Measured with `tools/bench/library_times.py`, 27 place questions, patch 4.10.3:

  | | Places known | Right | Wrong | Not found | First question | Then |
  |---|---|---|---|---|---|---|
  | **Library (the game's map list)** | **579** | **27** | **0** | **0** | **0.04 s** | **0.5 ms** |
  | UEX's terminal list, online | 184 | 22 | 1 | 4 | 1.4 s | 2.3 ms |

  Building the copy took 0.7 s, and opening it at the next start 1.7 ms.
- **A question never waits for a download longer than its look-up's time.** Until the copy is in, the online source answers.

**Consequences.**
- "Not in v1: places" above is now done for routes. Items and crafting, mining locations and ships' loadouts can follow, each after its own benchmark.
- An older patch's copy can answer for a while after a patch, until the new one downloads; it's marked stale.
- The library's folder grows by about one file per kind; old patches' files are deleted when a new one is saved.

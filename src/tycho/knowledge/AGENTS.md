# Look-ups (ADR 15)

What the brain can look up: ships, items and crafting, blueprints and the missions that give them, mining, trade prices and routes, refining, ships for aUEC, the player's fleet, and web search. Read the root AGENTS.md and `src/tycho/brain/AGENTS.md` first.

This folder holds what any game uses: web search (`web.py`) and kept answers (`fresh.py`). Star Citizen's look-ups and their sources live with its code in `src/tycho/games/star_citizen/` (ADR 19); the rules here apply to them, and to any game's.

## Sources and their terms

- **UEX** (`uex.py`, `trade*.py`, `refining.py`): an official API, 120 requests a minute, for personal and non-commercial use. Credit UEX in what's said: `credit = "UEX"` makes the brain add "From UEX." if Claude didn't.
- **Star Citizen Wiki API** (`wiki.py`, `items*.py`, `blueprints.py`, `mining.py`, ships): data from the game files. It requires credit and allows no commercial use.
- **Web search through OpenRouter** (`web_plugin.py`, ADR 15, #365): with an OpenRouter key, one Haiku request with OpenRouter's web plugin on Perplexity's search; the pack's sites only (`include_domains`) with `web_search_open` off. Measure changes with `tools/bench/search_compare.py`.
- **Web search through Anthropic** (`web.py`, ADR 15), with only an Anthropic key: the game pack's sites first. With `web_search_open` (#354, on by default; off means the sites only), a search that finds no clear answer there (the first request starts its reply FOUND, PARTIAL or NONE) tries the open web and reads a page, told what the sites said; its own tag must be at least as good, or the sites' answer stands. Reddit's pages are never read (`NO_PAGE_READS`), only its snippets. Measure changes with `tools/bench/web_trial.py`.
- **Never** scrape a site whose terms forbid it. Erkul blocks AI crawlers, and RSI's terms forbid bots (the maintainer decided against its status feed, #154).

## The local game library (#740, ADR 15's amendment of 13 Dec 2026)

Tycho answers from a local copy first, with the websites as the backup and the refresh. `games/star_citizen/library.py` keeps one read-only SQLite file per kind of data and per patch in `paths.knowledge_dir()/library` (`places-4.10.3-LIVE.13165946.sqlite`), built on the player's PC, never in the repository.

- **A kind moves to the library only after a benchmark** shows it's at least as right as the online look-up and faster or cheaper (Ben, 28 Nov 2026). Write the benchmark in `tools/bench/` first (`library_times.py` is the pattern: the same questions through both, graded, timed), and put its numbers in the PR. Places are the first kind; prices stay online (they change by the hour).
- **Adding a kind** is a `Kind(name, schema, fetch)`: `fetch` downloads every `Entry(key, name, facts)` for the current patch and raises `WikiError` on any failure; `facts` is JSON. Then `await shelf(kind, source, folder)` gives the current patch's `Shelf` (from disk, else downloaded and saved, else the newest copy on disk with `stale=True`; `LibraryError` if there's none), and `newest(kind, folder)` the newest copy on disk without asking anything online. Read the `Shelf`'s `entries` in memory; bump `schema` whenever the facts change, so old copies are downloaded again.
- **Never make a question wait for the download** longer than its look-up's time: answer from the online source (or the stale copy) meanwhile, as `map_places.LibraryPlaces` does with UEX's list (`FIRST_WAIT`).
- The ship data (`data.py`) came first and keeps its own file and format.

## Rules

- **Resolve names in code, not by Claude retrying.** Speech-to-text writes "quantanium", "S F nine", "cutty black". Match against the source's own names, try a few spellings, and keep a fuzzy cutoff high enough that "unobtainium" isn't Quantainium (0.88 in `mining.py`).
- **A best guess beats a question back.** With two to four matches, answer the likeliest and name the others (`also_matches`, `also_places`). Above `GUESS_AMONG`, say "name one".
- **A miss is a result** (`not_found`, closest names), not `failure()`. Keep `failure()` for the source being down.
- **A name in the wrong look-up says where it belongs.** The Wiki API's unified search (`wiki.search`, `/api/search`) finds ships and items at once: `item_lookup` says `is_a_ship`, `ship_lookup` says `is_an_item` (#153). It matches a substring only, so it never replaces the spellings, a ship it names must still fit the words as said ("Mantis gatling" isn't the RSI Mantis), and a slow or failed search leaves the answer as it was. It allows 60 requests a minute: keep its answers (`Fresh`), and never log the query, which is the player's words.
- **One request beats many.** A commodity's routes come in one `/commodities_routes?id_commodity=N` call, not station by station. UEX caps that list at 500 (`ROUTES_CAP`). With a start too, ask from the start for that commodity (`id_planet_origin=P&id_commodity=N`, or each of a station's few terminals at once), not the commodity's whole list first (#150). Terminals asked at once that don't answer within `PART_SECONDS` are left out, not waited for.
- **Time it against the live APIs** with `tools/bench/lookup_times.py` (free) before changing a look-up's `seconds`.
- **Results are compact JSON with their source.** Each is a tool result in Claude's context, so keep it small.
- **Time:** a look-up has `seconds` (3-5 s, fitted to timings with `tools/bench/lookup_times.py`, #150), and the request has a deadline (`LOOKING_SECONDS`, `LOOKING_LIMIT` in `runtime/asking.py`).

## Testing

- `tests/fakes/fake_uex.py` and `fake_wiki.py` script the APIs, so tests need no network.
- Check a change against the live API too (free): run the look-up directly with `uv run python -c ...`, using the questions from `src/tycho/packs/star-citizen/eval/cases.toml`.

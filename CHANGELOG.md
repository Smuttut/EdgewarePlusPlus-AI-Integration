## Edgeware++ -AI-Integration Patch Notes

**Version 1.1.1 hotfix**

- **More broken packs fixed**: fallback packs whose moods came only from caption/prompt sources (with no media assigned to any mood) now have their media partitioned across those moods, with the pack name used as a display hint for the AI.

**Version 1.1**

- **Reasoning effort setting**: new AI tab dropdown (`none` / `low` / `medium` / `high` / `xhigh`, default `none`) sent as a top-level `reasoning_effort` on every chat call, replacing the hardcoded `enable_thinking` flag. All chat calls now go through one centralized helper that reads the temperature, reasoning effort, and prompt timeout settings live, and no longer caps `max_tokens` — a new Prompt timeout setting (default 300s) is the guard. Vision now uses the global temperature setting too.
- **Packs without moods**: packs with no `index.json` / `media.json` now get a synthesized mood named after the pack, so dynamic AI corruption can pre-analyze, rank, and filter media instead of stalling at level 1 with no popups. AI-returned mood names are also guarded against phantoms that have no media behind them.


**Version 1.0**

Release version. First official release of the Edgeware++ -AI-Integration mod, based on upstream Edgeware++ v21.1.

Older upstream patch notes can be found in the [main Edgeware++ repo](https://github.com/araten10/EdgewarePlusPlus/blob/main/CHANGELOG.md).

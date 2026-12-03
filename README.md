# Beta 1.7.3 Accurate

Mappings for Minecraft Beta b1.2_02 to b1.7.3, and the tools that use them to produce a b1.7.3 decompile that recompiles and runs.

- Mappings for all 45 builds in that range: 24 clients and 21 servers, test builds included. Every class, field and method has a name, and a member keeps the same name in all builds.
- No community mappings (MCP, Yarn, RetroMCP and so on) were used as input or reference.
- The b1.7.3 client and server recompile with 0 errors. From the same save and place, the recompiled client draws the same picture as the original.

**This repository has no game files and no decompiled source.** `scripts/regenerate.py` downloads the public builds and produces the source on your machine.

## Where the names come from

| Tag | Meaning |
|---|---|
| `official` | The member is in the named dev jar `b1.2_02-20110517`, or overrides one that is. Also names the game jars never obfuscated (note `kept`). |
| `pe` | Found in the Pocket Edition source and matched by what the code does. |
| `inferred` | Named from evidence, which is in the note: a string in the jars, dev-jar vocabulary, PE source, or what the code does. |

The inferred names were chosen by an AI model (Claude). It knows later Minecraft mappings from its training, so it cannot be proven that none of them influenced a name. Names recognised as recalled were replaced unless a jar string or a dev/PE name dictates them. `names/quarantine.tsv` lists the removed ones. `names/batches/` is history and must not be applied again.

## Contents

| Path | What it is |
|---|---|
| `mappings/<side>/<build>.tsv` | Obfuscated name, readable name, tag and note |
| `mappings/<side>/<build>.tiny` | The same as Tiny v2 (`obf` -> `named`), with parameter names |
| `mappings/<side>/<build>.params.tsv` | Parameter names only |
| `names/` | Inferred and PE names with their evidence |
| `matches/manual/` | Hand-made corrections to the matcher, with reasons |
| `patches/` | Fixes for decompiler mistakes |
| `scripts/` | Matcher, name assignment, remapper, build and checks |
| `GOAL.md`, `HANDOFF.md` | Decisions, pipeline and checks in detail |

## Regenerating

Made and tested on Windows with Python 3.14 and a JDK (17 or newer); it also needs `git` on the PATH.

1. Put the dev jar in this folder as `b1.2_02-20110517 (1).jar` (SHA-1 `a9b9522e7b4c1738209694e0546cb9f980401804`). It is not included and the script does not download it.
2. Run `python -I scripts/regenerate.py`.

It takes about 10 minutes, stops at the first step that fails, and writes `src/` and `build/`. The last step opens game windows; `--no-run` leaves it out. The check of the `pe` names needs the Pocket Edition source and is skipped when that folder is missing.

## Limits

- Local variables, and parameters without a matching PE declaration, are named `varN`.
- The running game was checked with short automated tests, not with long play.

Not affiliated with Mojang or Microsoft. Minecraft is their property.

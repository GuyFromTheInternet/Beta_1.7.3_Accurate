# Beta 1.7.3 Accurate

Mappings for Minecraft Beta b1.2_02 to b1.7.3, and the tools that use them to produce a b1.7.3 decompile that recompiles and runs.

- Mappings for all 45 builds in that range: 24 clients and 21 servers, test builds included. Every class, field and method has a name, and a member keeps the same name in all builds.
- Every parameter and local variable of the b1.7.3 client and server has a name too.
- No community mappings (MCP, Yarn, RetroMCP and so on) were used as input or reference.
- The b1.7.3 client and server recompile with 0 errors. From the same save and place, the recompiled client draws the same picture as the original.

**This repository has no game files and no decompiled source.** `scripts/regenerate.py` downloads the public builds and produces the source on your machine.

## Where the names come from

| Tag | Meaning |
|---|---|
| `official` | The member is in the named dev jar `b1.2_02-20110517`, or overrides one that is. Also names the game jars never obfuscated (note `kept`). |
| `pe` | Found in the Pocket Edition source and matched by what the code does. |
| `inferred` | Named from evidence, which is in the note: a string in the jars, dev-jar vocabulary, PE source, or what the code does. |

Parameters and local variables use the same tags (`names/locals/`, 25,132 variables in client and server together):

| Tag | Variables | Meaning |
|---|---|---|
| `official` | 3,639 | From the dev jar's own variable tables. Only its `net/minecraft/client` and `net/minecraft/isom` classes have them. |
| `pe` | 9,060 | From the same function in the Pocket Edition source: its header, or its body aligned with the Java body. |
| `inferred` | 12,433 | From a rule (same code elsewhere, the parameter a value is passed to, ...) or chosen by reading the code. The note says which. |

The inferred names were chosen by an AI model (Claude), by rules it wrote or by reading the code. It knows later Minecraft mappings from its training, so it cannot be proven that none of them influenced a name. Names recognised as recalled were replaced unless a jar string or a dev/PE name dictates them. `names/quarantine.tsv` lists the removed ones. `names/batches/` is history and must not be applied again.

## Contents

| Path | What it is |
|---|---|
| `mappings/<side>/<build>.tsv` | Obfuscated name, readable name, tag and note |
| `mappings/<side>/<build>.tiny` | The same as Tiny v2 (`obf` -> `named`), with parameter names |
| `mappings/<side>/<build>.params.tsv` | Parameter names only |
| `names/` | Inferred and PE names with their evidence |
| `names/locals/` | Names of the b1.7.3 parameters and local variables, each with tag and note. `hand.txt` holds the ones chosen by reading the code. |
| `matches/manual/` | Hand-made corrections to the matcher, with reasons |
| `patches/` | Fixes for decompiler mistakes |
| `scripts/` | Matcher, name assignment, remapper, build and checks |
| `GOAL.md`, `HANDOFF.md` | Decisions, pipeline and checks in detail |

## RetroMCP

[RetroMCP-Beta_1.7.3_Accurate](https://github.com/GuyFromTheInternet/RetroMCP-Beta_1.7.3_Accurate), a fork of RetroMCP (the tool; none of RetroMCP's mapping data is used), decompiles b1.7.3 with these names, including every parameter and local variable, and reobfuscates and builds mods. Download it from its [releases](https://github.com/GuyFromTheInternet/RetroMCP-Beta_1.7.3_Accurate/releases). `scripts/export_retromcp.py` writes its data (mappings with variable tables, patches) and checks the fork's decompile, recompile and reobfuscation against `src/`.

## Regenerating

Made and tested on Windows with Python 3.14 and a JDK (17 or newer); it also needs `git` on the PATH.

1. Put the dev jar in this folder as `b1.2_02-20110517 (1).jar` (SHA-1 `a9b9522e7b4c1738209694e0546cb9f980401804`). It is not included and the script does not download it.
2. Run `python -I scripts/regenerate.py`.

It takes about 15 minutes, stops at the first step that fails, and writes `src/` and `build/`. The game start step opens game windows; `--no-run` leaves it out. When the RetroMCP fork is in a folder `RetroMCP` next to this one, the last step writes its data; `--no-fork` leaves it out. Two checks (`pe` names, variable names) need the Pocket Edition source and are skipped when that folder is missing.

## Limits

- An inferred variable name says what the variable does. It is not necessarily the word Mojang used.
- Javac drops unused variables and merges others, so the original source can have had more or other locals than the decompile shows.
- Local variables are named for b1.7.3 only. Other builds get parameter names where the method is the same member with the same signature.
- The running game was checked with short automated tests, not with long play.

Not affiliated with Mojang or Microsoft. Minecraft is their property.

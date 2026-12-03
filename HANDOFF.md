# b1.7.3 Accurate Decompile — Handoff

Written 2026-12-02 at the end of an exploratory session. Read this first.

## Goal

Build the most accurate Minecraft **Beta 1.7.3** decompile possible, **from scratch**:

- Official Mojang names wherever b1.7.3 code descends from code in the named b1.2_02 dev jar.
- Mojang-style **inferred** names for everything added after b1.2_02, each tagged as inferred.
- Every name carries a provenance tag, so official and inferred names are always distinguishable.
- Inputs: official/archived jars + the dev jar + the best current Java decompiler (Vineflower unless something better is found).
- End product: source that recompiles and runs.
- **Scope extended 2026-12-02:** also mappings (with provenance) for every intermediate build b1.2_02 → b1.7.3, clients and servers. Full spec, decisions and Done criteria: `GOAL.md`.

## Hard rules

1. **No community mappings at all** — no RetroMCP, MCP, Yarn, Feather, Biny, etc. Not as input, not as a reference, not for comparison.
3. Match by **what code does** (bytecode/structure/references), not by member names or positions alone.

## Input: the dev jar

`b1.2_02-20110517 (1).jar` in the project root. Verified facts:

- Class, method and field names are **unobfuscated Mojang names** — e.g. `net.minecraft.world.level.tile.Tile`, `net.minecraft.world.level.Level`, `net.minecraft.world.entity.Entity` (fields `xo yo zo`, `x y z`, `xd yd zd`, `yRot xRot`, `bb`), `net.minecraft.world.item.ItemInstance`, `net.minecraft.world.phys.AABB`, `com.mojang.nbt.CompoundTag`, `util.Mth` (note: top-level `util` package).
- **Generic `Signature` attributes are present** (e.g. `Tile implements Descriptive<Tile>`, `ListTag<DoubleTag>`). The public obfuscated jars likely lack these — matched members could get generics restored (verify).
- **Debug info in part of the jar** (checked 2026-12-03; this line used to say there was none): 170 of 203 `net/minecraft/client` classes and all 7 `net/minecraft/isom` classes have LocalVariableTable, LineNumberTable and SourceFile. They give the parameter names of 664 methods and about 4,020 variable names in total. `world`, `network`, `nbt` and `util` have none.
- Class file major version 49 (Java 5 target). Built with Ant 1.8.2 on Apple JDK 1.6.0_24. Classes dated 2011-05-12, jar signed 2011-05-17 (META-INF/CODESIGN.*).
- Feature set is b1.2_02 (cake, dispenser, note block, lapis, sandstone; no beds, no repeaters).
- ~570 non-library classes (plus bundled jcraft/jorbis and paulscode libs).
- Contains extras that look dev-only, e.g. `net.minecraft.client.gamemode.XperiaMode` and `net.minecraft.client.gamemode.secret.*`. Confirm which classes have no counterpart in the public b1.2_02 jar during matching; don't assume.
- It was built months after b1.2_02's public release (Jan 2011), so its code may differ slightly from public b1.2_02. Matching against the public jar will show how much.

## Other inputs: version jars

Matching through intermediate builds in small steps should be far more reliable than one jump from b1.2_02 to b1.7.3 (~6 months of changes).

**Omniarchive** (clients and servers, including test builds):
- Client index: https://omniarchive.net/archive/java/client/beta/
- Server index: https://omniarchive.net/archive/java/server/beta/
- Direct URLs follow `https://vault.omniarchive.uk/archive/java/client-beta/<major>/<id>.jar` and `.../server-beta/<major>/<id>.jar`.

Relevant chain (b1.2_02 → b1.7.3):
- Client: b1.2_02, b1.3-1713, b1.3-1733, b1.3-1750, b1.3_01, b1.4-1507, b1.4-1634, b1.4_01, b1.5, b1.5_01, b1.6-tb3 (in `b1.6/pre/`), b1.6, b1.6.1–b1.6.6, b1.7, b1.7_01, b1.7.2, b1.7.3. (There is also a `b1.2_02-launcher.jar`; check how it differs.)
- Server: b1.2_01 (no b1.2_02 server exists), b1.3-1647, b1.3-1731, b1.4, b1.4_01, b1.5, b1.5_01, b1.5_02, b1.6-tb3, b1.6-trailer (in `b1.6/pre/`), b1.6, b1.6.1–b1.6.6, b1.7, b1.7_01, b1.7.2, b1.7.3.

**Mojang** (clients only — the manifest has no server jars for these betas):
- Manifest: https://piston-meta.mojang.com/mc/game/version_manifest_v2.json
- b1.7.3 client: https://launcher.mojang.com/v1/objects/43db9b498cb67058d2e12d394e6507722e71bb45/client.jar (SHA1 `43db9b498cb67058d2e12d394e6507722e71bb45`). Use it to verify the Omniarchive b1.7.3 client.
- Version JSONs exist on the manifest for b1.2_02, b1.3b, b1.3_01, b1.4, b1.4_01, b1.5, b1.5_01, b1.6–b1.6.6, b1.7, b1.7.2, b1.7.3 (they also list LWJGL etc. libraries needed to run).

## Matching pitfalls already observed (Mojang names only)

Seen by comparing the dev jar's code with b1.7.3 code:

- `Entity.isInWater()` in b1.2_02 is not a getter: it calls `level.checkAndHandleWater(bb.grow(0, -0.4, 0), Material.water, this)`. In b1.7.3 that body still exists, but a **new trivial getter** returning the `wasInWater` flag also exists. Only one can take the official name `isInWater`; decide which by evidence, and give the other an inferred name with a note.
- `AABB` in b1.2_02 has `grow` (symmetric inflate), `expand` (directional) and `shrink` (directional contract). b1.7.3 adds a **new symmetric contract** (the inverse of `grow`). It is new, not `shrink` — same "shape", different behaviour.
- `Entity.move` gained a cobweb slowdown block (cobwebs arrived in b1.6) and a new boolean field for it; the surrounding code is unchanged.
- In `Entity`, field declaration order and method order are mostly preserved between versions. Useful as a signal, not proof.
- Class hierarchy survives intact, e.g. `Animal → PathfinderMob → Mob → Entity`, `Player → Mob`, `Monster → PathfinderMob`.

## Environment notes

- Windows 11; Git Bash and PowerShell. JDK 17.0.8 (Temurin) on PATH; JDK 21 at `C:\Program Files\Java\jdk-21`. Python 3.14. No Maven/Gradle installed. Network to Mojang, GitHub, Maven Central and Omniarchive works.
- Vineflower: latest on Maven Central was **1.12.0** as of 2026-12-02 (`org.vineflower:vineflower`). In the previous session, Claude Code's auto-mode safety check blocked downloading and running it once. The user has since explicitly asked for the best decompiler; if it's blocked again, ask the user to approve it.

## Decisions

Settled in `GOAL.md` (naming era 2011, provenance tags, parameter names, servers included). Open questions are at the end of this file.

## Suggested pipeline

1. Download the jar chain into `jars/`, record SHA1s.
2. Matcher (Java + ASM, or Python): first dev b1.2_02 ↔ public b1.2_02 (should be near 1:1), then step through the intermediate versions to b1.7.3. Record match confidence.
3. Emit mappings with a provenance column (official / inferred).
4. Name unmatched b1.7.3 members in Mojang style; tag them inferred.
5. Remap the b1.7.3 jar, decompile with Vineflower, restore generics where safe, name parameters and locals.
6. Build setup that recompiles and runs (LWJGL 2 from the version JSON).
7. Verify: recompile, launch, and compare recompiled bytecode against the original.

## Pipeline status (updated 2026-12-03)

**One script does everything:** `python -I scripts/regenerate.py` (about 15 minutes; `--no-fetch`, `--no-run` and `--no-fork` leave out steps). It stops at the first step that fails. Before the variable names were added (2026-12-03) it was run in a folder that held only the inputs: it downloaded all 45 builds there (same SHA1s), and its `mappings/` and `src/` were byte-identical to the project's.

Inputs kept by hand: `builds.json`, the dev jar, `names/*.tsv`, `names/locals/`, `matches/manual/`, `patches/`, `scripts/`. All the rest (`jars/`, `libs/`, `tools/`, `work/`, `mappings/`, `src/`, `build/`) is produced.

Steps (all in `scripts/`, run with `python -I`):
- `fetch.py` downloads all 45 builds (`builds.json`), ASM, Vineflower, LWJGL natives. SHA1s in `jars/sha1.json`.
- `match_all.py` / `match_pair.py` / `matcher.py`: behaviour-based matcher (fixed names, exact code, override propagation, instruction-alignment votes, guarded fuzzy, sandwich). `anchorlib.py` reads what the game registers by id or name (packets, tiles, items, stats, options, ...) and corrects matches with it.
- `lineage.py`: unions matches into lineages. `names.py`: name groups, priority official > pe > inferred. `libnames.py`: names of the bundled Argo library.
- `emit.py`: `mappings/<side>/<build>.tsv` + `.tiny` + `.params.tsv`.
- `extras.py` (+ `generics.py`, `throws.py`, `params.py`): inner classes, generic signatures (dev jar, Argo jar, inferred), throws clauses, parameter names.
- `build_src.py <side>:b1.7.3`: remap -> Vineflower -> `patches/` -> variable names -> javac. Exits with an error when a patch fails, a variable has no name or javac reports an error. `work/raw/<side>` keeps the source with `varN` names; `--raw` stops there.
- `localnames.py`: writes `names/locals/<side>.tsv` from the dev jar's tables, the PE source, `names/locals/hand.txt` and rules. `java/Locals.java` lists the variables with their positions (javac tree API); `bodies.py` aligns method bodies (Java, dev, PE C++, Argo). Run it after a change to member names, patches or the decompile step: `build_src.py <side>:b1.7.3 --raw` for both sides, `localnames.py`, `emit.py`.
- `make_patches.py <side>`: rewrites the patch files from its rules after `build_src.py ... --unpatched`. Needed only when names or Vineflower's output changed around a fix.

Checks, all steps of `regenerate.py`:
- `verify.py`: every class, field and method of all 45 jars has a name, no placeholder, one name per lineage, no collisions, jar SHA1s.
- `anchors.py`: no registration key splits (765 keys). `check_enums.py`: every enum constant has the name that the jar keeps as a string (2606 checked).
- `audit_names.py --check`: every `pe` name occurs in the PE source and every inferred name has a note.
- `localnames.py --check`: the names in `names/locals/` are what the evidence gives. `check_locals.py <side>`: no `varN` is left, dev-jar parameter names are kept, and the source with and without variable names compiles to the same class files.
- `check_bodies.py --check`: no method fits another dev method of its class clearly better than its namesake. Known exceptions with reasons are in `matches/manual/bodies_ok.txt`.
- `check_overrides.py`: every bridge method of the original exists after recompiling. `check_anonymous.py`: every anonymous class of the original has a recompiled one with the same content (they are numbered differently). `bytediff.py <side> --conversions`: no added or lost number conversion. `bytediff.py <side> --effects` lists methods whose constants, calls, fields or arithmetic differ; read it after changing anything in the decompile step.
- `run_test.py`: recompiled client into a new world, then original bytecode and recompiled classes on a copy of that world, same place, screenshots compared; recompiled server up to "Done"; a client joins a server on 127.0.0.1, chats and picks up items the server gives it (recompiled with recompiled, and each recompiled side with the original bytecode of the other).
- `export_retromcp.py [fork dir]` (last step; skipped without `../RetroMCP` or with `--no-fork`): data for the RetroMCP fork in `<fork>/data/b1.7.3/`. Tiny v2 with a `p`/`v` line for every variable, and an attributes file with generics, inner classes, throws and the variable tables. The tables come from `src/<side>` compiled with `-g -parameters`; `java/LvtExport.java` carries them over to the original bytecode (identical methods directly, others by instruction alignment). Anonymous classes are renumbered the way javac numbers them in the decompiled source. It then builds the fork and decompiles with it in `work/retromcp`. A token difference to `src/<side>` goes into `<side>.patch` only if the bytecode needs it (18 client and 8 server changes). With the patches, every class must compile to the same bytes as `src/<side>` (javac `-g:none`). Reobfuscation must give original names, resolve every reference and pass JVM access rules (`java/ReobfCheck.java`), with the unchanged source and with a changed `Minecraft`/`MinecraftServer`. About 3 minutes. `--check` compares instead of writing.

The game tests need the desktop: windows open, and a lost focus opens the pause menu (both harnesses close it again; the single-player one only since 2026-12-03, when it timed out because of that). On 2026-12-03 the multiplayer test failed several times, also with the original client on the original server. All were faults of the test player (`JoinServer.java`), found from saved worlds: it did not swim and drowned when the spawn was over deep water (found by the user); its step up a block never ran, because it read `onGround` after a move without a downward part, which clears it; it stopped on the edge of a ledge above dirt further down. Fixed; replays of those worlds and 18 runs in random worlds then passed with both clients. Every run has a random spawn. A timeout now prints the positions of player and items.

**"It compiles and starts" is not enough.** The first build that passed both had wrong chunk display lists (a local typed `byte`, so `+= 3` overflowed) and three lost overrides (player name tag, bed position, creeper charge). Always compare with the original.

Matching decisions with evidence (see also matches/manual):
- `Entity.isInWater` = the checkAndHandleWater computation (b1.5+: `j_`), supported by ItemEntity's override and PE. The b1.5 getter is new; Squid's override moved to it (lineage broken).
- `Level.getTopSolidBlock` follows the modified body in b1.6 (PE has the liquid check); the unchanged copy is new.
- Server `getBlocksAndData` (3 classes) and `Level.removeEntityImmediately` were linked to the client's `setBlocksAndData` and `ensureAdded` and so had a wrong `official` name. The dev jar has both of each pair and ProGuard kept one per side. Cut in `matches/manual/lineage_breaks.txt` (found by `check_bodies.py`, 2026-12-03).
- `Level.tileEntityList` stays the main list in b1.7 (the new list is the pending one).

## Naming status (updated 2026-12-03)

- Every class, field and method of all 45 builds is named. Lineages: classes 867 (649 official, 33 pe, 185 inferred); fields 3201 official, 210 pe, 729 inferred; methods 5898 official, 295 pe, 747 inferred. The inferred ones include 275 names from the Argo jar and 9 enum strings. The 108 lineages shown as `placeholder` in `work/names.json` are javac members (accessors, captured variables, outer instances) that `emit.py` names in javac style.
- Parameters and local variables of b1.7.3: 15,304 in the client (3,634 official, 4,919 pe, 6,751 inferred) and 9,828 in the server (5 official, 4,141 pe, 5,682 inferred). About 2,200 entries in `names/locals/hand.txt` were chosen by reading the code; the other inferred ones come from rules.
  - How often a rule agrees with the official name, measured on the client variables that have one: PE bodies 95-97%, same code 92-99%, override family 94%, parameter a value is passed to 91%, type vocabulary 78-83%. Rules that did badly for locals (passed as, read from, result of: 14-25%) are used only when nothing else names the variable.
  - PE words that only fit C++ are not taken over (`bitStream`).
- PE source: all 5,400 function bodies in 607 files were aligned with the Java bodies, and all headers were compared with the classes that have inferred members (2026-12-03). Before that it had only been searched. About 20 names were corrected to PE's and about 30 changed their tag to `pe`.
- Names recalled from mappings were removed in three passes, the last over the whole list; see "Naming corrections" in GOAL.md. `names/quarantine.tsv` is a record only. Do not re-apply `names/batches/` up to m09 or m13.
- To change a name: edit `names/inferred.tsv` or `names/pe.tsv` (node key, name, note), then run `regenerate.py --no-fetch`. New evidence goes in the note.

## Not done, on purpose

- Local variable names for the builds other than b1.7.3 (they are not decompiled).
- Audio resources download from a dead Mojang address, so sounds are missing in the test; that is the original's behaviour too.

## Open questions

None. The last one, how strictly "none from memory" applies, was decided by the user on 2026-12-03; see "Memory rule" in GOAL.md.

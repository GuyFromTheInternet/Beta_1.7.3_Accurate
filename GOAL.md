# Goal (set 2026-12-02)

Make a full, accurate b1.7.3 decompile with mappings, following HANDOFF.md's rules.

- Use no community mappings at all, and none from memory.
- Download every client and server build from b1.2_02 to b1.7.3, including test builds.
- Match the dev jar to the public b1.2_02 jar. Then match build to build, by what the code does, until b1.7.3.
- Use official names where a member comes from the dev jar. Otherwise infer a name in the dev jar's 2011 style, and tag each name with its provenance.
- Write mappings for every intermediate build too, with one consistent name per member across all builds.
- Remap b1.7.3 and decompile it with Vineflower. It must recompile with 0 errors and run into a world.

**Done when:** every build has complete mappings, b1.7.3 recompiles and runs, and one script regenerates all of it.

## Decisions

- **Naming era:** 2011 dev-jar names (`Tile`, `ItemInstance`, `Mob`, `Level`); inferred names in the same style.
- **Provenance tags** (decided 2026-12-02), highest priority first:
  - `official`: the name comes from the dev jar `b1.2_02-20110517 (1).jar`, carried through code matches.
  - `pe`: a Mojang name found in the Pocket Edition v0.6.1 C++ source (`D:\Downoloads\Pocket\reference\Original-Pe`, ported from Java with `tools/JConvert.py`). It is matched by behaviour, never by name alone. The dev jar wins on conflict. PE names date from 2011–2013, so a few may be renames made after b1.7.3.
  - `inferred`: named from what the code does, in the dev jar's style.
- **Parameter and local variable names** (asked for by the user 2026-12-03): every parameter and local variable of b1.7.3 has a name with a tag and a note, in `names/locals/`. Order of evidence: the dev jar's variable tables (`official`), the PE source (`pe`), rules and reading the code (`inferred`).
- **Memory rule** (decided by the user 2026-12-03): the current standard is accepted. Every inferred name cites evidence. A name may equal a later Mojang name only when a jar string or a dev/PE name dictates it (`stat.damageDealt` -> `damageDealt`). It is accepted that the absence of any influence from memory cannot be proven. Community mappings stay forbidden, also for checking.
- **Synthetic members** (javac accessors, switch maps, bridges): javac-style names (`access$000`, `$SwitchMap$...`); bridges take the name of the method they override.
- **Builds:** all 24 clients (including b1.2_02-launcher and the b1.3 PC Gamer demo) and all 21 servers, as listed in `builds.json`. Mojang's b1.2_02 client is byte-identical to Omniarchive's `b1.2_02-launcher.jar`; Omniarchive's `b1.2_02.jar` has the same classes and differs only in signing.

## Naming corrections (2026-12-02)

- About 180 names first tagged `inferred` were recognised from memory of later Mojang mappings or MCP, which the goal forbids. They were taken out of use. Some came back because independent evidence was found (mostly PE code, including Java left in PE comments); the rest were replaced by names built from evidence. `names/quarantine.tsv` lists what was removed; no script reads it.
- `names/batches/*.txt` up to m09 still contain recalled names. They are history only and must not be re-applied.
- Every inferred name must cite its evidence in the note: a string in the jars, dev-jar vocabulary, the PE source, or what the code does. `scripts/audit_names.py --check` enforces that a note exists and that every `pe` name occurs in the PE source. It cannot tell whether a name was recalled; that still depends on the person naming.
- A name may still equal a later Mojang name when a jar string or a dev/PE name dictates the wording (`stat.damageDealt` -> `damageDealt`, dev `LevelListener` + PE `ServerLevel` -> `ServerLevelListener`). `EntityTracker`, once listed here as the example, is now `EntityViewMap`. Accepted by the user on 2026-12-03 (see Decisions).
- `official` is only for the dev jar: the member is in it, or overrides one that is. Names that the jars themselves do not obfuscate (`<init>`, `main`, sound library) are also tagged `official`, note `kept`, because nothing was named. Names from the Argo library jar and enum names kept as strings are `inferred`, with that source in the note. (Until the third pass they were `official`; the user had not approved that.)
- A second pass over the last batches (m13, m15) found 17 more names that only matched later mappings and were not led to by their evidence (for example `getWetShade`, `drawHorizontalLine`). They were replaced and added to `names/quarantine.tsv`. Four names first noted as inferred have a PE source and are now `pe`.
- Third pass: all 1267 rows of `names/inferred.tsv` were read one by one. 42 rows were renamed because they matched a mapping known from memory and their evidence did not dictate the wording (`Lightning.seed`, `noSave`, `forceTick`, `TrackedEntity`, ...). Recalled class names in notes were replaced too. Earlier passes had covered only part of the list.
- Limit of these passes: whoever names things knows later mappings, so "none from memory" cannot be proven. What was checked is that no name recognised as a mapping name is left without evidence that dictates it.
- `Options$Option.FRAMERATE_LIMIT` is a member of its own from b1.6.5 (string in the jar, three-step setting). Before that the constant is the dev jar's `LIMIT_FRAMERATE`.

## Correctness of the recompiled code (2026-12-02)

- Bytecode of all 45 remapped builds was produced without a problem, and each remapped jar has its classes (the PC Gamer demo jar was empty at first because of how its zip is written; fixed in `scripts/java/Remap.java`).
- The decompiled client and server were compared with the original bytecode by effect (`scripts/bytediff.py`). What remains is javac noise: numbering of anonymous classes and accessors, enum `$values`, `x[i] += y` written out. Seven methods had a local of type `byte` that overflowed; fixed in `patches/`. Three overrides were lost for lack of generic signatures; fixed in `scripts/extras.py`.
- Original and recompiled client draw the same picture from the same save (mean pixel difference 0.00).

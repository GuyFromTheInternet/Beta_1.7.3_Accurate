"""Write patches/<side>/*.patch from the unpatched decompile. usage: make_patches.py <client|server>

Run `build_src.py <side>:b1.7.3 --unpatched` first. Needed again only when names or Vineflower's output changed around a fix.
Every rule must match exactly as often as stated, otherwise nothing is written.

Two kinds of fix, all for Vineflower mistakes (the game's bytecode is right):
  * code that does not compile: raw collection types, a lost declaration, a type written as "I"
  * locals typed byte although the original uses int: they compile, but overflow after += (found with bytediff.py --conversions)
"""
import difflib, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = "net/minecraft/"
W = r"(\w+)"
BASIC = (P + "world/level/levelgen/feature/BasicTree.java", [
    ("int loop counter along a limb", r"byte var15 = 0;", "int var15 = 0;", 1),
    ("int loop counter along a line", r"byte var14 = 0;", "int var14 = 0;", 1),
    ("the original converts the height to float first", r"this\.height \* 0\.3", "(float)this.height * 0.3", 1)])
RANDOM = (P + "world/level/levelgen/RandomLevelSource.java", [("int cactus count", r"byte var84 = 0;", "int var84 = 0;", 1)])
SKY = (P + "world/level/levelgen/SkyLevelSource.java", [("int cactus count", r"byte var66 = 0;", "int var66 = 0;", 1)])
STATS = (P + "stats/Stats.java", [("element type", rf"HashSet {W} = new HashSet\(\);", r"HashSet<Integer> \1 = new HashSet<>();", 1)])
SHAPE = (P + "world/item/crafting/ShapelessRecipy.java", [
    ("element type", rf"ArrayList {W} = new ArrayList<>\(this\.ingredients\);", r"ArrayList<ItemInstance> \1 = new ArrayList<>(this.ingredients);", 1)])
MOB = (P + "world/level/MobSpawner.java", [
    ("element type", rf"List {W} = {W}\.getMobs\({W}\);", r"List<Biome.MobSpawnerData> \1 = \2.getMobs(\3);", 1),
    ("lost declaration", rf"( +)try \{{\n( +){W} = \(Mob\){W}\.mobClass", r"\1Mob \3;\n\1try {\n\2\3 = (Mob)\4.mobClass", 1)])

RULES = {
    "client": [
        (P + "client/renderer/Textures.java", [
            ("int[] written as I", rf"\bI {W} = null;", r"int[] \1 = null;", 1),
            ("casts not needed", rf"this\.pixelsMap\.put\({W}, \(int\[\]\){W}\);\n( +)return \(int\[\]\)\2;", r"this.pixelsMap.put(\1, \2);\n\3return \2;", 1)]),
        (P + "client/renderer/entity/EntityRenderDispatcher.java", [
            ("wildcard capture", rf"this\.getRenderer\({W}\.getSuperclass\(\)\)", r"this.getRenderer((Class<? extends Entity>)\1.getSuperclass())", 1)]),
        (P + "client/renderer/tileentity/TileEntityRenderDispatcher.java", [
            ("wildcard capture", rf"this\.getRenderer\({W}\.getSuperclass\(\)\)", r"this.getRenderer((Class<? extends TileEntity>)\1.getSuperclass())", 1)]),
        STATS, SHAPE, MOB,
        (P + "client/renderer/LevelRenderer.java", [("int display list number", r"byte var2 = 0;", "int var2 = 0;", 1)]),
        (P + "client/MemoryTracker.java", [("int list index", r"for \(byte var0 = 0;", "for (int var0 = 0;", 1)]),
        (P + "client/gui/Font.java", [("int text height", r"byte var6 = 0;", "int var6 = 0;", 1)]),
        BASIC, RANDOM, SKY],
    "server": [
        (P + "server/ServerCommandHandler.java", [
            ("element type", rf"Set {W} = this\.server\.players\.getWhiteList\(\);", r"Set<String> \1 = this.server.players.getWhiteList();", 1)]),
        STATS, SHAPE, MOB, BASIC, RANDOM, SKY],
}


def main():
    side = sys.argv[1]
    files = {}
    for i, (rel, rules) in enumerate(RULES[side], 1):
        raw = open(os.path.join(ROOT, "src", side, rel), encoding="utf-8", newline="").read()
        new = raw
        for why, pat, rep, n in rules:
            new, got = re.subn(pat, rep, new)
            if got != n:
                sys.exit(f"{rel}: rule \"{why}\" matched {got} times instead of {n}; is src/{side} unpatched?")
        diff = difflib.unified_diff(raw.splitlines(True), new.splitlines(True), "a/" + rel, "b/" + rel)
        why = "# " + "; ".join(r[0] for r in rules) + "\n"
        files[f"{i:02d}-{os.path.basename(rel)[:-5]}.patch"] = why + "".join(diff)
    d = os.path.join(ROOT, "patches", side)
    os.makedirs(d, exist_ok=True)
    old = {f for f in os.listdir(d) if f.endswith(".patch")} - set(files)
    if old:
        sys.exit(f"patches/{side} has files without a rule, remove or add them: {sorted(old)}")
    for name, text in files.items():
        open(os.path.join(d, name), "w", encoding="utf-8", newline="\n").write(text)
    print(f"{side}: {len(files)} patches written")


if __name__ == "__main__":
    main()

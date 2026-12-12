"""Fetch the CC0 grass texture of the twins' lawn material (twinmodel.export.lawn, ue/twin_lawn.py).

    python tools/fetch_lawn_textures.py            # into the cache (default ~/.cache/twinmodel/lawn)
    python tools/fetch_lawn_textures.py --dest DIR

ambientCG's Grass004 at 2K (and, for the round-77 look, Grass001 and Ground003: fetch_look) (CC0 1.0, https://ambientcg.com/view?id=Grass004): a short mixed lawn, about
1.6 m across. The colour, DirectX normal and roughness maps are kept (UE reads DirectX normals); the zip
(40 MB) is not. Too big for git (the repo keeps no file over 100 MB and no binary assets it can fetch), so
tools/ground_photo.py calls this when the cache lacks them and copies the three maps into each export
(textures/lawn/), from where the bake imports them once per level.
"""
import argparse
import io
import os
import sys
import zipfile
from pathlib import Path

ASSET = "Grass004"
RES = "2K"
URL = "https://ambientcg.com/get?file={asset}_{res}-JPG.zip"
MAPS = {"albedo": "Color", "normal": "NormalDX", "roughness": "Roughness"}
TILE_M = 1.6            # metres the texture covers (its blades are 2-4 cm wide at 2048 px)
PROVIDER = "ambientcg_grass004"   # twinmodel.regions.SOURCES
UA = {"User-Agent": "twinmodel-lawn-fetch/0.1"}


def default_dest() -> Path:
    return Path(os.environ.get("TWINMODEL_LAWN_CACHE") or Path.home() / ".cache" / "twinmodel" / "lawn")


def files(dest: Path) -> dict:
    """slot -> path of the maps in ``dest`` (whether they exist or not)."""
    return {k: Path(dest) / f"{ASSET}_{RES}_{v}.jpg" for k, v in MAPS.items()}


def have(dest: Path) -> bool:
    return all(p.exists() and p.stat().st_size > 1000 for p in files(dest).values())


def fetch(dest: Path = None, session=None) -> dict:
    """The maps (slot -> path), downloaded once. Raises on failure (the caller falls back to the photo)."""
    dest = Path(dest or default_dest())
    if have(dest):
        return files(dest)
    import requests
    s = session or requests.Session()
    r = s.get(URL.format(asset=ASSET, res=RES), headers=UA, timeout=300)
    r.raise_for_status()
    dest.mkdir(parents=True, exist_ok=True)
    want = files(dest)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        for slot, path in want.items():
            member = next((n for n in z.namelist() if n.endswith(f"_{MAPS[slot]}.jpg")), None)
            if member is None:
                raise RuntimeError(f"{ASSET}: no {MAPS[slot]} map in the zip")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(z.read(member))
            tmp.replace(path)
    return want


# The lawn look of realism round 77 (ue/twin_materials.LOOK_SHARED): a second, darker and denser grass and a worn
# ground (soil with sparse grass) for a lawn's edges and shade holes, both ambientCG CC0 at 2K like Grass004.
LOOK = {"albedo_b": ("Grass001", "Color"), "normal_b": ("Grass001", "NormalDX"),
        "wear_d": ("Ground003", "Color"), "wear_n": ("Ground003", "NormalDX")}
LOOK_TILE_M = {"Grass001": 1.4, "Ground003": 2.1}     # ambientCG's stated size (Ground003: about that of Ground037)
LOOK_PROVIDERS = ("ambientcg_grass001", "ambientcg_ground003")


def look_files(dest: Path) -> dict:
    return {k: Path(dest) / f"{a}_{RES}_{m}.jpg" for k, (a, m) in LOOK.items()}


def fetch_look(dest: Path = None, session=None) -> dict:
    """The look maps (slot -> path), downloaded once per asset. Raises on failure (the bake then keeps the
    round-73 lawn)."""
    dest = Path(dest or default_dest())
    want = look_files(dest)
    if all(p.exists() and p.stat().st_size > 1000 for p in want.values()):
        return want
    import requests
    s = session or requests.Session()
    dest.mkdir(parents=True, exist_ok=True)
    for asset in sorted({a for a, _ in LOOK.values()}):
        slots = {k: m for k, (a, m) in LOOK.items() if a == asset}
        if all(want[k].exists() and want[k].stat().st_size > 1000 for k in slots):
            continue
        r = s.get(URL.format(asset=asset, res=RES), headers=UA, timeout=300)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            for slot, m in slots.items():
                member = next((n for n in z.namelist() if n.endswith(f"_{m}.jpg")), None)
                if member is None:
                    raise RuntimeError(f"{asset}: no {m} map in the zip")
                tmp = want[slot].with_suffix(".part")
                tmp.write_bytes(z.read(member))
                tmp.replace(want[slot])
    return want


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dest", default=None)
    a = ap.parse_args(argv)
    for slot, p in {**fetch(a.dest), **fetch_look(a.dest)}.items():
        print(f"{slot}: {p} ({p.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

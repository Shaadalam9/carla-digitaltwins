"""Grass blades on a twin's lawns (realism round 77, look77): CARLA's own grass clusters planted as foliage in a baked
level at the points tools/grass_scatter.py found on its lawn masks.

    UnrealEditor-Cmd <uproject> -run=pythonscript -script="<abs>/ue/twin_grass.py --points FILE Name"
    UnrealEditor-Cmd <uproject> -run=pythonscript -script="<abs>/ue/twin_grass.py --off Name"     # remove them
    UnrealEditor-Cmd <uproject> -run=pythonscript -script="<abs>/ue/twin_grass.py --info"         # mesh sizes only

The texture alone (twin_lawn.py's look) is flat: no silhouettes against a kerb, no parallax. Foliage instances
(hierarchical instanced meshes, culled per cluster) of /Game/Carla/Static/Vegetation/Grass/SM_GrassCluster*, random
turn and size, tilted to the ground's normal, no collision, no shadows (MESHES, CULL_CM: visible to ~35 m, fading
from START_CM; the participant view's frame rate is measured with coupled-carla tools/photoreal_profile.py). The
heights come from one downward trace per metre cell that hits the level's own ground tiles (actors *_ground_*): a
point whose cell hits anything else (a bridge, a roof) gets none. Foliage types are shared assets in
/Game/Carla/Static/Lawn/TwinGrass (FT_TwinGrass_<k>); the instances live in the level (its InstancedFoliageActor),
so a rebake of the level drops them: run this again after one. Changes Content/Carla/Maps/Twins/<Name>/<Name>.umap.
"""
import json
import math
import random
import sys

import unreal

FT_DIR = "/Game/Carla/Static/Lawn/TwinGrass"
MESH_DIR = "/Game/Carla/Static/Vegetation/Grass"
MESHES = ("SM_GrassCluster01_A", "SM_GrassCluster01_B", "SM_GrassCluster01_C", "SM_GrassCluster02_A",
          "SM_GrassCluster02_B", "SM_GrassCluster03_A")
START_CM, CULL_CM = 2200, 3500
SCALE = (0.7, 1.15)
EAL = unreal.EditorAssetLibrary


def _log(msg):
    unreal.log("[twin_grass] %s" % msg)


def meshes():
    out = []
    for m in MESHES:
        p = "%s/%s" % (MESH_DIR, m)
        if EAL.does_asset_exist(p):
            out.append(EAL.load_asset(p))
    if not out:
        raise RuntimeError("no grass meshes in " + MESH_DIR)
    return out


def info():
    for m in meshes():
        b = m.get_bounding_box()
        mats = [s.get_editor_property("material_interface") for s in m.get_editor_property("static_materials")]
        _log("%s: size %s cm, %d tris, nanite %s, materials %s" % (
            m.get_name(), b.max - b.min, m.get_num_triangles(0),
            m.get_editor_property("nanite_settings").enabled, [x.get_path_name() if x else None for x in mats]))


def foliage_types():
    """One FoliageType_InstancedStaticMesh per mesh (created once), with the culling and no collision/shadow."""
    EAL.make_directory(FT_DIR)
    tools = unreal.AssetToolsHelpers.get_asset_tools()
    out = []
    for k, mesh in enumerate(meshes()):
        name = "FT_TwinGrass_%d" % k
        path = "%s/%s" % (FT_DIR, name)
        if EAL.does_asset_exist(path):
            ft = EAL.load_asset(path)
        else:
            factory = getattr(unreal, "FoliageType_InstancedStaticMeshFactory", None)
            ft = tools.create_asset(name, FT_DIR, unreal.FoliageType_InstancedStaticMesh, factory() if factory else None)
        ft.set_editor_property("mesh", mesh)
        cull = unreal.Int32Interval()
        cull.min, cull.max = START_CM, CULL_CM
        ft.set_editor_property("cull_distance", cull)
        for prop, val in (("cast_shadow", False), ("collision_with_world", False), ("align_to_normal", True),
                          ("receives_decals", False)):
            try:
                ft.set_editor_property(prop, val)
            except Exception as exc:  # noqa: BLE001
                _log("foliage type %s: %s" % (prop, exc))
        try:
            bi = ft.get_editor_property("body_instance")
            bi.set_editor_property("collision_profile_name", "NoCollision")
            ft.set_editor_property("body_instance", bi)
        except Exception as exc:  # noqa: BLE001
            _log("foliage type collision: %s" % exc)
        EAL.save_asset(path, only_if_is_dirty=False)
        out.append(ft)
    return out


def _world(name, box=None):
    """Loads the level; in a World Partition level (a commandlet loads only the always-loaded actors) also the
    actors within box (lo, hi in cm), so that the traces hit the ground tiles there."""
    level = "/Game/Carla/Maps/Twins/%s/%s" % (name, name)
    if not unreal.get_editor_subsystem(unreal.LevelEditorSubsystem).load_level(level):
        raise RuntimeError("cannot load " + level)
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    wpl = getattr(unreal, "WorldPartitionBlueprintLibrary", None)
    if box is not None and wpl is not None:
        try:
            descs = wpl.get_intersecting_actor_descs(unreal.Box(unreal.Vector(*box[0]), unreal.Vector(*box[1])))
            if descs:
                wpl.load_actors([d.guid for d in descs])
                _log("%s: %d actors loaded" % (name, len(descs)))
        except Exception as exc:  # noqa: BLE001  (not a World Partition level)
            _log("%s: no World Partition actors loaded (%s)" % (name, exc))
    return world, level


def _save():
    if not unreal.EditorLoadingAndSavingUtils.save_dirty_packages(True, True):
        raise RuntimeError("level save failed")


def _ground_hit(world, x, y):
    hits = unreal.SystemLibrary.line_trace_multi(world, unreal.Vector(x, y, 200000.0), unreal.Vector(x, y, -50000.0),
                                                 unreal.TraceTypeQuery.TRACE_TYPE_QUERY1, True, [],
                                                 unreal.DrawDebugTrace.NONE, True)
    for h in hits or []:
        t = unreal.GameplayStatics.break_hit_result(h)
        actor, comp = t[9], t[10]
        if actor is None:
            continue
        names = [actor.get_name()]
        try:
            names.append(actor.get_actor_label())
        except Exception:  # noqa: BLE001
            pass
        try:
            names.append(comp.get_editor_property("static_mesh").get_name())
        except Exception:  # noqa: BLE001
            pass
        if any("_ground_" in n for n in names):
            return t[5], t[7]      # impact point, impact normal
        return None                # something else is above the ground here
    return None


def plant(name, points_file):
    data = json.load(open(points_file))
    xs = [p[0] for pts in data["tiles"].values() for p in pts]
    ys = [p[1] for pts in data["tiles"].values() for p in pts]
    if not xs:
        _log("%s: no grass points" % name)
        return
    world, level = _world(name, ((min(xs) - 1000, min(ys) - 1000, -100000), (max(xs) + 1000, max(ys) + 1000, 300000)))
    fts = foliage_types()
    for ft in fts:
        unreal.InstancedFoliageActor.remove_all_instances(world, ft)
    cells = {}
    per = [[] for _ in fts]
    n_pts = n_miss = 0
    for tag, pts in sorted(data["tiles"].items()):
        for x, y in pts:
            n_pts += 1
            key = (int(math.floor(x / 100.0)), int(math.floor(y / 100.0)))
            if key not in cells:
                cells[key] = _ground_hit(world, key[0] * 100.0 + 50.0, key[1] * 100.0 + 50.0)
            hit = cells[key]
            if hit is None:
                n_miss += 1
                continue
            p, nrm = hit
            # the height at the point from the cell's plane (normal), not the cell centre's
            dz = -(nrm.x * (x - p.x) + nrm.y * (y - p.y)) / max(nrm.z, 0.3)
            rnd = random.Random(x * 73856093 ^ y * 19349663)
            k = rnd.randrange(len(fts))
            s = rnd.uniform(*SCALE)
            rot = unreal.Rotator(0.0, 0.0, rnd.uniform(0.0, 360.0))     # roll, pitch, yaw
            per[k].append(unreal.Transform(unreal.Vector(x, y, p.z + dz - 2.0), rot, unreal.Vector(s, s, s)))
    total = 0
    for ft, tr in zip(fts, per):
        if tr:
            unreal.InstancedFoliageActor.add_instances(world, ft, tr)
            total += len(tr)
    _save()
    _log("%s: %d grass clusters planted of %d points (%d cells traced, %d points not over the ground)" % (
        name, total, n_pts, len(cells), n_miss))


def remove(name):
    world, level = _world(name, ((-1e7, -1e7, -1e6), (1e7, 1e7, 1e6)))
    for ft in foliage_types():
        unreal.InstancedFoliageActor.remove_all_instances(world, ft)
    _save()
    _log("%s: grass removed" % name)


def main(argv):
    if "--info" in argv:
        info()
        return
    pts = argv[argv.index("--points") + 1] if "--points" in argv else None
    names = [a for a in argv if not a.startswith("-") and a != pts]
    for name in names:
        if "--off" in argv:
            remove(name)
        else:
            plant(name, pts)


main(sys.argv[1:])

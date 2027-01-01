"""Fit DeskPet's 23-bone dog skeleton to any standing dog mesh and bake a walk loop.

  python fit_dog_rig.py dog.glb dog.joints.json dog-rigged.glb [--blend x.blend] [--preview x.png]

Runs with `pip install bpy`, or inside Blender: blender --background --python fit_dog_rig.py -- <args>.
The joints file comes from pick_joints.html. Output may be .glb or .usdz. A report with
warnings and the walking speed is written next to the output as <name>.report.json.

The mesh is turned to face -Y with +Z up, put on the floor and scaled to Delta's body
length. Its left side is then +X. Any skeleton already in the file is discarded.
"""
import argparse, json, math, sys
from pathlib import Path
import bpy
import bmesh      # only importable after bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

BODY_LENGTH = 1.16      # Delta, neck base to tail base
VOXEL = .018
LEGS = {'fl': ('upperarm', 'forearm', 'paw', 'chest'), 'fr': ('upperarm', 'forearm', 'paw', 'chest'),
        'hl': ('thigh', 'shin', 'foot', 'hips'), 'hr': ('thigh', 'shin', 'foot', 'hips')}
PARTS = ('top', 'mid', 'ankle')     # shoulder/hip, elbow/knee, wrist/hock
REQUIRED = ['nose', 'poll', 'neck_base', 'hips', 'tail_base'] + [f'{t}_{p}' for t in LEGS for p in PARTS]
OPTIONAL = ['tail_mid', 'tail_tip']
FACE = ('jaw', 'lid_r', 'lid_l')    # kept so the skeleton matches Delta's; no weights yet
X, UP, FORWARD = Vector((1, 0, 0)), Vector((0, 0, 1)), Vector((0, -1, 0))
FRAMES, FPS, STANCE = 16, 16, .62
CROUCH = .17      # how far the body may sink while walking, in leg lengths
PHASE = {'hl': 0, 'fl': .25, 'hr': .5, 'fr': .75}


class RigError(Exception):
    """The mesh or the joints cannot be rigged; the message says what to fix."""


# ---- input -------------------------------------------------------------------
def load_joints(path):
    """Return {name: (point, ray or None)} in Blender's Z-up axes."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    axis = data.get('up_axis', 'Y')
    if axis not in ('Y', 'Z'): raise RigError(f'up_axis must be Y or Z, not {axis!r}')
    turn = (lambda v: Vector((v[0], -v[2], v[1]))) if axis == 'Y' else Vector
    out = {}
    for name, value in data.get('joints', {}).items():
        if name not in REQUIRED + OPTIONAL: raise RigError(f'unknown joint: {name}')
        point, ray = (value['point'], value.get('ray')) if isinstance(value, dict) else (value, None)
        for v in (point, ray):
            if v is not None and (len(v) != 3 or not all(math.isfinite(c) for c in v)): raise RigError(f'bad coordinates for {name}')
        out[name] = (turn(point), turn(ray).normalized() if ray else None)
    missing = [n for n in REQUIRED if n not in out]
    if missing: raise RigError('missing joints: ' + ', '.join(missing))
    return out


def load_mesh(path):
    path = Path(path)
    if not path.is_file(): raise RigError(f'file does not exist: {path}')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    kind = path.suffix.lower()
    if kind in ('.glb', '.gltf'): bpy.ops.import_scene.gltf(filepath=str(path.resolve()))
    elif kind in ('.usdz', '.usd', '.usdc'): bpy.ops.wm.usd_import(filepath=str(path.resolve()))
    else: raise RigError(f'unsupported mesh type: {kind}')
    # The glTF importer adds a bone-display shape in a hidden collection.
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH' and len(o.data.polygons)
              and not any(c.name.startswith('glTF_not_exported') for c in o.users_collection)]
    if not meshes: raise RigError('the file has no mesh')
    for o in meshes:
        world = o.matrix_world.copy()
        o.modifiers.clear(); o.vertex_groups.clear(); o.animation_data_clear()
        if o.data.shape_keys: o.shape_key_clear()
        o.data = o.data.copy(); o.parent = None; o.matrix_world = Matrix(); o.data.transform(world)
    for o in list(bpy.data.objects):
        if o not in meshes: bpy.data.objects.remove(o)
    for a in list(bpy.data.actions): bpy.data.actions.remove(a)
    select(meshes, meshes[0])
    if len(meshes) > 1: bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active; mesh.name = 'model'
    return mesh


def select(objects, active):
    bpy.ops.object.select_all(action='DESELECT')
    for o in objects: o.select_set(True)
    bpy.context.view_layer.objects.active = active


def normalise(mesh, joints):
    """Turn, scale and ground the mesh; return the joints moved with it."""
    body = joints['neck_base'][0] - joints['tail_base'][0]; flat = Vector((body.x, body.y, 0))
    if flat.length < 1e-6 or flat.length < .5 * body.length: raise RigError('the body is not level: is the dog standing, and is the up axis right?')
    turn = Matrix.Rotation(math.atan2(FORWARD.y, FORWARD.x) - math.atan2(flat.y, flat.x), 4, 'Z')
    M = Matrix.Scale(BODY_LENGTH / body.length, 4) @ turn
    mesh.data.transform(M)
    zs = sorted(v.co.z for v in mesh.data.vertices)
    floor = zs[len(zs) // 2000]     # ignore a few stray vertices below the paws
    mid = M @ ((joints['neck_base'][0] + joints['tail_base'][0]) / 2)
    shift = Matrix.Translation((-mid.x, -mid.y, -floor))
    mesh.data.transform(shift); mesh.data.update()
    R = turn.to_3x3()
    return {n: (shift @ M @ p, (R @ r).normalized() if r else None) for n, (p, r) in joints.items()}


# ---- joints ------------------------------------------------------------------
def make_proxy(mesh, voxel=VOXEL):
    """A closed voxel copy: fur made of loose shards cannot be weighted or probed directly."""
    p = mesh.copy(); p.data = mesh.data.copy(); p.name = 'proxy'; bpy.context.scene.collection.objects.link(p)
    p.data.materials.clear()
    r = p.modifiers.new('r', 'REMESH'); r.mode = 'VOXEL'; r.voxel_size = voxel
    select([p], p); bpy.ops.object.modifier_apply(modifier='r')
    if not p.data.polygons: raise RigError('the mesh is empty after remeshing')
    drop_specks(p.data)
    return p


def drop_specks(data):
    """Remove loose bits under 1% of the vertices: bubbles inside generated meshes make the weight solver fail."""
    b = bmesh.new(); b.from_mesh(data); seen = set(); specks = []
    for start in b.verts:
        if start in seen: continue
        seen.add(start); part = [start]
        for v in part:      # grows while it is read
            for e in v.link_edges:
                w = e.other_vert(v)
                if w not in seen: seen.add(w); part.append(w)
        if len(part) < .01 * len(b.verts): specks += part
    if specks: bmesh.ops.delete(b, geom=specks, context='VERTS'); b.to_mesh(data)
    b.free()


def probe(mesh, keep=True):
    p = make_proxy(mesh); tree = BVHTree.FromPolygons([v.co for v in p.data.vertices], [f.vertices for f in p.data.polygons])
    if not keep: bpy.data.objects.remove(p)
    return p if keep else None, tree


def centre_joints(joints, tree):
    """Clicks lie on the skin. Push each along its view ray to the middle of the limb."""
    out = {}; tops = {}; half = {}
    for name, (point, ray) in joints.items():
        if ray is None: out[name] = point.copy(); continue
        start, _, _, _ = tree.ray_cast(point - ray * .06, ray, .15)
        start = start or point
        end, _, _, _ = tree.ray_cast(start + ray * VOXEL * .6, ray)
        out[name] = (start + end) / 2 if end else start; half[name] = (out[name] - start).length
        if name.endswith('_top'): tops[name] = (start, ray)
    # Where chest fur hides the elbow the ray crosses the chest too, so take its side position from the ankle.
    for t in LEGS:
        mid, ankle = f'{t}_mid', f'{t}_ankle'
        if mid in half and ankle in half and half[mid] > 1.8 * half[ankle]: out[mid].x = out[ankle].x
    # A ray through the shoulder or hip crosses the whole body, so take its depth from the joint below.
    for name, (start, ray) in tops.items():
        below = out[name.replace('_top', '_mid')]
        if abs(ray.x) > .3: out[name] = start + ray * max(0, (below.x - start.x) / ray.x)
        else: out[name].x = below.x
    return out


def check_joints(j):
    for a, b, what in (('fl', 'fr', 'front'), ('hl', 'hr', 'hind')):
        if sum(j[f'{a}_{p}'].x - j[f'{b}_{p}'].x for p in PARTS) <= 0:
            raise RigError(f"left and right {what} legs are swapped (use the dog's own left)")
    for t in LEGS:
        top, mid, ankle = (j[f'{t}_{p}'] for p in PARTS)
        if not top.z > mid.z > ankle.z > 0: raise RigError(f'joints of leg {t} are not in order from top to bottom')
    if sum(j[f'{t}_ankle'].y for t in ('fl', 'fr')) >= sum(j[f'{t}_ankle'].y for t in ('hl', 'hr')):
        raise RigError('front and hind legs are swapped')


def inside(tree, p):
    near, normal, _, _ = tree.find_nearest(p)
    return near is not None and (p - near).dot(normal) < 0


def bone_table(j):
    """{name: (head, tail, parent)} with Delta's names and order."""
    hips, neck, base = j['hips'], j['neck_base'], j['tail_base']
    at = lambda f: hips.lerp(neck, f)
    B = {'hips': (hips, at(.25), None), 'spine': (at(.25), at(.60), 'hips'), 'chest': (at(.60), neck, 'spine'),
         'neck': (neck, j['poll'], 'chest'), 'head': (j['poll'], j['nose'], 'neck')}
    tip = j.get('tail_tip'); mid = j.get('tail_mid')
    if tip is None: tip = mid if mid is not None else base + Vector((0, .10, -.04)); mid = None
    if mid is None: mid = base.lerp(tip, .5)
    first, second = (mid - base).length, (tip - mid).length
    def along(f):
        d = f * (first + second)
        return base.lerp(mid, d / first) if d <= first else mid.lerp(tip, (d - first) / second)
    for i in range(3): B[f'tail{i+1}'] = (along(i / 3), along((i + 1) / 3), 'hips' if i == 0 else f'tail{i}')
    for t, (u, l, f, parent) in LEGS.items():
        top, mid_, ankle = (j[f'{t}_{p}'] for p in PARTS)
        toe = Vector((ankle.x, ankle.y - .75 * ankle.z - .02, min(.04, ankle.z * .3)))
        B[f'{u}_{t}'] = (top, mid_, parent); B[f'{l}_{t}'] = (mid_, ankle, f'{u}_{t}'); B[f'{f}_{t}'] = (ankle, toe, f'{l}_{t}')
    poll, nose = j['poll'], j['nose']; d = nose - poll; side = UP.cross(d).normalized()
    B['jaw'] = (poll + d * .4 - UP * .03, poll + d * .9 - UP * .06, 'head')
    for n, s in (('lid_r', -1), ('lid_l', 1)):
        c = poll + d * .5 + side * s * .08 + UP * .05; B[n] = (c, c + d.normalized() * .03, 'head')
    for n, (h, t, _) in B.items():
        if (t - h).length < 1e-3: raise RigError(f'bone {n} has no length: two joints are in the same place')
    return B


def make_armature(table):
    A = bpy.data.objects.new('DogRig', bpy.data.armatures.new('DogRig')); bpy.context.scene.collection.objects.link(A)
    select([A], A); bpy.ops.object.mode_set(mode='EDIT')
    for n, (h, t, parent) in table.items():
        e = A.data.edit_bones.new(n); e.head = h; e.tail = t
        if parent: e.parent = A.data.edit_bones[parent]
    bpy.ops.object.mode_set(mode='OBJECT')
    for n in FACE: A.data.bones[n].use_deform = False
    return A


# ---- weights -----------------------------------------------------------------
def bind(mesh, A):
    for size in (1, 1.25, 1.5, 2):      # the solver sometimes fails at one size and works at the next
        proxy = make_proxy(mesh, VOXEL * size); select([proxy, A], A); bpy.ops.object.parent_set(type='ARMATURE_AUTO')
        bare = sum(1 for v in proxy.data.vertices if not any(g.weight > 1e-4 for g in v.groups))
        if bare <= .02 * len(proxy.data.vertices): break
        if size < 2: bpy.data.objects.remove(proxy)
    if bare > .02 * len(proxy.data.vertices): raise RigError(f'{bare}/{len(proxy.data.vertices)} proxy vertices got no weight: are the joints inside the body?')
    if bare: fill_bare(proxy)
    for g in proxy.vertex_groups: mesh.vertex_groups.new(name=g.name)
    t = mesh.modifiers.new('t', 'DATA_TRANSFER'); t.object = proxy; t.use_vert_data = True
    t.data_types_verts = {'VGROUP_WEIGHTS'}; t.vert_mapping = 'POLYINTERP_NEAREST'
    t.layers_vgroup_select_src = 'ALL'; t.layers_vgroup_select_dst = 'NAME'
    select([mesh], mesh); bpy.ops.object.modifier_apply(modifier='t')
    bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL', limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode='ALL', lock_active=False)
    bare = sum(1 for v in mesh.data.vertices if not any(g.weight > 1e-4 for g in v.groups))
    if bare: raise RigError(f'{bare} model vertices have no weight after transfer')
    bpy.data.objects.remove(proxy); mesh.parent = A; mesh.modifiers.new('a', 'ARMATURE').object = A


def fill_bare(proxy):
    """Give loose specks the weights of the nearest weighted vertex."""
    from mathutils.kdtree import KDTree
    good = [v for v in proxy.data.vertices if any(g.weight > 1e-4 for g in v.groups)]
    tree = KDTree(len(good))
    for v in good: tree.insert(v.co, v.index)
    tree.balance()
    done = {v.index for v in good}
    for v in proxy.data.vertices:
        if v.index in done: continue
        for g in proxy.data.vertices[tree.find(v.co)[1]].groups: proxy.vertex_groups[g.group].add([v.index], g.weight, 'REPLACE')


def fused_legs(proxy, j):
    """Pairs of legs that are one piece well below the elbows and knees; long chest fur may close the gap higher up."""
    level = min(.6 * min(j[f'{t}_mid'].z for t in LEGS), 1.25 * min(j[f'{t}_ankle'].z for t in LEGS))     # the chest of a short-legged dog hangs below the elbows
    vs = proxy.data.vertices
    parent = {v.index: v.index for v in vs if v.co.z < level}
    def root(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for e in proxy.data.edges:
        a, b = e.vertices
        if a in parent and b in parent: parent[root(a)] = root(b)
    if not parent: return []
    part = {}
    for t in LEGS:
        a = j[f'{t}_ankle']; part[t] = root(min(parent, key=lambda i: (vs[i].co - a).length_squared))
    names = list(LEGS)
    return [(a, b) for i, a in enumerate(names) for b in names[i + 1:] if part[a] == part[b]]


# ---- walk --------------------------------------------------------------------
def basis(d, n):
    d = d.normalized(); n = (n - d * n.dot(d)).normalized(); return Matrix((d, n, d.cross(n))).transposed()


class Leg:
    """Two-bone IK that reproduces the bind pose exactly when the ankle is not moved."""
    def __init__(self, bones, tag):
        u, l, f, _ = LEGS[tag]; self.names = [f'{n}_{tag}' for n in (u, l, f)]
        self.top, self.knee, self.ankle = (bones[n].head_local.copy() for n in self.names)
        self.a, self.b = self.knee - self.top, self.ankle - self.knee; self.la, self.lb = self.a.length, self.b.length
        v = self.ankle - self.top; self.v0 = v.normalized(); bend = self.a - self.v0 * self.a.dot(self.v0)
        wanted = FORWARD if tag[0] == 'h' else -FORWARD
        self.backwards = bend.length > .03 * v.length and bend.dot(wanted) < 0
        if bend.length < .01 * v.length: bend = wanted - self.v0 * wanted.dot(self.v0)     # a straight leg
        self.n0 = bend.normalized().cross(self.v0); self.reach = self.la + self.lb

    def solve(self, drop, offset):
        """drop: how the shoulder or hip moved. Returns model-space rotations of both bones."""
        s = self.top + drop; v = self.ankle + offset - s; d = v.length; self.stretch = d / self.reach
        d = min(max(d, abs(self.la - self.lb) * 1.02), self.reach * .9995); dirn = v.normalized()
        n = self.v0.rotation_difference(dirn) @ self.n0
        x = (self.la ** 2 - self.lb ** 2 + d * d) / (2 * d); h = math.sqrt(max(0, self.la ** 2 - x * x))
        k = s + dirn * x + dirn.cross(n) * h; end = s + dirn * d
        turn = lambda new, old: (basis(new, n) @ basis(old, self.n0).transposed()).to_quaternion()
        return turn(k - s, self.a), turn(end - k, self.b)


def foot_path(u, stride, lift):
    """Ankle offset and paw pitch (degrees) at phase u. On the floor it moves back at constant speed."""
    u %= 1
    if u < STANCE: return Vector((0, stride * (u / STANCE - .5), 0)), 0
    s = (u - STANCE) / (1 - STANCE); e = s * s * (3 - 2 * s)
    return Vector((0, stride * (.5 - e), lift * math.sin(math.pi * s) ** 2)), 40 * math.sin(math.pi * s) * (1 - s)


def neutral_feet(legs, mesh):
    """Where each ankle belongs while walking, as an offset from the photo's pose: a pair of legs level with each
    other and not far behind or ahead of the hip, with the sole on the floor. Show dogs stand stretched and uneven."""
    out = {}; vs = [v.co for v in mesh.data.vertices]
    for pair in (('fl', 'fr'), ('hl', 'hr')):
        top = sum(legs[t].top.y for t in pair) / 2; ankle = sum(legs[t].ankle.y for t in pair) / 2; size = sum((legs[t].ankle - legs[t].top).length for t in pair) / 2
        y = top + min(max(ankle - top, -.2 * size), .2 * size)
        for t in pair:
            a = legs[t].ankle; sole = sorted(v.z for v in vs if v.z < a.z and abs(v.x - a.x) < .25 * a.z + .04 and -a.z - .04 < v.y - a.y < .5 * a.z + .02)
            low = sole[len(sole) // 50] if sole else 0; out[t] = Vector((0, y - a.y, -min(max(low, -.25 * a.z), .25 * a.z)))
    return out


def bake_walk(A, mesh):
    bones = A.data.bones; legs = {t: Leg(bones, t) for t in LEGS}; home = neutral_feet(legs, mesh)
    size = min((l.ankle - l.top).length for l in legs.values()); lift, bob = .16 * size, .012 * size
    for share in (.55, .47, .40, .33, .26):     # shorter steps rather than a dog that crouches
        stride = share * size; drop = 0
        for _ in range(60):     # lower the body until no leg is over-stretched
            worst = 0
            for t, l in legs.items():
                for i in range(FRAMES):
                    off, _p = foot_path(i / FRAMES + PHASE[t], stride, lift); l.solve(Vector((0, 0, bob - drop)), home[t] + off); worst = max(worst, l.stretch)
            if worst <= .99: break
            drop += .005 * size
        if worst <= .99 and drop <= CROUCH * size: break
    last = {}
    def put(name, q):
        b = A.pose.bones[name]; b.rotation_mode = 'QUATERNION'; R = b.bone.matrix_local.to_quaternion(); q = R.inverted() @ q @ R
        if name in last and q.dot(last[name]) < 0: q.negate()
        b.rotation_quaternion = last[name] = q; return b
    S = bpy.context.scene; S.render.fps = FPS; S.frame_start = 1; S.frame_end = FRAMES + 1
    for i in range(FRAMES + 1):     # the last frame repeats the first
        u = i / FRAMES; w = 2 * math.pi * u
        for b in A.pose.bones: b.rotation_mode = 'QUATERNION'; b.rotation_quaternion = (1, 0, 0, 0); b.location = (0, 0, 0)
        move = Vector((0, 0, bob * math.sin(2 * w) - drop)); hips = A.pose.bones['hips']
        hips.location = hips.bone.matrix_local.to_3x3().inverted() @ move
        for t, l in legs.items():
            off, pitch = foot_path(u + PHASE[t], stride, lift); U, L = l.solve(move, home[t] + off); un, ln, fn = l.names
            put(un, U); put(ln, U.inverted() @ L); put(fn, L.inverted() @ Quaternion(X, math.radians(pitch)))
        put('neck', Quaternion(X, math.radians(2 * math.sin(2 * w))))
        for k in (1, 2, 3): put(f'tail{k}', Quaternion(UP, math.radians(7 * math.sin(w - k * .5))))
        for b in A.pose.bones: b.keyframe_insert('rotation_quaternion', frame=i + 1); b.keyframe_insert('location', frame=i + 1)
    S.frame_set(1)
    return legs, {'stride': stride, 'speed_per_second': stride / STANCE * FPS / FRAMES, 'body_drop': drop, 'max_stretch': worst}


# ---- output ------------------------------------------------------------------
def export(path):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == '.glb':
        bpy.ops.export_scene.gltf(filepath=str(path.resolve()), export_format='GLB', export_animations=True, export_force_sampling=True)
    else:
        try:
            bpy.ops.wm.usd_export(filepath=str(path.resolve()), export_animation=True, export_armatures=True, only_deform_bones=False,
                                  export_lights=False, export_cameras=False, export_materials=True, generate_preview_surface=True)
        except RuntimeError as e:
            raise RigError(f'could not write USDZ ({str(e).strip()}). Write .glb here, or run in the Blender app.') from e


def preview(path, mesh, frames=(1, 5, 9, 13)):
    """Side views of the walk, then one from the front, in a single row."""
    import numpy as np
    S = bpy.context.scene; S.render.engine = 'CYCLES'; S.cycles.device = 'CPU'; S.cycles.samples = 12; S.cycles.use_denoising = False
    S.render.resolution_x = S.render.resolution_y = 420; S.render.image_settings.file_format = 'PNG'
    S.world = bpy.data.worlds.new('w'); S.world.use_nodes = True; S.world.node_tree.nodes['Background'].inputs[0].default_value = (.8, .82, .85, 1)
    bpy.ops.mesh.primitive_plane_add(size=20); floor = bpy.context.object
    sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sun.data.energy = 2.5; sun.rotation_euler = (.6, .5, 0); S.collection.objects.link(sun)
    cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); S.collection.objects.link(cam); S.camera = cam
    box = [Vector(c) for c in mesh.bound_box]; lo = Vector(map(min, zip(*box))); hi = Vector(map(max, zip(*box))); c = (lo + hi) / 2
    cam.data.type = 'ORTHO'; cam.data.ortho_scale = max(hi - lo) * 1.25; tiles = []
    for frame, view in [(f, Vector((1, -.15, .12))) for f in frames] + [(frames[1], Vector((.25, -1, .15)))]:
        S.frame_set(frame); cam.location = c + view.normalized() * 8; cam.rotation_euler = (-view).to_track_quat('-Z', 'Y').to_euler()
        tile = Path(path).with_suffix(f'.{len(tiles)}.png'); S.render.filepath = str(tile.resolve()); bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(str(tile.resolve())); px = np.empty(420 * 420 * 4, 'f'); img.pixels.foreach_get(px); tiles.append(px.reshape(420, 420, 4)); tile.unlink()
    sheet = np.concatenate(tiles, 1); out = bpy.data.images.new('sheet', sheet.shape[1], 420); out.pixels.foreach_set(sheet.ravel())
    out.filepath_raw = str(Path(path).resolve()); out.file_format = 'PNG'; out.save()
    for o in (floor, sun, cam): bpy.data.objects.remove(o)
    S.frame_set(1)


def rig(mesh_path, joints_path, output, blend=None, preview_path=None):
    output = Path(output)
    if output.suffix.lower() not in ('.glb', '.usdz'): raise RigError('the output must be .glb or .usdz')
    clicks = load_joints(joints_path); mesh = load_mesh(mesh_path); clicks = normalise(mesh, clicks)
    # Clicks on the skin put the body axis slightly off, so measure it again from the centred joints.
    _, tree = probe(mesh, keep=False)
    j = normalise(mesh, {n: (p, None) for n, p in centre_joints(clicks, tree).items()}); j = {n: p for n, (p, _) in j.items()}
    proxy, tree = probe(mesh); check_joints(j); warnings = []
    outside = [n for n, p in j.items() if n not in ('nose', 'tail_tip') and not inside(tree, p)]
    if outside: warnings.append('joints outside the body: ' + ', '.join(outside))
    for a, b in fused_legs(proxy, j): warnings.append(f'legs {a} and {b} are joined below the knee')
    bpy.data.objects.remove(proxy); A = make_armature(bone_table(j)); bind(mesh, A)
    legs, walk = bake_walk(A, mesh)
    for t, l in legs.items():
        if l.backwards: warnings.append(f'leg {t} bends the wrong way: check its middle joint')
    if walk['max_stretch'] > .99: warnings.append('a leg is over-stretched in the walk')
    if blend: bpy.ops.wm.save_as_mainfile(filepath=str(Path(blend).resolve()))
    select([mesh, A], A); export(output)
    if preview_path: preview(preview_path, mesh)
    report = {'bones': len(A.data.bones), 'vertices': len(mesh.data.vertices), 'warnings': warnings,
              'walk': {k: round(v, 4) for k, v in walk.items()}, 'joints': {n: [round(c, 4) for c in p] for n, p in j.items()}}
    output.with_suffix('.report.json').write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    return report, mesh, A


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser(description='Fit the 23-bone dog skeleton and bake a walk.')
    ap.add_argument('mesh'); ap.add_argument('joints'); ap.add_argument('output'); ap.add_argument('--blend'); ap.add_argument('--preview')
    o = ap.parse_args(args)
    try: report, _, _ = rig(o.mesh, o.joints, o.output, o.blend, o.preview)
    except RigError as e: sys.exit(f'[rig] error: {e}')
    for w in report['warnings']: print(f'[rig] warning: {w}')
    print(f"[rig] {report['bones']} bones, {report['vertices']} vertices, wrote {o.output}")


if __name__ == '__main__': main()

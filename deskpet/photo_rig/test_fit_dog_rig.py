"""Checks for fit_dog_rig.py on made-up dogs of different builds. Needs `pip install bpy`.

  python test_fit_dog_rig.py

The dogs are capsules, so this tests the code, not how well real generated meshes rig.
"""
import json, math, tempfile, unittest
from pathlib import Path
from unittest import mock
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import fit_dog_rig as F

BUILDS = {  # body length, leg length, body radius, leg radius, tail?
    'corgi': (1.0, .32, .20, .060, False), 'dane': (1.0, .95, .19, .055, True), 'chihuahua': (.9, .55, .17, .040, True)}


def joints_for(length, leg, radius, legr, tail):
    """Z-up, facing -Y, left is +X."""
    z = leg + radius * .6; f, b = -length / 2, length / 2; j = {
        'neck_base': (0, f, z + .05), 'hips': (0, b - .12, z), 'tail_base': (0, b, z + .05), 'poll': (0, f - .15, z + .38), 'nose': (0, f - .42, z + .33)}
    if tail: j.update(tail_mid=(0, b + .2, z - .05), tail_tip=(0, b + .32, z - .2))
    for t in F.LEGS:
        x = radius * .62 * (1 if t[1] == 'l' else -1); y = f + .06 if t[0] == 'f' else b - .12; s = 1 if t[0] == 'f' else -1
        j[f'{t}_top'] = (x, y, z - .02); j[f'{t}_mid'] = (x, y + s * .05 * leg, leg * .55); j[f'{t}_ankle'] = (x, y, leg * .2)
    return {n: Vector(p) for n, p in j.items()}


def capsule(verts, faces, a, b, r, seg=14, rings=6):
    d = (b - a).normalized(); q = Vector((0, 0, 1)).rotation_difference(d); base = len(verts); rows = []
    for end, c in ((-1, a), (1, b)):
        for i in range(rings):
            th = (-math.pi / 2 + .05 + (math.pi / 2 - .05) * i / (rings - 1)) if end < 0 else (math.pi / 2 - .05) * i / (rings - 1)
            rows.append((c, r * math.cos(th), r * math.sin(th)))
    for c, rad, h in rows:
        for k in range(seg): verts.append(c + q @ Vector((rad * math.cos(2 * math.pi * k / seg), rad * math.sin(2 * math.pi * k / seg), h)))
    for i in range(len(rows) - 1):
        for k in range(seg): k2 = (k + 1) % seg; faces.append((base + i * seg + k, base + i * seg + k2, base + (i + 1) * seg + k2, base + (i + 1) * seg + k))
    faces.append(tuple(base + k for k in reversed(range(seg)))); faces.append(tuple(base + (len(rows) - 1) * seg + k for k in range(seg)))


def write_dog(folder, build, place=Matrix(), clicked=False, web=False, change=None):
    """Save a dog as GLB plus its joints, as the picker would."""
    length, leg, radius, legr, tail = build; j = joints_for(*build); v, f = [], []
    capsule(v, f, j['neck_base'] - Vector((0, 0, .05)), j['hips'], radius); capsule(v, f, j['neck_base'], j['poll'], .1); capsule(v, f, j['poll'], j['nose'], .09)
    capsule(v, f, j['tail_base'], j.get('tail_mid', j['tail_base'] + Vector((0, .05, 0))), .04)
    if tail: capsule(v, f, j['tail_mid'], j['tail_tip'], .035)
    for t in F.LEGS:
        top, mid, ankle = (j[f'{t}_{p}'] for p in F.PARTS); paw = Vector((ankle.x, ankle.y - .05, legr))
        for a, b in ((top, mid), (mid, ankle), (ankle, paw)): capsule(v, f, a, b, legr)
    bpy.ops.wm.read_factory_settings(use_empty=True); me = bpy.data.meshes.new('dog'); me.from_pydata([place @ p for p in v], [], f)
    bpy.context.scene.collection.objects.link(bpy.data.objects.new('dog', me)); mesh = Path(folder) / 'dog.glb'
    bpy.ops.export_scene.gltf(filepath=str(mesh), export_format='GLB')
    out = {}; skin = BVHTree.FromPolygons(v, f)
    for n, p in j.items():
        ray = None
        if clicked:     # a click on the near skin, seen from the dog's left or right
            side = -1 if n[:3] in ('fr_', 'hr_') else 1; ray = Vector((-side, 0, 0)); p = skin.ray_cast(p - ray * 2, ray)[0]
        p = place @ p
        if ray: ray = place.to_3x3() @ ray
        axes = (lambda q: [q.x, q.z, -q.y]) if web else list
        out[n] = {'point': axes(p), 'ray': axes(ray)} if ray else axes(p)
    if change: change(out)
    path = Path(folder) / 'dog.joints.json'; path.write_text(json.dumps({'up_axis': 'Y' if web else 'Z', 'joints': out})); return mesh, path, j


class FitTest(unittest.TestCase):
    def setUp(self): self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def fit(self, *a, out='out.glb', **k): mesh, joints, j = write_dog(self.dir, *a, **k); return (*F.rig(mesh, joints, self.dir / out), j)

    def check_walk(self, report, A):
        """Paws on the floor move back at one speed and never slide or sink."""
        S = bpy.context.scene; step = report['walk']['speed_per_second'] / F.FPS
        for t in F.LEGS:
            bone = A.pose.bones[F.LEGS[t][2] + '_' + t]; rest = bone.bone.head_local.copy(); pos = []
            for i in range(F.FRAMES + 1): S.frame_set(i + 1); pos.append(bone.head.copy())
            self.assertLess((pos[0] - pos[-1]).length, 1e-4)
            floor = min(p.z for p in pos); self.assertAlmostEqual(floor, rest.z, delta=.03)     # soles are put on the floor
            for i in range(F.FRAMES):
                if (i / F.FRAMES + F.PHASE[t]) % 1 < F.STANCE - 1 / F.FRAMES:
                    self.assertAlmostEqual(pos[i].z, floor, delta=2e-3); self.assertAlmostEqual(pos[i + 1].y - pos[i].y, step, delta=2e-3)

    def test_builds(self):
        for name, build in BUILDS.items():
            with self.subTest(name):
                report, mesh, A, _ = self.fit(build)
                self.assertEqual((report['bones'], report['warnings']), (23, [])); self.check_walk(report, A)
                names = {g.index: g.name for g in mesh.vertex_groups}     # a paw follows its own leg only
                for t in F.LEGS:
                    a = Vector(report['joints'][f'{t}_ankle']); near = [v for v in mesh.data.vertices if (v.co - a).length < .08 * 1.16 and v.co.z < a.z]
                    self.assertTrue(near)
                    for v in near: self.assertGreater(sum(g.weight for g in v.groups if names[g.group].endswith('_' + t)), .95)

    def test_clicks_in_any_direction_and_size(self):
        """Clicks on the skin of a turned, moved, 40x larger dog give the same joints as the true ones."""
        place = Matrix.Translation((30, -12, 7)) @ Matrix.Rotation(2.1, 4, 'Z') @ Matrix.Scale(40, 4)
        for name, build in BUILDS.items():
            with self.subTest(name):
                want, _, _, _ = self.fit(build); got, _, A, _ = self.fit(build, place=place, clicked=True, web=True)
                for n, p in want['joints'].items(): self.assertLess((Vector(p) - Vector(got['joints'][n])).length, .06, n)
                self.check_walk(got, A)

    def test_uneven_stance_is_evened_out(self):
        """A show dog stands with one hind leg far back and higher; walking, both take the same steps on the floor."""
        plain = joints_for
        def stacked(*b):
            j = plain(*b); j['hr_mid'] += Vector((0, .12, .02)); j['hr_ankle'] += Vector((0, .30, .03)); return j
        with mock.patch(f'{__name__}.joints_for', stacked): report, mesh, A, j = self.fit(BUILDS['dane'])
        self.check_walk(report, A); S = bpy.context.scene; reach = {}; graph = bpy.context.evaluated_depsgraph_get()
        for t in ('hl', 'hr'):
            ys = []; lows = []; side = 1 if t == 'hl' else -1
            for i in range(F.FRAMES):
                S.frame_set(i + 1); y = A.pose.bones['foot_' + t].head.y; ys.append(y)
                if (i / F.FRAMES + F.PHASE[t]) % 1 < F.STANCE - 1 / F.FRAMES:
                    e = mesh.evaluated_get(graph); lows.append(min(v.co.z for v in e.data.vertices if v.co.x * side > 0 and abs(v.co.y - y) < .15))
            reach[t] = (min(ys), max(ys)); self.assertLess(max(map(abs, lows)), .015)
        for a, b in zip(reach['hl'], reach['hr']): self.assertAlmostEqual(a, b, delta=.01)

    def test_elbow_hidden_by_the_chest(self):
        report, _, _, j = self.fit((1.0, .35, .45, .05, False), clicked=True); scale = F.BODY_LENGTH / 1.0
        for t in F.LEGS: self.assertAlmostEqual(report['joints'][f'{t}_mid'][0], j[f'{t}_mid'].x * scale, delta=.06)

    def test_specks_are_left_out_of_the_proxy(self):
        write_dog(self.dir, BUILDS['dane']); bpy.ops.mesh.primitive_cube_add(size=.06, location=(0, 0, 3)); speck = bpy.context.object
        dog = bpy.data.objects['dog']; F.select([dog, speck], dog); bpy.ops.object.join(); proxy = F.make_proxy(dog)
        self.assertGreater(max(v.co.z for v in dog.data.vertices), 2.9); self.assertLess(max(v.co.z for v in proxy.data.vertices), 2)

    def test_output_opens_again(self):
        for out in ('o.glb', 'o.usdz'):
            with self.subTest(out):
                try: self.fit(BUILDS['dane'], out=out)
                except F.RigError as e:
                    if 'cannot write bone animation' in str(e): self.skipTest('this Blender build cannot write rigged USDZ')
                    raise
                bpy.ops.wm.read_factory_settings(use_empty=True)
                (bpy.ops.import_scene.gltf if out.endswith('glb') else bpy.ops.wm.usd_import)(filepath=str(self.dir / out))
                arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE'); self.assertEqual(len(arm.data.bones), 23); self.assertTrue(bpy.data.actions)

    def test_old_skeleton_is_replaced(self):
        mesh, joints, _ = write_dog(self.dir, BUILDS['dane']); F.rig(mesh, joints, self.dir / 'first.glb')
        back = json.loads((self.dir / 'first.report.json').read_text())['joints']; joints.write_text(json.dumps({'up_axis': 'Z', 'joints': back}))
        report, _, A = F.rig(self.dir / 'first.glb', joints, self.dir / 'second.glb'); self.assertEqual(report['bones'], 23); self.assertEqual(sum(o.type == 'ARMATURE' for o in bpy.data.objects), 1)

    def test_bad_joints_are_refused(self):
        def swap(a, b): return lambda j: [j.update({f'{x}_{p}': j[f'{y}_{p}'] for x, y in ((a, b), (b, a)) for p in F.PARTS})]
        cases = {'swapped': swap('fl', 'fr'), 'missing joints: nose': lambda j: j.pop('nose'), 'not in order': lambda j: j.update(fl_mid=j['fl_ankle'], fl_ankle=j['fl_mid']),
                 'unknown joint': lambda j: j.update(wing=[0, 0, 0]), 'bad coordinates': lambda j: j.update(nose=[0, float('nan'), 0]), 'not level': lambda j: j.update(neck_base=[0, j['tail_base'][1], 3])}
        for text, change in cases.items():
            with self.subTest(text), self.assertRaisesRegex(F.RigError, text): self.fit(BUILDS['dane'], change=change)

    def test_warnings(self):
        fused = (1.0, .32, .13, .085, False)     # legs thicker than the gap between them
        self.assertTrue(any('joined below the knee' in w for w in self.fit(fused)[0]['warnings']))
        def bend(j): j['hl_mid'][1] += .2
        self.assertTrue(any('hl bends the wrong way' in w for w in self.fit(BUILDS['dane'], change=bend)[0]['warnings']))


if __name__ == '__main__': unittest.main()

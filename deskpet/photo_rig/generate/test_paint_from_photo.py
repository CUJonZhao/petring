"""Checks for paint_from_photo.py on a made-up dog of boxes with known colours. No GPU needed.

  python test_paint_from_photo.py
"""
import io, json, struct, tempfile, unittest
from pathlib import Path
import numpy as np
from PIL import Image
import paint_from_photo as P

CAM = np.array([np.radians(215), np.radians(18), .01, np.log(2.6), .0, .01, -.01])
RED, BLUE, WHITE = (190, 40, 40), (40, 60, 190), (225, 215, 200)


def boxes(joined=False):
    """Y up, facing +Z. Each box: centre, size, colour."""
    legs = [((x, -.33, z), (.07, .34, .07), WHITE) for x in (-.1, .1) for z in (-.25, .22)]
    if joined: legs.append(((0, -.33, .22), (.2, .3, .05), WHITE))
    return [((0, -.05, 0), (.28, .26, .7), RED), ((0, .2, .33), (.2, .3, .2), BLUE), ((.0, .22, .47), (.1, .1, .14), WHITE), ((0, .05, -.4), (.05, .05, .15), BLUE), *legs]


def write_dog(path, tint=lambda c: c, joined=False, cut=14):
    """One 64-pixel tile per box face; `tint` changes the texture colours as the generator would."""
    V, N, U, F = [], [], [], []; parts = boxes(joined); tile = 32; side = 32 * 8; tex = np.zeros((side, side, 3), 'u1'); k = 0
    for c, s, colour in parts:
        for axis in range(3):
            for sign in (-1, 1):
                n = np.zeros(3); n[axis] = sign; a, b = np.roll(np.eye(3), 0, 0)[[(axis + 1) % 3, (axis + 2) % 3]]
                if sign < 0: a, b = b, a
                tx, ty = k % 8 * tile, k // 8 * tile; k += 1; tex[ty:ty + tile, tx:tx + tile] = tint(colour); base = len(V); g = np.linspace(0, 1, cut)
                for v in g:
                    for u in g: V.append(np.array(c) + np.array(s) / 2 * (n + a * (2 * u - 1) + b * (2 * v - 1))); N.append(n); U.append(((tx + 2 + u * (tile - 4)) / side, (ty + 2 + v * (tile - 4)) / side))
                for i in range(cut - 1):
                    for j in range(cut - 1): q = base + i * cut + j; F += [(q, q + 1, q + cut + 1), (q, q + cut + 1, q + cut)]
    png = io.BytesIO(); Image.fromarray(tex).save(png, 'PNG'); chunks = [np.array(V, '<f4').tobytes(), np.array(N, '<f4').tobytes(), np.array(U, '<f4').tobytes(), np.array(F, '<u4').tobytes(), png.getvalue()]
    body = b''; views = []
    for c in chunks: views.append({'buffer': 0, 'byteOffset': len(body), 'byteLength': len(c)}); body += c + bytes(-len(c) % 4)
    acc = [{'bufferView': i, 'componentType': t, 'count': n, 'type': w} for i, (t, n, w) in enumerate([(5126, len(V), 'VEC3'), (5126, len(V), 'VEC3'), (5126, len(V), 'VEC2'), (5125, 3 * len(F), 'SCALAR')])]
    doc = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(body)}], 'bufferViews': views, 'accessors': acc, 'images': [{'bufferView': 4, 'mimeType': 'image/png'}], 'textures': [{'source': 0}],
           'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}}], 'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'NORMAL': 1, 'TEXCOORD_0': 2}, 'indices': 3, 'material': 0}]}]}
    head = json.dumps(doc).encode(); head += b' ' * (-len(head) % 4)
    path.write_bytes(struct.pack('<4sII', b'glTF', 2, 28 + len(head) + len(body)) + struct.pack('<I4s', len(head), b'JSON') + head + struct.pack('<I4s', len(body), b'BIN\0') + body)


def view(g, cam, n=512):
    xy, z, _ = P.project(cam, g.verts); f, w, _ = P.raster(xy * n, g.faces, (n, n), z); uv = (g.uv[g.faces[f]] * w[..., None]).sum(2); H, W = g.texture.shape[:2]
    return np.where((f >= 0)[..., None], g.texture[np.clip((uv[..., 1] * H).astype(int), 0, H - 1), np.clip((uv[..., 0] * W).astype(int), 0, W - 1)], 0).astype('u1')


class PaintTest(unittest.TestCase):
    def setUp(self): self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def dog(self, name='d.glb', **k): write_dog(self.dir / name, **k); return P.Glb((self.dir / name).read_bytes())

    def test_colours_come_back_from_the_photo(self):
        true = self.dog('true.glb'); Image.fromarray(view(true, CAM)).save(self.dir / 'cut.png'); dull = lambda c: tuple(int(.5 * x + b) for x, b in zip(c, (40, 50, 90)))
        was = self.dog('dull.glb', tint=dull); r = P.paint(self.dir / 'cut.png', self.dir / 'dull.glb', self.dir / 'out.glb'); out = P.Glb((self.dir / 'out.glb').read_bytes()); self.assertGreater(r['match'], .93)
        np.testing.assert_array_equal(out.verts, was.verts); np.testing.assert_array_equal(out.faces, was.faces)
        for cam, limit in ((CAM, 12), (CAM + [np.pi, 0, 0, 0, 0, 0, 0], 40)):     # the photo's side, then the side it does not show
            want, got, before = (view(g, cam).astype(float) for g in (true, out, was)); on = want.any(2); error = lambda a: np.abs(a - want)[on].mean()
            self.assertLess(error(got), limit); self.assertLess(error(got), .6 * error(before))

    def test_faint_tints_are_not_blown_up(self):
        """Nearly white fur with a trace of green and pink, matched to a photo with much more contrast, stays nearly white."""
        rng = np.random.default_rng(0); old = np.clip(rng.normal(228, 3, (4000, 1)) + rng.normal(0, 1.5, (4000, 3)), 0, 255); old[:800] = 30 + rng.normal(0, 3, (800, 3))
        photo = np.clip(rng.normal(205, 30, (4000, 1)) + rng.normal((3, 0, -6), 2, (4000, 3)), 0, 255); photo[:800] = 25 + rng.normal(0, 3, (800, 3))
        new = P.tone_map(old, photo, np.ones(4000))(np.array([[228, 228, 228], [224, 232, 226], [234, 224, 228], [30, 30, 30]], float)); tint = new - new.mean(1, keepdims=True)
        self.assertLess(np.abs(tint[1:3] - tint[0]).max(), 9); self.assertLess(new[3].mean(), 45); self.assertGreater(new[0].mean(), 185); self.assertGreater(new[0, 0], new[0, 2])

    def test_wrong_photo_is_refused(self):
        self.dog(); im = np.zeros((256, 256, 3), 'u1'); im[20:236, 120:136] = im[120:136, 20:236] = 200; Image.fromarray(im).save(self.dir / 'cross.png')
        with self.assertRaisesRegex(P.PaintError, 'do not line up'): P.paint(self.dir / 'cross.png', self.dir / 'd.glb', self.dir / 'o.glb')
        self.assertFalse((self.dir / 'o.glb').exists())

    def test_dog_facing_another_way_is_turned(self):
        from test_fix_paws import dog
        import tempfile; from fix_paws import write_glb
        with tempfile.TemporaryDirectory() as t:
            a = Path(t) / 'a.glb'; dog(a); g = P.Glb(a.read_bytes()); self.assertEqual(P.straighten(a), 0); c, s = np.cos(np.radians(-90)), np.sin(np.radians(-90)); turn = lambda v: np.stack([c * v[:, 0] + s * v[:, 2], v[:, 1], c * v[:, 2] - s * v[:, 0]], 1)
            write_glb(a, turn(g.verts), turn(g.normals), g.uv, g.faces, g.texture); self.assertEqual(P.straighten(a), -90); h = P.Glb(a.read_bytes()); self.assertLess(np.abs(h.verts - g.verts).max(), .01); self.assertLess(np.abs(h.normals - g.normals).max(), .02)

    def test_joined_legs_are_found(self):
        self.assertGreaterEqual(P.legs_apart(self.dog()), P.LEGS_APART); self.assertLess(P.legs_apart(self.dog(joined=True)), P.LEGS_APART)

    def test_not_a_mesh(self):
        with self.assertRaises(P.PaintError): P.Glb(b'glTF')


if __name__ == '__main__': unittest.main()

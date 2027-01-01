"""Check of fix_paws.py on a dog made of simple shapes.  python test_fix_paws.py"""
import tempfile, unittest
from pathlib import Path
import numpy as np
import fix_paws as F
from guess_joints import Shape
from paint_from_photo import Glb, surface_points


def tube(a, b, r, n=24, rings=30):
    a, b = np.array(a, float), np.array(b, float); d = (b - a) / np.linalg.norm(b - a); u = np.cross(d, [1, 0, 0] if abs(d[0]) < .9 else [0, 1, 0]); u /= np.linalg.norm(u); w = np.cross(d, u); k = np.linspace(0, 2 * np.pi, n, endpoint=False); out = np.cos(k)[:, None] * u + np.sin(k)[:, None] * w
    v = np.concatenate([a + (b - a) * t + out * r for t in np.linspace(0, 1, rings)] + [[a], [b]]); i = np.arange(n * rings).reshape(rings, n); p, q, s, t = i[:-1], np.roll(i, -1, 1)[:-1], i[1:], np.roll(i, -1, 1)[1:]
    f = np.concatenate([np.stack([p, q, s], -1).reshape(-1, 3), np.stack([q, t, s], -1).reshape(-1, 3), np.stack([np.roll(i[0], -1), i[0], i[0] * 0 + n * rings], 1), np.stack([i[-1], np.roll(i[-1], -1), i[-1] * 0 + n * rings + 1], 1)]); m = np.concatenate([np.tile(out, (rings, 1)), [-d], [d]]); return v, m, f


def dog(path, gap=.10):
    """Body, neck, head, and four legs that end as plain stumps."""
    parts = [tube((0, .55, -.45), (0, .55, .35), .15), tube((0, .6, .3), (0, .85, .5), .08), tube((0, .85, .45), (0, .83, .72), .07)] + [tube((x, 0, z), (x, .5, z), .04) for x in (gap, -gap) for z in (.30, -.38)]; V, N, K, n = [], [], [], 0
    for v, m, f in parts: V.append(v); N.append(m); K.append(f + n); n += len(v)
    V, N, K = map(np.concatenate, (V, N, K)); F.write_glb(path, V, N, np.full((len(V), 2), .5), K, np.full((1024, 1280, 3), (150, 100, 60), 'u1'))


class PawTest(unittest.TestCase):
    def setUp(self): t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.a, self.b = Path(t.name) / 'a.glb', Path(t.name) / 'b.glb'
    def test_stumps_get_paws(self):
        dog(self.a); self.assertTrue(F.stumps(self.a)); self.assertEqual(F.fix(self.a, self.b), ['fl', 'fr', 'hl', 'hr']); self.assertFalse(F.stumps(self.b))
        old, new = (Glb(p.read_bytes()) for p in (self.a, self.b)); self.assertAlmostEqual(old.verts[:, 1].min(), new.verts[:, 1].min(), delta=.01); self.assertAlmostEqual(old.verts[:, 1].max(), new.verts[:, 1].max(), places=5)
        low = new.verts[new.verts[:, 1] < .05]; front = low[(low[:, 0] > 0) & (low[:, 2] > 0)]; self.assertGreater(front[:, 2].max() - .30, .30 - front[:, 2].min()); self.assertGreater(np.ptp(front[:, 2]), .11)      # toes point forward
        p, uv = surface_points(new, 100_000); H, W = new.texture.shape[:2]; at = (uv * (W, H)).astype(int); c = new.texture[at[:, 1], at[:, 0]][(p[:, 1] > .04) & (p[:, 1] < .12)]; self.assertLess(np.abs(np.median(c, 0) - (150, 100, 60)).max(), 20)      # the leg's colour
        self.assertTrue(Shape(p).sure)
    def test_joined_feet_are_left_alone(self): dog(self.a, gap=.03); self.assertEqual(F.fix(self.a, self.b), [])


if __name__ == '__main__': unittest.main()

"""Guess where a generated dog's joints are, so that a person only has to correct them.

Uses the outline from the side, the four paws and the middle of each leg. Numbers in PLACE are averages over
dogs whose joints were set by hand. The dog must face +Z with +Y up, as TRELLIS.2 makes it; `turned` swaps the ends.
"""
import numpy as np
from scipy import ndimage as nd
from paint_from_photo import surface_points

CELL = .005     # meshes are about 1 long


class Shape:
    """Heights and lengths of the dog that the joints are measured against."""
    def __init__(self, points):
        self.p = p = points; self.lo = p.min(0) - 3 * CELL; self.floor = np.quantile(p[:, 1], .0005); size = np.ceil((p.max(0) - self.lo) / CELL).astype(int) + 4; q = ((p - self.lo) / CELL).astype(int)
        side = np.zeros((size[2], size[1]), bool); side[q[:, 2], q[:, 1]] = True; self.side = side = nd.binary_fill_holes(nd.binary_closing(side, iterations=2))      # [z, y]
        self.vox = np.zeros(size, bool); self.vox[tuple(q.T)] = True; self.paws()
        z = lambda v: int((v - self.lo[2]) / CELL); y = lambda c: self.lo[1] + (c + .5) * CELL; f, h = self.front, self.hind; span = f - h
        columns = range(z(h + .35 * span), z(f - .05 * span)); top = [np.flatnonzero(side[c]).max() for c in columns if side[c].any()]; self.back = y(np.quantile(top, .1))
        middle = range(z(h + .25 * span), z(f - .15 * span)); self.belly = y(max(np.flatnonzero(side[c]).min() for c in middle if side[c].any())); self.trunk = self.back - self.belly
        def ends(share): r = np.flatnonzero(side[:, int((self.belly + share * self.trunk - self.lo[1]) / CELL)]); return self.lo[2] + r.min() * CELL, self.lo[2] + r.max() * CELL
        self.rump = np.median([ends(s)[0] for s in (.5, .6, .7)]); self.chest = np.median([ends(s)[1] for s in (.25, .35, .45)]); self.length = self.chest - self.rump

    def paws(self):
        """Centres of the four paws as {leg: (x, z)}; None for legs that cannot be told apart."""
        tall = np.ptp(self.p[:, 1]); best = None
        for share in (.05, .07, .09, .11, .13):
            part = self.vox[:, :int((self.floor + share * tall - self.lo[1]) / CELL) + 1]; lab, n = nd.label(part, np.ones((3, 3, 3))); size = np.bincount(lab.ravel(), minlength=n + 1); size[0] = 0; big = [i for i in np.argsort(-size)[:4] if size[i] > .04 * size.sum()]
            if len(big) == 4: best = [(nd.center_of_mass(lab == i)) for i in big]; break
        if best is None:     # by quarters of the floor print
            low = self.p[self.p[:, 1] < self.floor + .08 * tall]; mz, mx = (low[:, 2].min() + low[:, 2].max()) / 2, np.median(low[:, 0]); c = {}
            for t in ('fl', 'fr', 'hl', 'hr'):
                k = low[((low[:, 2] > mz) == (t[0] == 'f')) & ((low[:, 0] > mx) == (t[1] == 'l'))]; c[t] = (k[:, 0].mean(), k[:, 2].mean()) if len(k) else (mx, mz)
        else:
            c3 = sorted(((self.lo[0] + (a + .5) * CELL, self.lo[2] + (b + .5) * CELL) for a, _, b in best), key=lambda v: -v[1]); c = {}
            for pair, t in ((c3[:2], 'f'), (c3[2:], 'h')): right, left = sorted(pair); c[t + 'l'], c[t + 'r'] = left, right
        self.sure = best is not None; self.paw = c; self.front = (c['fl'][1] + c['fr'][1]) / 2; self.hind = (c['hl'][1] + c['hr'][1]) / 2

    def three_legs(self):
        """One hind foot far behind the other is a tail that reaches the ground, with a leg missing. In 20 good dogs the gap is at most .22."""
        return max(abs(self.paw[a][1] - self.paw[b][1]) for a, b in (('fl', 'fr'), ('hl', 'hr'))) > .30 * self.length

    def height(self, v):      # 0 floor, 1 belly, 2 back
        return self.floor + v * (self.belly - self.floor) if v <= 1 else self.belly + (v - 1) * self.trunk
    def level(self, y): return (y - self.floor) / (self.belly - self.floor) if y <= self.belly else 1 + (y - self.belly) / self.trunk


# Along the trunk from the rump (0) to the chest (1), and height: 0 floor, 1 belly, 2 back.
PLACE = {'neck_base': (.815, 1.72), 'hips': (.20, 1.66), 'tail_base': (.07, 1.73), 'f_top': (.84, 1.31), 'h_top': (.145, 1.52), 'h_mid': (.195, 1.02)}


def trace(shape, leg, to):
    """Middle of a leg from the paw up to the height `to`, as rows of x, y, z."""
    x, z = shape.paw[leg]; out = []; reach = .13 * shape.length; v = shape.vox
    for k in range(int((shape.floor + .012 - shape.lo[1]) / CELL), int((to - shape.lo[1]) / CELL) + 1):
        lab, n = nd.label(v[:, k - 1:k + 2].any(1), np.ones((3, 3))); i, j = np.nonzero(lab)
        if not len(i): continue
        px, pz = shape.lo[0] + (i + .5) * CELL, shape.lo[2] + (j + .5) * CELL; near = np.hypot(px - x, pz - z); part = lab[i, j] == lab[i, j][near.argmin()]; part &= near < reach
        if not part.any(): continue      # lost for a moment
        nx, nz = (px[part].min() + px[part].max()) / 2, (pz[part].min() + pz[part].max()) / 2; x += np.clip(nx - x, -.006, .006); z += np.clip(nz - z, -.012, .012); out.append((x, shape.lo[1] + (k + .5) * CELL, z))
    return np.array(out)


def guess(points, turned=False):
    """{joint: [x, y, z]} in the mesh's own coordinates, and False if the paws could not be told apart."""
    flip = np.array([-1, 1, -1]) if turned else np.ones(3); s = Shape(points * flip); L = s.length; z = lambda u: s.rump + u * L; j = {}
    tall = s.back - s.floor; legs = {}
    for t in ('fl', 'fr', 'hl', 'hr'):
        low = s.height(.31) if t[0] == 'f' else s.floor + (.5 * (s.belly - s.floor) + .27 * tall) / 2; legs[t] = row = trace(s, t, max(low, s.height(.75))); at = lambda y: row[np.abs(row[:, 1] - y).argmin()]
        ankle = at(low); ankle[1] = low; upper = at(s.height(.75)); j[f'{t}_ankle'] = ankle; x = (ankle[0] + upper[0]) / 2
        if t[0] == 'f': j[f'{t}_mid'] = np.array([x, s.height(.89), upper[2] - .025 * L]); j[f'{t}_top'] = np.array([x, s.height(PLACE['f_top'][1]), (z(PLACE['f_top'][0]) + upper[2] + .05 * L) / 2])
        else: j[f'{t}_mid'] = np.array([x, s.height(PLACE['h_mid'][1]), max(z(PLACE['h_mid'][0]), ankle[2] + .05 * L)]); j[f'{t}_top'] = np.array([x, s.height(PLACE['h_top'][1]), z(PLACE['h_top'][0])])
    def centre(v, w):     # middle of the body, left to right
        k = s.p[(np.abs(s.p[:, 1] - v) < .03) & (np.abs(s.p[:, 2] - w) < .03)]; return float((np.quantile(k[:, 0], .02) + np.quantile(k[:, 0], .98)) / 2) if len(k) > 20 else float(np.mean([p[0] for p in s.paw.values()]))
    for n in ('neck_base', 'hips', 'tail_base'): u, v = PLACE[n]; j[n] = np.array([centre(s.height(v), z(u)), s.height(v), z(u)])
    neck = j['neck_base']; head = s.p[(s.p[:, 2] > neck[2] + .05 * L) & (s.p[:, 1] > s.height(1.55))]
    far = np.hypot(head[:, 0] - neck[0], head[:, 2] - neck[2]); tip = head[far >= np.quantile(far, .996)].mean(0); way = tip - neck; flat = np.hypot(way[0], way[2]); j['nose'] = tip - np.array([way[0], 0, way[2]]) / flat * .012
    j['poll'] = neck + np.array([.10 * way[0], .46 * flat + .23 * way[1], .36 * way[2]])
    tail_bones(s, j, legs); return {n: [round(float(c), 4) for c in p * flip] for n, p in j.items()}, s.sure


def tail_bones(s, j, legs):
    """A raised or outstretched tail is followed; otherwise the tail is taken to hang down."""
    base, L, p = j['tail_base'], s.length, s.p; k = p[((p[:, 2] < s.rump - .03 * L) & (p[:, 1] > s.height(1.15))) | ((p[:, 1] > s.height(2.12)) & (p[:, 2] < s.rump + .45 * L))]
    for row in legs.values(): k = k[np.hypot(k[:, 0] - row[-1][0], k[:, 2] - row[-1][2]) > .05 * L] if len(k) else k
    far = np.linalg.norm(k - base, axis=1) if len(k) else np.zeros(1)
    if len(k) > .002 * len(p) and far.max() > .15 * L:
        end = np.quantile(far, .97); tip = k[far >= end].mean(0); half = k[np.abs(far - end / 2) < .06 * L]; j['tail_tip'] = tip; j['tail_mid'] = half.mean(0) if len(half) > 30 else (base + tip) / 2
    else: j['tail_mid'] = np.array([base[0], s.height(1.08), s.rump + .01 * L]); j['tail_tip'] = np.array([base[0], s.height(.55), s.rump - .03 * L])


def guess_file(path, turned=False):
    from pathlib import Path
    from paint_from_photo import Glb
    return guess(surface_points(Glb(Path(path).read_bytes()), 1_000_000)[0], turned)

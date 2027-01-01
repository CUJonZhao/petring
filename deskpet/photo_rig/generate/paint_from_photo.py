"""Put the photo's own colours on a generated dog mesh, and check that its four legs are apart.

  python paint_from_photo.py cutout.png seed2.glb seed2-photo.glb [--check match.png]

The camera is found by matching the mesh's outline and shading to the cut-out. What the photo shows
is painted from the photo; the rest keeps the generated pattern, shifted to the photo's colours.
Needs numpy, scipy and Pillow, which ComfyUI already installs.
"""
import argparse, io, json, struct, sys
from pathlib import Path
import numpy as np
from PIL import Image
from scipy import ndimage as nd
from scipy.optimize import lsq_linear, minimize
from scipy.spatial import cKDTree

MIN_MATCH = .88         # outline overlap (IoU) below which the photo is not trusted
LEGS_APART = .12        # four separate legs up to this share of the height
DTYPE = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}


class PaintError(Exception):
    """The mesh or the photo cannot be used; the message says why."""


# ---- GLB ---------------------------------------------------------------------
class Glb:
    """A GLB with one textured mesh part. Only its colour picture is ever changed, or the whole mesh turned. Y is up."""
    def __init__(self, data):
        try:
            magic, _, _ = struct.unpack_from('<4sII', data); n, _ = struct.unpack_from('<II', data, 12)
            if magic != b'glTF': raise ValueError
            self.doc = json.loads(data[20:20 + n]); size, _ = struct.unpack_from('<II', data, 20 + n); self.bin = data[28 + n:28 + n + size]
        except (struct.error, ValueError): raise PaintError('not a GLB file') from None
        parts = [p for m in self.doc.get('meshes', []) for p in m['primitives']]
        if len(parts) != 1: raise PaintError(f'expected one mesh part, found {len(parts)}')
        part = parts[0]
        try:
            self.verts = self.read(part['attributes']['POSITION']).astype(float); self.normals = self.read(part['attributes']['NORMAL']).astype(float)
            self.uv = self.read(part['attributes']['TEXCOORD_0']).astype(float); self.faces = self.read(part['indices']).reshape(-1, 3).astype(np.int64)
            pbr = self.doc['materials'][part['material']]['pbrMetallicRoughness']; self.image = self.doc['textures'][pbr['baseColorTexture']['index']]['source']
            self.view = self.doc['images'][self.image]['bufferView']
        except KeyError as e: raise PaintError(f'the mesh has no {e.args[0]}') from None
        self.texture = np.asarray(Image.open(io.BytesIO(self.chunk(self.view))).convert('RGB'))

    def chunk(self, i): v = self.doc['bufferViews'][i]; o = v.get('byteOffset', 0); return self.bin[o:o + v['byteLength']]

    def read(self, i):
        a = self.doc['accessors'][i]; v = self.doc['bufferViews'][a['bufferView']]; t = np.dtype(DTYPE[a['componentType']]); w = WIDTH[a['type']]
        return np.ndarray((a['count'], w), t, self.bin, v.get('byteOffset', 0) + a.get('byteOffset', 0), (v.get('byteStride') or t.itemsize * w, t.itemsize))

    def save(self, path, texture):
        out = io.BytesIO(); Image.fromarray(texture).save(out, 'PNG'); doc = json.loads(json.dumps(self.doc)); body = bytearray()
        for i, v in enumerate(doc['bufferViews']):
            c = out.getvalue() if i == self.view else self.chunk(i); body += bytes(-len(body) % 4); v['byteOffset'] = len(body); v['byteLength'] = len(c); body += c
        body += bytes(-len(body) % 4); doc['images'][self.image]['mimeType'] = 'image/png'; doc['buffers'] = [{'byteLength': len(body)}]
        head = json.dumps(doc, separators=(',', ':')).encode(); head += b' ' * (-len(head) % 4)
        Path(path).write_bytes(struct.pack('<4sII', b'glTF', 2, 28 + len(head) + len(body)) + struct.pack('<I4s', len(head), b'JSON') + head + struct.pack('<I4s', len(body), b'BIN\0') + body)


def facing(points):
    """Degrees that the dog is turned away from +Z: along the trunk, towards the end with the head."""
    y = points[:, 1]; h = (y - y.min()) / np.ptp(y); trunk = points[(h > .42) & (h < .68)][:, (0, 2)]; mid = np.median(trunk, 0); along = np.linalg.eigh(np.cov((trunk - mid).T))[1][:, 1]
    along = along * np.sign(((points[h > .8][:, (0, 2)] - mid) @ along).mean()); return float(np.degrees(np.arctan2(along[0], along[1])))


def straighten(path, limit=30):
    """Turn a mesh that was generated facing another way to face +Z. Returns the degrees it was off, or 0."""
    g = Glb(Path(path).read_bytes()); off = facing(surface_points(g, 100_000)[0])
    if abs(off) < limit: return 0
    c, s = np.cos(np.radians(off)), np.sin(np.radians(off)); part = [p for m in g.doc['meshes'] for p in m['primitives']][0]; body = bytearray(g.bin)
    for name in ('POSITION', 'NORMAL'):
        i = part['attributes'][name]; a = g.doc['accessors'][i]; v = g.doc['bufferViews'][a['bufferView']]; d = np.ndarray((a['count'], 3), '<f4', body, v.get('byteOffset', 0) + a.get('byteOffset', 0), (v.get('byteStride') or 12, 4)); x, z = d[:, 0].copy(), d[:, 2].copy(); d[:, 0], d[:, 2] = c * x - s * z, s * x + c * z
        if 'min' in a: a['min'], a['max'] = d.min(0).tolist(), d.max(0).tolist()
    g.bin = bytes(body); g.save(path, g.texture); return round(off)


def surface_points(g, count, seed=0):
    """Evenly spread points: positions and texture coordinates."""
    rng = np.random.default_rng(seed); t = g.verts[g.faces]; area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    f = rng.choice(len(t), count, p=area / area.sum()); a, b = rng.random((2, count)); flip = a + b > 1; a[flip], b[flip] = 1 - a[flip], 1 - b[flip]
    w = np.stack([1 - a - b, a, b], 1)[..., None]; return (t[f] * w).sum(1), (g.uv[g.faces[f]] * w).sum(1)


def raster(xy, faces, size, depth=None):
    """Triangle under each pixel (-1: none) and its corner weights. With depth, the nearest wins."""
    W, H = size; t = xy[faces]; lo = np.maximum(np.ceil(t.min(1) - .5), 0).astype(int); hi = np.minimum(np.floor(t.max(1) - .5), (W - 1, H - 1)).astype(int)
    n = np.maximum(hi - lo + 1, 0); count = n.prod(1); owner = np.full(H * W, -1); weight = np.zeros((H * W, 3)); near = np.full(H * W, np.inf)
    ends = np.cumsum(count); start = 0
    while start < len(faces):       # a few million pixels at a time
        stop = max(start + 1, int(np.searchsorted(ends, (ends[start - 1] if start else 0) + 4_000_000))); c = count[start:stop]; f = np.repeat(np.arange(start, stop), c)
        k = np.arange(len(f)) - np.repeat(np.cumsum(c) - c, c); x = lo[f, 0] + k % np.maximum(n[f, 0], 1); y = lo[f, 1] + k // np.maximum(n[f, 0], 1); start = stop
        a, b, d = t[f, 0], t[f, 1], t[f, 2]; px, py = x + .5, y + .5; u, v = b - a, d - a; det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]; det[det == 0] = np.nan
        w1 = ((px - a[:, 0]) * v[:, 1] - (py - a[:, 1]) * v[:, 0]) / det; w2 = (u[:, 0] * (py - a[:, 1]) - u[:, 1] * (px - a[:, 0])) / det
        ok = (w1 >= -1e-9) & (w2 >= -1e-9) & (w1 + w2 <= 1 + 1e-9); f = f[ok]; p = (y * W + x)[ok]; w = np.stack([1 - w1 - w2, w1, w2], 1)[ok]
        z = (depth[faces[f]] * w).sum(1) if depth is not None else np.zeros(len(f)); o = np.lexsort((z, p)); p, first = np.unique(p[o], return_index=True); o = o[first]
        new = z[o] < near[p]; p, o = p[new], o[new]; near[p] = z[o]; owner[p] = f[o]; weight[p] = w[o]
    return owner.reshape(H, W), weight.reshape(H, W, 3), near.reshape(H, W)


def legs_apart(g, grid=128):
    """Highest share of the height below which four separate pieces still stand on the floor (0: never)."""
    p = surface_points(g, 1_500_000)[0][:, (0, 2, 1)]; lo, span = p.min(0), np.ptp(p, axis=0); tall = span[2] / span.max() * (grid - 1)
    q = ((p - lo) / span.max() * (grid - 1)).astype(int); full = np.zeros((grid,) * 3, bool); full[tuple(q.T)] = True; best = 0
    for share in np.arange(.06, .41, .02):
        part = full[:, :, :int(share * tall) + 1]; lab, n = nd.label(part, np.ones((3, 3, 3))); size = np.bincount(lab.ravel(), minlength=n + 1); size[0] = 0
        low = np.unique(lab[:, :, :int(.06 * tall) + 2]); standing = sum(size[i] > .03 * size.sum() for i in low if i)
        if standing < 4: break
        best = float(share)
    return round(best, 2)


# ---- camera ------------------------------------------------------------------
def load_cutout(path):
    """The photo on black, as make_dog.py saves it, and where the dog is."""
    im = np.asarray(Image.open(path).convert('RGB')); m = nd.binary_fill_holes(nd.binary_closing(np.pad(im.max(2) > 6, 8), iterations=4))[8:-8, 8:-8]
    lab, n = nd.label(m)
    if not n or im.shape[0] != im.shape[1]: raise PaintError('the cut-out must be a square picture with a dog on black')
    return im, lab == 1 + np.argmax(np.bincount(lab.ravel())[1:])


def project(cam, v):
    """Image position (0 to 1) and distance. cam: azimuth, elevation, roll, log distance, log zoom, shift x, y."""
    az, el, roll, dist, zoom, cx, cy = cam; back = np.array([np.cos(el) * np.cos(az), np.sin(el), -np.cos(el) * np.sin(az)]); dist = np.exp(dist)
    right = np.cross(-back, (0, 1, 0)); right /= np.linalg.norm(right); up = np.cross(right, -back); c, s = np.cos(roll), np.sin(roll); right, up = right * c + up * s, up * c - right * s
    z = dist - v @ back; z = np.where(z > 1e-3, z, np.nan); f = np.exp(zoom) * dist
    return np.stack([.5 + cx + f * (v @ right) / z, .5 + cy - f * (v @ up) / z], 1), z, back * dist


def splat(cam, points, grey, n):
    xy, z, _ = project(cam, points); p = np.floor(xy * n); ok = np.isfinite(z) & (p >= 0).all(1) & (p < n).all(1); o = np.flatnonzero(ok); o = o[np.argsort(-z[o])]
    i = p[o].astype(int); im = np.zeros((n, n)); hit = np.zeros((n, n), bool); im[i[:, 1], i[:, 0]] = grey[o]; hit[i[:, 1], i[:, 0]] = True; return im, hit


def mismatch(cam, points, grey, photo, mask, shading):
    n = len(mask); im, hit = splat(cam, points, grey, n); both = hit & mask; loss = 1 - both.sum() / (hit | mask).sum()
    if both.sum() < 50: return loss + 2 * shading
    a, b = (nd.gaussian_filter(x, n / 128)[both] for x in (im, photo)); return loss + shading * (1 - np.corrcoef(a, b)[0, 1] if a.std() * b.std() > 1e-6 else 1)


def find_camera(g, image, mask):
    """Try views all around the dog, then refine the best ones."""
    points, uv = surface_points(g, 200_000); H, W = g.texture.shape[:2]; i = (uv % 1 * (W, H)).astype(int); grey = g.texture[i[:, 1], i[:, 0]].mean(1)
    def small(n): k = lambda a: np.asarray(Image.fromarray(a).resize((n, n), Image.BOX)); return k(image).mean(2), k(mask.astype('u1') * 255) > 127
    def refine(cam, steps, n, shading, tries):
        photo, m = small(n); start = np.vstack([cam, cam + np.diag(steps)])
        return minimize(mismatch, cam, (points, grey, photo, m, shading), 'Nelder-Mead', options={'initial_simplex': start, 'maxfev': tries})
    photo, m = small(64); views = [np.array([np.radians(a), np.radians(e), 0, np.log(2.5), 0, 0, 0]) for a in range(0, 360, 30) for e in (5, 30)]
    views.sort(key=lambda c: mismatch(c, points, grey, photo, m, .5)); rough = [refine(c, (.25, .2, .1, .3, .15, .08, .08), 64, .5, 300) for c in views[:5]]
    best = refine(min(rough, key=lambda r: r.fun).x, (.05, .05, .02, .2, .03, .02, .02), 192, .7, 350).x
    _, hit = splat(best, points, grey, 192); m = small(192)[1]; hit = nd.binary_closing(hit); return best, float((hit & m).sum() / (hit | m).sum())


def find_shift(render, hit, photo, mask, reach=8, n=256):
    """Small smooth offsets (in image widths) from the render to the photo, for what the camera alone cannot line up."""
    def prep(im, m): a = np.asarray(Image.fromarray(im.mean(2).astype('f4')).resize((n, n), Image.BOX)).astype(float); m = np.asarray(Image.fromarray(m.astype('f4')).resize((n, n), Image.BOX)).astype(float); return a, m
    a, am = prep(render, hit); b, bm = prep(photo, mask); blur = lambda x, s=9: nd.gaussian_filter(x, s)
    def flat(x, m): mean = blur(x * m) / (blur(m) + 1e-3); return np.where(m > .5, (x - mean) / np.sqrt(blur((x - mean) ** 2 * m) / (blur(m) + 1e-3) + 60), 0)
    a, b = flat(a, am), flat(b, bm); steps = [(y, x) for y in range(-reach, reach + 1) for x in range(-reach, reach + 1)]
    cost = np.stack([blur((a - nd.shift(b, (-y, -x), order=0)) ** 2 * .5 + 2 * (am - nd.shift(bm, (-y, -x), order=0)) ** 2) + .002 * (x * x + y * y) for y, x in steps])
    soft = np.exp(-(cost - cost.min(0)) / .03); soft /= soft.sum(0); field = np.tensordot(np.array(steps, float), soft, (0, 0)); w = blur(am, 8) + 1e-3
    return np.stack([blur(f * am, 8) / w for f in field[::-1]]) / n      # x, y


# ---- colours -----------------------------------------------------------------
LIGHT = np.array([.3, .59, .11])


def tone_map(source, target, weight):
    """A function that gives the generated colours the photo's light and tint.

    Light follows one curve, never steeper than 1.6, and the tint is shifted by an amount that depends on the
    light. Curves for red, green and blue apart would blow up the faint tints in white fur into green and pink."""
    def quantile(x, q): o = np.argsort(x); c = np.cumsum(weight[o]); return np.interp(q * c[-1], c, x[o])
    q = np.linspace(.02, .98, 17); ya, yb = source @ LIGHT, target @ LIGHT; a = np.maximum.accumulate(quantile(ya, q) + np.arange(17) * 1e-3); b = quantile(yb, q)
    rise = np.maximum(np.diff(a), 1e-3); curve = np.cumsum(lsq_linear(np.tril(np.ones((17, 17))), b, (np.r_[0, 0 * rise], np.r_[255, 1.6 * rise + 1e-6])).x)     # closest curve within the limit
    tint = lambda x, y: x - y[:, None]; ta, tb = tint(source, ya), tint(target, yb)
    def bands(y, t):     # eight bands of equal rank, so that large even areas cannot shift the borders
        o = np.argsort(y + np.random.default_rng(0).random(len(y)) * 1e-6); k = np.empty(len(y), int); c = np.cumsum(weight[o]); k[o] = np.minimum(8 * c / c[-1], 7).astype(int); n = np.bincount(k, weight, 8) + 1e-9
        mean = np.stack([np.bincount(k, weight * t[:, i], 8) / n for i in range(3)], 1); return np.bincount(k, weight * y, 8) / n, mean, np.sqrt(np.average(((t - mean[k]) ** 2).sum(1), weights=weight + 1e-9))
    (centre, ma, have), (_, mb, want) = bands(ya, ta), bands(yb, tb); centre = np.maximum.accumulate(centre + np.arange(8) * 1e-3)
    gain = np.clip(want / (have + 1e-6), .5, 1.2 + .8 * ramp(have, 8, 25))      # strengthen real colours, not traces of them
    def apply(x):
        y = x @ LIGHT; new = np.interp(y, a, curve); new = np.where(y < a[0], curve[0] - (a[0] - y) * min(1, curve[0] / max(a[0], 1)), np.where(y > a[-1], curve[-1] + (y - a[-1]) * min(1, (255 - curve[-1]) / max(255 - a[-1], 1)), new))
        was, now = (np.stack([np.interp(y, centre, m[:, c]) for c in range(3)], 1) for m in (ma, mb)); return np.clip(new[:, None] + now + gain * (tint(x, y) - was), 0, 255)
    return apply


def spread(pos, base, photo, weight, reach=.06, seed=0):
    """Carry the colour difference a little way past the photo's edge, so that no seam shows."""
    good = np.flatnonzero(weight > .8); todo = np.flatnonzero(weight < .99)
    if not len(good) or not len(todo): return base
    good = np.random.default_rng(seed).permutation(good)[:60_000]; d, i = cKDTree(pos[good]).query(pos[todo], 16, distance_upper_bound=reach, workers=-1); ok = np.isfinite(d)
    gap = np.vstack([(photo - base)[good], np.zeros(3)]); near = np.where(ok[:, 0], d[:, 0], reach); w = np.where(ok, np.exp(-((np.where(ok, d, 0) - near[:, None]) / .012) ** 2), 0)
    base = base.copy(); base[todo] += (gap[i] * w[..., None]).sum(1) / (w.sum(1)[:, None] + 1e-9) * (1 - ramp(near, 0, reach))[:, None]; return np.clip(base, 0, 255)


def ramp(x, lo, hi): x = np.clip((x - lo) / (hi - lo), 0, 1); return x * x * (3 - 2 * x)


def paint(cutout, mesh, output, check=None):
    """Write the repainted mesh and return how well the photo matched it."""
    image, mask = load_cutout(cutout); g = Glb(Path(mesh).read_bytes()); cam, match = find_camera(g, image, mask); report = {'match': round(match, 3), 'side': 'left' if np.cos(cam[0]) > 0 else 'right'}     # the dog's side that the photo shows
    if match < MIN_MATCH: raise PaintError(f'the photo and the mesh do not line up (match {match:.2f}, needs {MIN_MATCH})')
    n = len(image); H, W = g.texture.shape[:2]; xy, z, eye = project(cam, g.verts); owner, w, near = raster(xy * n, g.faces, (n, n), z); hit = owner >= 0
    at = (g.uv[g.faces[owner]] * w[..., None]).sum(2) % 1 * (W, H); render = np.where(hit[..., None], g.texture[np.minimum(at[..., 1].astype(int), H - 1), np.minimum(at[..., 0].astype(int), W - 1)], 0)
    shift = find_shift(render, hit, image, mask)
    # Trust a pixel less near the dog's outline and near steps in depth, where a small error picks up the wrong thing.
    deep = np.where(hit, near, near[hit].max() + 1); step = nd.maximum_filter(deep, 3) - nd.minimum_filter(deep, 3) > .05; trust = ramp(nd.distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1], .004 * n, .014 * n); calm = ramp(nd.distance_transform_edt(~step), .001 * n, .006 * n)
    # Look up every texel of the mesh in the photo.
    tex, tw, _ = raster(g.uv % 1 * (W, H) if g.uv.min() < 0 or g.uv.max() > 1 else g.uv * (W, H), g.faces, (W, H)); used = tex >= 0; f = g.faces[tex[used]]; tw = tw[used][..., None]
    pos = (g.verts[f] * tw).sum(1); nor = (g.normals[f] * tw).sum(1); nor /= np.linalg.norm(nor, axis=1)[:, None] + 1e-9; p, dist, _ = project(cam, pos); ray = eye - pos; ray /= np.linalg.norm(ray, axis=1)[:, None]
    look = lambda im, q, order=1, **k: nd.map_coordinates(im, (q[:, 1] * n - .5, q[:, 0] * n - .5), order=order, mode='nearest', **k)
    field = np.stack([nd.map_coordinates(s, (p[:, 1] * 256 - .5, p[:, 0] * 256 - .5), order=1, mode='nearest') for s in shift], 1); q = p + field
    seen = dist < look(nd.maximum_filter(np.where(hit, near, 0), 3), p, 0) + .006; weight = seen * ramp((nor * ray).sum(1), .08, .40) * look(trust, q) * look(calm, p)
    photo = np.stack([look(image[..., c].astype(float), q) for c in range(3)], 1); old = g.texture[used].astype(float); base = tone_map(old, photo, weight)(old); base = spread(pos, base, photo, weight); texture = np.zeros((H, W, 3)); texture[used] = base + (photo - base) * weight[:, None]
    idx = nd.distance_transform_edt(~used, return_distances=False, return_indices=True); texture = np.clip(texture[tuple(idx)] + .5, 0, 255).astype('u1')     # fill the gaps between UV islands
    g.save(output, texture); report.update(painted=round(float((weight > .5).mean()), 3), shift_px=round(float(np.abs(shift * n).max()), 1))
    if check:
        new = np.where(hit[..., None], texture[np.minimum(at[..., 1].astype(int), H - 1), np.minimum(at[..., 0].astype(int), W - 1)], 0); Image.fromarray(np.hstack([image, render, new]).astype('u1')).save(check)
    return report


def main():
    ap = argparse.ArgumentParser(description="Paint a generated dog with its photo's colours."); ap.add_argument('cutout'); ap.add_argument('mesh'); ap.add_argument('output'); ap.add_argument('--check', help='save photo, before and after side by side'); o = ap.parse_args()
    try: r = paint(o.cutout, o.mesh, o.output, o.check); legs = legs_apart(Glb(Path(o.mesh).read_bytes()))
    except (PaintError, OSError) as e: sys.exit(f'[paint] error: {e}')
    print(f"[paint] match {r['match']}, {r['painted']:.0%} of the surface from the photo, wrote {o.output}")
    print(f'[paint] legs are apart up to {legs:.0%} of the height' + ('' if legs >= LEGS_APART else ': joined, use another version'))


if __name__ == '__main__': main()

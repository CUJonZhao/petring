"""Give a generated dog well-formed paws.

  python fix_paws.py dog.glb dog-paws.glb

Paws come out as stumps when grass hides them in the photo or the photo is soft. Each one is cut off above the
toes and replaced by a sculpted paw (assets/paw.npz), fitted to the leg's thickness and place and coloured from
the fur around it. It is a believable paw, not a copy of this dog's own. Needs numpy, scipy and Pillow.
"""
import argparse, io, json, struct, sys
from pathlib import Path
import numpy as np
from PIL import Image
from scipy import ndimage as nd
from scipy.spatial import cKDTree
from guess_joints import CELL, Shape
from paint_from_photo import Glb, PaintError, ramp, raster, surface_points

PAW = Path(__file__).with_name('assets') / 'paw.npz'
TILE = 320      # pixels for one paw


def smooth_normals(v, f, same):
    """Normals of a mesh whose vertices are split along texture seams; `same` numbers the places."""
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]); total = np.zeros((same.max() + 1, 3))
    for i in range(3): np.add.at(total, same[f[:, i]], n)
    n = total[same]; return n / (np.linalg.norm(n, axis=1)[:, None] + 1e-12)


def write_glb(path, verts, normals, uv, faces, texture):
    png = io.BytesIO(); Image.fromarray(texture).save(png, 'PNG'); parts = [np.asarray(verts, '<f4'), np.asarray(normals, '<f4'), np.asarray(uv, '<f4'), np.asarray(faces, '<u4').reshape(-1, 1)]; body = bytearray(); views = []; acc = []
    for p, kind, target in zip(parts, ('VEC3', 'VEC3', 'VEC2', 'SCALAR'), (34962, 34962, 34962, 34963)):
        views.append({'buffer': 0, 'byteOffset': len(body), 'byteLength': p.nbytes, 'target': target}); a = {'bufferView': len(acc), 'componentType': 5125 if kind == 'SCALAR' else 5126, 'count': len(p), 'type': kind}; body += p.tobytes()
        if not acc: a.update(min=p.min(0).tolist(), max=p.max(0).tolist())
        acc.append(a)
    views.append({'buffer': 0, 'byteOffset': len(body), 'byteLength': len(png.getvalue())}); body += png.getvalue(); body += bytes(-len(body) % 4)
    doc = {'asset': {'version': '2.0', 'generator': 'petring fix_paws'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0, 'name': 'dog'}], 'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'NORMAL': 1, 'TEXCOORD_0': 2}, 'indices': 3, 'material': 0}]}],
           'materials': [{'doubleSided': True, 'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}, 'metallicFactor': 0, 'roughnessFactor': 1}}], 'textures': [{'source': 0, 'sampler': 0}], 'samplers': [{'magFilter': 9729, 'minFilter': 9987}], 'images': [{'bufferView': 4, 'mimeType': 'image/png'}], 'accessors': acc, 'bufferViews': views, 'buffers': [{'byteLength': len(body)}]}
    head = json.dumps(doc, separators=(',', ':')).encode(); head += b' ' * (-len(head) % 4); Path(path).write_bytes(struct.pack('<4sII', b'glTF', 2, 28 + len(head) + len(body)) + struct.pack('<I4s', len(head), b'JSON') + head + struct.pack('<I4s', len(body), b'BIN\0') + body)


class Leg:
    """Axis and outline of a lower leg, slice by slice. Long fur behind the leg must not pull the axis away."""
    def __init__(self, s, leg, points):
        self.tall = tall = s.back - s.floor; x, z = s.paw[leg]; i, j = (x - s.lo[0]) / CELL, (z - s.lo[2]) / CELL; rows = []; start = int((s.floor - s.lo[1]) / CELL) + 2; self.y0 = s.lo[1] + (start + .5) * CELL
        for k in range(start, int((s.height(.8) - s.lo[1]) / CELL)):
            solid = nd.binary_fill_holes(nd.binary_closing(s.vox[:, k - 1:k + 2].any(1), iterations=2)); deep = nd.distance_transform_edt(solid); a, b = np.ogrid[:solid.shape[0], :solid.shape[1]]; deep = deep * (np.hypot(a - i, b - j) < .09 * tall / CELL)
            if deep.max() > 0: top = deep >= .92 * deep.max(); ni, nj = (q[top].mean() for q in np.broadcast_arrays(a, b)); i += np.clip(ni - i, -1.5, 1.5); j += np.clip(nj - j, -2.5, 2.5)
            rows.append((s.lo[0] + (i + .5) * CELL, s.lo[2] + (j + .5) * CELL, deep.max() * CELL))
        self.rows = nd.gaussian_filter1d(np.array(rows), 2.5, axis=0, mode='nearest'); near = np.abs(points[:, 1] - s.floor) < .45 * tall; p = points[near]; c = self.at(p[:, 1]); d = p[:, (0, 2)] - c[:, :2]; r = np.hypot(*d.T); ok = (r > .4 * c[:, 2]) & (r < 1.55 * c[:, 2] + .01 * tall); d, r, h = d[ok], r[ok], p[ok, 1]
        self.wide = float(np.median(r[np.abs(h - s.floor - .14 * tall) < .02 * tall])); self.tree = cKDTree(np.c_[d / r[:, None] * self.wide, h]); self.r = r
    def at(self, y): k = (np.asarray(y, float) - self.y0) / CELL; n = np.arange(len(self.rows)); return np.stack([np.interp(k, n, self.rows[:, c]) for c in range(3)], -1)      # x, z, inner radius
    def radius(self, way, y): d, i = self.tree.query(np.c_[way * self.wide, y], 24, workers=-1); return np.quantile(self.r[i], .6, axis=1)


def standing(s, height):
    """Voxels of the four separate paws below a height, as one label per leg."""
    lab, _ = nd.label(s.vox[:, :int((height - s.lo[1]) / CELL) + 1], np.ones((3, 3, 3))); low = lab[:, :int((s.floor + .05 * (s.back - s.floor) - s.lo[1]) / CELL) + 1]; i, j, l = np.nonzero(low); return lab, {t: lab[i[k], j[k], l[k]] for t, (x, z) in s.paw.items() for k in [np.hypot(s.lo[0] + i * CELL - x, s.lo[2] + l * CELL - z).argmin()]}


def spread(s, leg, points):
    """Footprint over the leg's cross-section: a stump is about as wide as the leg."""
    tall = s.back - s.floor; L = Leg(s, leg, points); lab, mine = standing(s, s.floor + .07 * tall); foot = nd.binary_fill_holes(nd.binary_closing((lab == mine[leg]).any(1), iterations=2)); return float(foot.sum() * CELL ** 2 / (np.pi * L.at(s.floor + .15 * tall)[2] ** 2))


def fit(paw, s, leg, points):
    """Shape the paw for one leg. Returns its vertices, the old paw's voxels, the heights of the cut and the sole, and how far up each vertex is; None if the legs are joined."""
    L = Leg(s, leg, points); tall = L.tall; k = float(np.clip(L.at(s.floor + .14 * tall)[2] / .245, .14 * tall, .28 * tall)); cut = s.floor + max(.115 * tall, .74 * k); lab, mine = standing(s, cut + .02 * tall)
    if list(mine.values()).count(mine[leg]) > 1: return None
    old = lab == mine[leg]; sole = s.lo[1] + (np.quantile(np.nonzero(old)[1], .01) + .5) * CELL; v = paw['v']; y = v[:, 1]; up = sole + np.where(y < .5, y * k, np.interp(y, [.5, 1.02, 1.2], [.5 * k, cut - sole, cut - sole + .045 * tall])); b = ramp(y, .50, .96)[:, None]
    out = np.radians(5) * (1 if leg[1] == 'l' else -1); turn = np.array([[np.cos(out), np.sin(out)], [-np.sin(out), np.cos(out)]]); own = L.at(sole + .55 * k)[:2] + (v[:, (0, 2)] + [0, .05]) @ turn.T * k
    axis = L.at(up)[:, :2]; d = v[:, (0, 2)] - np.c_[0 * y, np.interp(y, [.42, 1.25], [-.03, -.10])]; way = d / (np.hypot(*d.T)[:, None] + 1e-9); leg_side = axis + way * (L.radius(way, up) * np.interp(y, [.9, 1.0, 1.06, 1.2], [1.01, 1.01, .985, .90]))[:, None]
    flat = own + (leg_side - own) * b; return np.c_[flat[:, 0], up, flat[:, 1]], old, cut, sole, b


def colours(paw, v, n, b, src, col, cut, sole, tall, light):
    """A tile for one paw: smooth fur colour from nearby, the leg's own fur texture, dark claws and pads."""
    src, col = src[col[:, 1] < 1.0 * col[:, 0] + 3], col[col[:, 1] < 1.0 * col[:, 0] + 3]      # no green from the grass
    own = (np.linalg.norm(src[:, (0, 2)] - v[:, (0, 2)].mean(0), axis=1) < .22 * tall) & (src[:, 1] < cut + .16 * tall); src, col = src[own], col[own]; good = src[:, 1] > sole + .35 * (cut - sole); base, shade = src[good], col[good]     # the lowest part is often grass
    pick = np.random.default_rng(0).permutation(len(base))[:30000]; tree = cKDTree(base[pick]); soft = lambda q: shade[pick][tree.query(q, 250, workers=-1)[1]].mean(1)
    owner, w, _ = raster(paw['uv'] * TILE, paw['f'].astype(int), (TILE, TILE)); used = owner >= 0; f = paw['f'].astype(int)[owner[used]]; w = w[used][..., None]; mix = lambda a: (a[f] * w).sum(1); p, m = mix(v), mix(n); fur = soft(p)
    above = src[:, 1] > cut; up = p.copy(); up[:, 1] = cut + .01 * tall + np.abs(cut - p[:, 1]) % (.12 * tall); leg = cKDTree(src[above]); near = leg.query(up, 10, workers=-1)[1]; fur = fur + .55 * (col[above][near].mean(1) - soft(src[above][near[:, 0]]))
    join = ramp(mix(b), .5, 1); near = cKDTree(src).query(p, 6, workers=-1)[1]; fur = fur + (col[near].mean(1) - fur) * join      # exactly the leg's colours at the joint
    dark = mix(paw['shade'][:, None]); fur = fur * (.62 + .38 * ramp(dark, .15, .8)); pad = ramp(-m[:, 1:2], .55, .9) * (p[:, 1:2] < sole + .05 * tall); fur = fur * (1 - pad) + np.array([72, 60, 57]) * pad; claw = ramp(mix(paw['claw'][:, None]), .3, .7); fur = fur * (1 - claw) + (np.array([104, 90, 82]) if light else np.array([46, 39, 37])) * claw
    tile = np.zeros((TILE, TILE, 3)); tile[used] = fur; near = nd.distance_transform_edt(~used, return_distances=False, return_indices=True); return np.clip(tile[tuple(near)] + .5, 0, 255).astype('u1')


STUMP = 1.7


def stumps(path):
    """Is a paw so small that it is hardly wider than its leg?"""
    points = surface_points(Glb(Path(path).read_bytes()), 1_000_000)[0]; s = Shape(points); return bool(s.sure and min(spread(s, t, points) for t in s.paw) < STUMP)


def fix(source, target, legs=('fl', 'fr', 'hl', 'hr')):
    """Returns the legs whose paws were replaced."""
    g = Glb(Path(source).read_bytes()); points, uv = surface_points(g, 1_000_000); s = Shape(points); H, W = g.texture.shape[:2]; at = (uv % 1 * (W, H)).astype(int); col = g.texture[at[:, 1], at[:, 0]].astype(float); paw = dict(np.load(PAW)); same = np.unique(np.round(paw['v'] * 1e4).astype(int), axis=0, return_inverse=True)[1].ravel()
    if not s.sure: return []
    tall = s.back - s.floor; low = points[:, 1] - s.floor; light = np.median(col[(low > .12 * tall) & (low < .25 * tall)].mean(1)) > 175; drop = np.zeros(len(g.verts), bool); cell = np.clip(((g.verts - s.lo) / CELL).astype(int), 0, np.array(s.vox.shape) - 1); new = []; done = []
    for t in legs:
        r = fit(paw, s, t, points)
        if r is None: continue
        v, old, cut, sole, b = r; wide = nd.binary_dilation(np.pad(old, ((0, 0), (0, 4), (0, 0))), np.ones((3, 3, 3)), 2); inside = (cell[:, 1] < wide.shape[1]) & (g.verts[:, 1] < cut); inside[inside] = wide[tuple(cell[inside].T)]; drop |= inside
        n = smooth_normals(v, paw['f'].astype(int), same); new.append((v, n, colours(paw, v, n, b, points, col, cut, sole, tall, light))); done.append(t)
    if not done: return []
    faces = g.faces[~drop[g.faces].all(1)]; texture = np.vstack([g.texture, np.zeros((TILE, W, 3), 'u1')]); full = H + TILE; V, N, U, F = [g.verts], [g.normals], [g.uv * (1, H / full)], [faces]; count = len(g.verts)
    for i, (v, n, tile) in enumerate(new): texture[H:, i * TILE:(i + 1) * TILE] = tile; V.append(v); N.append(n); U.append((paw['uv'] * TILE + (i * TILE, H)) / (W, full)); F.append(paw['f'].astype(int) + count); count += len(v)
    V, N, U, F = map(np.vstack, (V, N, U, F)); keep, F = np.unique(F, return_inverse=True); write_glb(target, V[keep], N[keep], U[keep], F.reshape(-1, 3), texture); return done


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mesh'); ap.add_argument('output'); o = ap.parse_args()
    try: done = fix(o.mesh, o.output)
    except (PaintError, OSError) as e: sys.exit(f'[paws] error: {e}')
    print(f"[paws] new paws: {', '.join(done) or 'none, the legs are joined'}")


if __name__ == '__main__': main()

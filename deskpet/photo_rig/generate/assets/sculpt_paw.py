"""Sculpts paw.npz, the dog paw that fix_paws.py puts on. Needs scikit-image and xatlas; only to change the paw.

Units: 1 is about the length of the paw. Sole at y = 0, toes towards +z, leg centre near x = z = 0.
"""
from pathlib import Path
import numpy as np, xatlas
from skimage.measure import marching_cubes

CELL = .024; lo = np.array([-.62, -.06, -.52]); hi = np.array([.62, 1.25, .95])
grid = np.stack(np.meshgrid(*[np.arange(a, b, CELL) for a, b in zip(lo, hi)], indexing='ij'), -1)


def turn(p, yaw=0, pitch=0):
    c, s = np.cos(yaw), np.sin(yaw); p = np.stack([c * p[..., 0] - s * p[..., 2], p[..., 1], s * p[..., 0] + c * p[..., 2]], -1); c, s = np.cos(pitch), np.sin(pitch); return np.stack([p[..., 0], c * p[..., 1] - s * p[..., 2], s * p[..., 1] + c * p[..., 2]], -1)
def egg(centre, radii, yaw=0, pitch=0): q = turn(grid - centre, yaw, pitch) / radii; k = np.linalg.norm(q, axis=-1); g = np.linalg.norm(q / radii, axis=-1) + 1e-9; return k * (k - 1) / g
def pill(a, b, ra, rb, flat=1.):
    a, b = np.array(a), np.array(b); d = b - a; t = np.clip(((grid - a) @ d) / (d @ d), 0, 1); q = grid - a - t[..., None] * d; q = q / np.array([1, 1, flat]); return np.linalg.norm(q, axis=-1) - (ra + (rb - ra) * t)
def join(a, b, k): h = np.clip(.5 + .5 * (b - a) / k, 0, 1); return b + (a - b) * h - k * h * (1 - h)


TOES = [(-.235, .19, .13), (-.088, .30, .04), (.088, .30, -.04), (.235, .19, -.13)]     # x, z, yaw (they fan out a little)
body = join(pill((0, 1.25, -.10), (0, .42, -.03), .25, .235, .95), egg((0, .23, .07), (.325, .225, .31)), .16)
toes = None; claws = []
for x, z, yaw in TOES:
    way = np.array([-np.sin(yaw), 0, np.cos(yaw)]); small = .93 if abs(x) > .2 else 1.
    knuckle = egg(np.array([x, .195, z]), np.array([.122, .165, .190]) * small, yaw, .30); tip = egg(np.array([x, .115, z]) + way * .125, np.array([.116, .120, .150]) * small, yaw, 0); toe = join(knuckle, tip, .12); toes = toe if toes is None else join(toes, toe, .03)
    claws.append((np.array([x, .125, z]) + way * .215, way))
fur = join(body, toes, .10); fur = np.maximum(fur, -(grid[..., 1] - 0.0)); fur = np.maximum(fur, grid[..., 1] - 1.2)
whole = fur; v, f, n, _ = marching_cubes(whole, 0, spacing=(CELL,) * 3); v = v + lo; f = f[:, ::-1]
from scipy.interpolate import RegularGridInterpolator as RG
axes = [np.arange(a, b, CELL) for a, b in zip(lo, hi)]; look = lambda field: RG(axes, field, bounds_error=False, fill_value=None)
soft = np.stack(np.gradient(whole, CELL), -1); n = np.stack([look(soft[..., i])(v) for i in range(3)], 1); n /= np.linalg.norm(n, axis=1)[:, None]; claw = np.zeros(len(v))
shade = sum(np.clip(look(whole)(v + n * d) / d, 0, 1) for d in (.05, .10, .18)) / 3      # open space in front of the surface: dark between the toes
keep = ~(v[f][:, :, 1] > 1.19).all(1); f = f[keep]; used = np.unique(f); new = -np.ones(len(v), int); new[used] = np.arange(len(used)); v, n, claw, shade, f = v[used], n[used], claw[used], shade[used], new[f]
area = np.einsum('ij,ij->i', np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), n[f[:, 0]])
if np.median(area) < 0: f = f[:, ::-1]
for a, way in claws:       # curved cones, pushed a little into the toes
    side = np.cross([0, 1, 0], way); t = np.linspace(0, 1, 7); k = np.linspace(0, 2 * np.pi, 12, endpoint=False); mid = a + way * (t * .10)[:, None] + np.array([0, 1, 0]) * (.010 * t - .062 * t ** 2)[:, None]; along = np.gradient(mid, axis=0); along /= np.linalg.norm(along, axis=1)[:, None]; over = np.cross(along, side); thick = .036 * (1 - t ** 1.8) + .004
    out = side * np.cos(k)[None, :, None] * .8 + over[:, None] * np.sin(k)[None, :, None]; ring = mid[:, None] + out * thick[:, None, None]; q = np.arange(84).reshape(7, 12); u, w, x, y = q[:-1], np.roll(q, -1, 1)[:-1], q[1:], np.roll(q, -1, 1)[1:]; g = np.concatenate([np.stack([u, x, w], -1).reshape(-1, 3), np.stack([w, x, y], -1).reshape(-1, 3), [[72 + e, 84, 72 + (e + 1) % 12] for e in range(12)]])
    c = np.concatenate([ring.reshape(-1, 3), mid[-1:] + along[-1:] * .006]); m = np.concatenate([out.reshape(-1, 3), along[-1:]]); m /= np.linalg.norm(m, axis=1)[:, None]; e = np.cross(c[g[:, 1]] - c[g[:, 0]], c[g[:, 2]] - c[g[:, 0]])
    if (e * m[g[:, 0]]).sum() < 0: g = g[:, ::-1]
    f = np.concatenate([f, g + len(v)]); v = np.concatenate([v, c]); n = np.concatenate([n, m]); claw = np.concatenate([claw, np.ones(85)]); shade = np.concatenate([shade, np.ones(85)])
o = xatlas.ChartOptions(); o.max_cost = 30; o.normal_deviation_weight = .6; o.normal_seam_weight = 0; o.roundness_weight = .01; o.max_iterations = 4; a = xatlas.Atlas(); a.add_mesh(v.astype('f4'), f.astype('u4'), n.astype('f4')); p = xatlas.PackOptions(); p.resolution = 256; p.padding = 3; p.bilinear = True; a.generate(o, p); m, f2, uv = a[0]
print(len(m), 'vertices', len(f2), 'faces', 'charts', a.chart_count, 'atlas', a.width, a.height, 'use', a.utilization)
np.savez_compressed(Path(__file__).with_name('paw.npz'), v=v[m].astype('f4'), n=n[m].astype('f4'), f=f2.astype('u2'), uv=uv.astype('f4'), claw=claw[m].astype('f4'), shade=shade[m].astype('f4'))

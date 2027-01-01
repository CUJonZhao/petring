"""Clean a dog's cut-out and say whether the photo is good enough, before any time goes into a 3D mesh.

Thin things such as leads are trimmed, people and objects are dropped (dog_finder.py says which part is the
dog), and the gap under the belly shows whether the legs can be seen. Needs numpy, scipy and Pillow.
"""
import numpy as np
from PIL import Image, ImageOps
from scipy import ndimage as nd

WORK = 1024             # longest side used for the checks
THIN = .012             # half width of things to trim, as a share of the dog's size
CLEARANCE = .15         # belly height over the dog's height; standing dogs measured .26 or more, a corgi in grass .09
TRUNK_TILT = 36         # degrees; 17 standing dogs measured 2 to 29, sitting ones 43 and more
MESSAGES = {            # code: (stops the run?, English, Chinese)
    'no_dog': (True, 'no animal was found in the photo', '照片里没有找到狗'),
    'too_small': (True, 'the dog is too small in the photo; move closer', '狗在照片里太小，请靠近一些再拍'),
    'legs_hidden': (True, 'the legs cannot be seen: the dog must stand, with no grass or long fur hiding the legs', '看不清腿：请让狗站着，四条腿不要被草、物品或长毛挡住'),
    'not_standing': (True, 'the dog is sitting; it must stand on all four legs', '狗是坐着的，请让它四条腿站直再拍'),
    'not_side_view': (True, 'the dog is seen from the front or back; take the photo from its side', '拍到的是正面或背面，请从侧面拍'),
    'low_detail': (False, 'the dog is small in the photo, so the colours will be soft', '狗在照片里偏小，毛色细节会比较模糊'),
    'cut_off': (False, 'part of the dog is outside the photo; leave some space around it', '狗有一部分在画面外，请在四周留些空间'),
    'covered': (True, 'a person or another animal covers part of the dog', '狗被人或其他动物挡住了一部分，请单独拍它'),
    'object_removed': (False, 'something next to the dog was removed from the cut-out', '已从抠图中去掉狗旁边的人或物品'),
    'lead_removed': (False, 'a lead or another thin thing was trimmed off', '已去掉牵引绳或其他细长物')}


def load_photo(path, longest=2048):
    im = ImageOps.exif_transpose(Image.open(path)).convert('RGB')
    if max(im.size) > longest: im.thumbnail((longest, longest), Image.LANCZOS)
    return im


def disk(r): r = max(1, int(round(r))); y, x = np.ogrid[-r:r + 1, -r:r + 1]; return x * x + y * y <= r * r


def grow(m, r): return nd.distance_transform_edt(~m) <= r if m.any() else m


def opened(m, r): return grow(nd.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1] > r, r)


def parts(m): lab, n = nd.label(m, np.ones((3, 3))); return lab, np.bincount(lab.ravel(), minlength=n + 1)


def straight_leads(mask, scale):
    """Thicker leads: long, even and straight. Measured leads are 12 to 19 times as long as wide; tails reach 8 and bend."""
    lab, size = parts(mask & ~grow(opened(mask, .035 * scale), 2)); out = np.zeros_like(mask)
    for i in np.flatnonzero(size):
        if not i or size[i] < .001 * scale ** 2: continue
        y, x = np.nonzero(lab == i); (_, spread), axes = np.linalg.eigh(np.cov(np.stack([x, y]))); long = np.sqrt(12 * spread); wide = size[i] / long
        along = (x - x.mean()) * axes[0, 1] + (y - y.mean()) * axes[1, 1]; across = (x - x.mean()) * axes[0, 0] + (y - y.mean()) * axes[1, 0]
        cut = np.digitize(along, np.quantile(along, np.arange(.125, 1, .125))); bend = np.std([across[cut == k].mean() for k in range(8) if (cut == k).any()]) / long
        if long > 10 * wide and wide < .04 * scale and bend < .02: out |= lab == i
    return out


def clean(mask, dog=None, others=None):
    """Keep the dog only. dog and others: rough outlines from dog_finder. Returns the new outline and what was taken off."""
    found = []; lab, size = parts(mask)
    if len(size) < 2: return mask, found
    whole = mask; scale = np.sqrt(dog.sum() if dog is not None and dog.any() else size[1:].max())
    if others is not None and others.any():
        cut = grow(others, .01 * scale) & ~(grow(dog, .01 * scale) if dog is not None else False); mask = mask & ~cut
    r = THIN * scale; body = opened(mask, r); loose = mask & ~grow(body, 1.5)
    # Short wisps of fur stay; only long thin strips go.
    lab, size = parts(loose); strips = np.zeros_like(mask)
    for i, box in enumerate(nd.find_objects(lab), 1):
        if box and np.hypot(*(s.stop - s.start for s in box)) > .10 * scale: strips |= lab == i
    strips |= straight_leads(mask & ~strips, scale); left = mask & ~strips; lab, size = parts(left); size[0] = 0
    if not size.any(): return left, found
    main = (np.bincount(lab[dog], minlength=len(size)) * (np.arange(len(size)) > 0) if dog is not None else size).argmax()
    if not main: return np.zeros_like(mask), found
    keep = lab == main; ys, xs = np.nonzero(keep); area = size[main]
    for i in np.flatnonzero(size):
        if i == main or size[i] > .08 * area: continue
        y, x = np.nonzero(lab == i)
        if (dog is None or dog[y, x].mean() > .5) and y.mean() > (ys.min() + ys.max()) / 2 and xs.min() < x.mean() < xs.max(): keep |= lab == i     # a paw cut off by a blade of grass
    if dog is not None:     # something unknown is stuck to the dog
        far = keep & ~grow(dog, .12 * scale)
        if far.sum() > .05 * area:
            lab, size = parts(keep & ~far); size[0] = 0; keep = lab == size.argmax()
    gone = whole & ~keep; lead = (gone & grow(strips, 4)).sum()
    if gone.sum() - lead > .02 * area: found.append('object_removed')
    if lead > .0008 * area: found.append('lead_removed')
    return keep, found


def covered(dog, others):
    """True if somebody stands in front of the dog: on the level of its trunk they are between two parts of it."""
    ys, xs = np.nonzero(dog); trunk = np.flatnonzero(dog.sum(1) > .5 * (np.ptp(xs) + 1)); between = 0
    for y in trunk: x = np.flatnonzero(dog[y]); between += others[y, x[0]:x[-1]].sum()
    return bool(between > .05 * len(ys))


def clearance(mask):
    """Height of the gap under the belly over the dog's height. The gap must have a leg on both sides, so the
    space under the chin does not count."""
    ys, xs = np.nonzero(mask); top, floor = ys.min(), ys.max(); gap = np.array([floor - np.flatnonzero(mask[:, x]).max() if mask[:, x].any() else floor - top for x in range(xs.min(), xs.max() + 1)], float)
    left, right = np.minimum.accumulate(gap), np.minimum.accumulate(gap[::-1])[::-1]; return float((gap - np.maximum(left, right)).max() / max(1, floor - top))


def trunk_tilt(mask):
    """Slope of the trunk in degrees: near level when the dog stands, steep when it sits."""
    body = opened(mask, .10 * np.sqrt(mask.sum())); lab, size = parts(body); size[0] = 0
    if not size.any(): return 0.
    y, x = np.nonzero(lab == size.argmax()); axis = np.linalg.eigh(np.cov(np.stack([x, y])))[1][:, 1]; return float(np.degrees(np.arctan2(abs(axis[1]), abs(axis[0]))))


def check(mask, photo_scale=1.):
    """Problems with a clean outline that still sits in the whole photo. photo_scale: photo pixels per mask pixel."""
    if mask.mean() < .005: return ['no_dog'], {}
    ys, xs = np.nonzero(mask); h, w = np.ptp(ys) + 1, np.ptp(xs) + 1; long = max(h, w) * photo_scale
    facts = {'size_px': int(long), 'width_over_height': round(float(w / h), 2), 'clearance': round(clearance(mask), 2), 'trunk_tilt': round(trunk_tilt(mask))}; out = []
    if long < 300: out.append('too_small')
    elif long < 500: out.append('low_detail')
    if w / h < .75: out.append('not_side_view')
    elif facts['trunk_tilt'] > TRUNK_TILT: out.append('not_standing')
    elif facts['clearance'] < CLEARANCE: out.append('legs_hidden')
    if max(mask[0].sum(), mask[-1].sum(), mask[:, 0].sum(), mask[:, -1].sum()) > .01 * max(h, w): out.append('cut_off')
    return out, facts


def shrink(m, small): return np.asarray(Image.fromarray(np.uint8(m) * 255).resize(small, Image.BILINEAR)) > 127


def prepare(photo, soft, dog=None, others=None, size=1024):
    """photo: PIL image; soft: the background remover's mask as an image; dog, others: rough outlines. Returns the square cut-out on black, problem codes and facts."""
    k = min(1, WORK / max(photo.size)); small = (max(1, round(photo.width * k)), max(1, round(photo.height * k))); soft = soft.convert('L')
    mask = np.asarray(soft.resize(small, Image.BILINEAR)) > 127; rough = None if dog is None else shrink(dog, small); rest = None if others is None else shrink(others, small)
    dog, found = clean(mask, rough, rest); codes, facts = check(dog, 1 / k); codes = codes + found
    if rough is not None and rest is not None and covered(rough, rest): codes = ['covered'] + codes
    if 'no_dog' in codes: return None, codes, facts
    # Use the remover's soft edge, but only close to the clean outline.
    near = np.asarray(Image.fromarray(np.uint8(grow(dog, 2)) * 255).resize(photo.size, Image.BILINEAR)) / 255; alpha = np.asarray(soft.resize(photo.size, Image.BILINEAR)) / 255 * near
    ys, xs = np.nonzero(alpha > .5); side = max(np.ptp(ys), np.ptp(xs)) + 1; cy, cx = (ys.min() + ys.max()) / 2, (xs.min() + xs.max()) / 2; x0, y0 = int(round(cx - side / 2)), int(round(cy - side / 2))
    cut = Image.fromarray(np.uint8(np.asarray(photo) * alpha[..., None] + .5)).crop((x0, y0, x0 + side, y0 + side)); return cut.resize((size, size), Image.LANCZOS), codes, facts


def stops(codes): return [c for c in codes if MESSAGES[c][0]]

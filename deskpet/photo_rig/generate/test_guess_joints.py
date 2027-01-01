"""Checks for guess_joints.py on made-up dogs of different builds, as clouds of surface points. Needs numpy and scipy.

  python test_guess_joints.py
"""
import unittest
import numpy as np
import guess_joints as G

BUILDS = {'dane': (.62, .46, .11, .030), 'dachshund': (.72, .16, .095, .032), 'terrier': (.50, .30, .10, .030)}     # trunk length, leg length, trunk radius, leg radius


def tube(a, b, r, n, rng):
    a, b = np.array(a, float), np.array(b, float); d = (b - a) / np.linalg.norm(b - a); u = np.cross(d, (1, 0, 0) if abs(d[0]) < .9 else (0, 1, 0)); u /= np.linalg.norm(u); v = np.cross(d, u); t, w = rng.random(n), rng.random(n) * 2 * np.pi
    side = a + (b - a) * t[:, None] + r * (np.cos(w)[:, None] * u + np.sin(w)[:, None] * v); ball = rng.normal(size=(n // 3, 3)); ball *= r / np.linalg.norm(ball, axis=1)[:, None]; return np.vstack([side, ball + a, ball + b])


def dog(length, leg, radius, legr, tail, stretch=0.):
    rng = np.random.default_rng(1); h = leg + radius * .7; f, b = length / 2, -length / 2; P = [tube((0, h, f - radius), (0, h, b + radius), radius, 60000, rng)]
    neck, poll, nose = (0, h + .5 * radius, f - .8 * radius), (0, h + 1.9 * radius, f + .05), (0, h + 1.7 * radius, f + .24); P += [tube(neck, poll, .055, 9000, rng), tube(poll, nose, .045, 9000, rng)]; paws = {}
    for t, x, z in (('fl', 1, f - .09), ('fr', -1, f - .09), ('hl', 1, b + .09), ('hr', -1, b + .09)):
        x *= radius * .65; back = stretch if t == 'hr' else 0; paws[t] = (x, z - back); P += [tube((x, h - .3 * radius, z), (x, legr, z - back), legr, 12000, rng), tube((x, legr, z - back), (x, legr, z - back + .05), legr, 4000, rng)]
    tip = {'up': (0, h + radius + .20, b - .12), 'down': (0, h - .8 * radius - .3 * leg, b - .03)}[tail]; P.append(tube((0, h + .6 * radius, b + .02), tip, .018, 6000, rng)); return np.vstack(P), paws, np.array(nose), np.array(tip), h


class GuessTest(unittest.TestCase):
    def check(self, j, paws, nose, h, leg, length):
        for t, (x, z) in paws.items():
            a, m, top = (np.array(j[f'{t}_{p}']) for p in ('ankle', 'mid', 'top')); self.assertAlmostEqual(a[0], x, delta=.03); self.assertLess(abs(a[2] - z), .07); self.assertTrue(0 < a[1] < m[1] < top[1] < h + .1, t); self.assertGreater(x * top[0], 0)
        self.assertLess(np.linalg.norm(np.array(j['nose']) - nose), .07); self.assertGreater(j['neck_base'][2], .2 * length); self.assertLess(j['hips'][2], -.15 * length); self.assertLess(j['tail_base'][2], j['hips'][2])

    def test_builds(self):
        for name, b in BUILDS.items():
            for tail in ('up', 'down'):
                with self.subTest(name + ' ' + tail):
                    p, paws, nose, tip, h = dog(*b, tail); j, sure = G.guess(p); self.assertTrue(sure); self.check(j, paws, nose, h, b[1], b[0])
                    if tail == 'up': self.assertLess(np.linalg.norm(np.array(j['tail_tip']) - tip), .06)
                    else: self.assertLess(j['tail_tip'][1], j['tail_base'][1])

    def test_tail_on_the_floor_is_not_a_leg(self):
        b = BUILDS['dane']; self.assertFalse(G.Shape(dog(*b, 'up', stretch=.12)[0]).three_legs()); self.assertTrue(G.Shape(dog(*b, 'up', stretch=.26)[0]).three_legs())

    def test_one_hind_leg_stretched_back(self): b = BUILDS['dane']; p, paws, nose, _, h = dog(*b, 'up', stretch=.14); j, _ = G.guess(p); self.check(j, paws, nose, h, b[1], b[0])

    def test_turned_dog(self):
        p, *_ = dog(*BUILDS['terrier'], 'up'); flip = np.array([-1, 1, -1]); a, b = G.guess(p)[0], G.guess(p * flip, turned=True)[0]
        for n in a: np.testing.assert_allclose(a[n], np.array(b[n]) * flip, atol=1e-3)

    def test_joined_paws_still_give_every_joint(self):
        p, *_ = dog(*BUILDS['terrier'], 'down'); rng = np.random.default_rng(2); k = BUILDS['terrier']; z = k[0] / 2 - .09; web = np.stack([rng.uniform(-.065, .065, 30000), rng.uniform(0, .2, 30000), rng.normal(z, .01, 30000)], 1)
        j, sure = G.guess(np.vstack([p, web])); self.assertFalse(sure); self.assertEqual(len(j), 19); self.assertTrue(np.isfinite(np.array(list(j.values()))).all())


if __name__ == '__main__': unittest.main()

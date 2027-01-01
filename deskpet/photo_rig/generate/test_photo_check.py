"""Checks for photo_check.py and the choices in dog_finder.py, on drawn dogs. No model and no GPU needed.

  python test_photo_check.py
"""
import unittest
import numpy as np
from PIL import Image, ImageDraw
import dog_finder as F, photo_check as C

SIZE = (1000, 800)


def draw(*shapes):
    im = Image.new('L', SIZE); d = ImageDraw.Draw(im)
    for kind, xy, *w in shapes: d.line(xy, 255, *w) if kind == 'line' else getattr(d, kind)(xy, 255)
    return np.asarray(im) > 0


BODY = [('ellipse', (250, 250, 700, 430)), ('ellipse', (650, 150, 820, 290)), ('polygon', (620, 300, 700, 220, 760, 280, 680, 380))]
LEGS = [('rectangle', (x, 360, x + 40, 620)) for x in (290, 350, 590, 640)]; TAIL = [('line', (270, 320, 200, 200), 22)]
DOG = BODY + LEGS + TAIL


def prepare(mask, dog=None, others=None): return C.prepare(Image.new('RGB', SIZE, (200, 150, 100)), Image.fromarray(np.uint8(mask) * 255), dog, others)


class PhotoTest(unittest.TestCase):
    def codes(self, *a): return prepare(*a)[1]

    def test_good_photo(self):
        cut, codes, facts = prepare(draw(*DOG)); self.assertEqual(codes, []); self.assertEqual(cut.size, (1024, 1024)); self.assertGreater(facts['clearance'], .25)
        a = np.asarray(cut).max(2) > 9; self.assertTrue(a.any(1)[450:600].all()); self.assertTrue(a[:, :6].any() and a[:, -6:].any())     # fills the frame

    def test_photos_to_take_again(self):
        sitting = BODY[1:] + [('polygon', (400, 620, 480, 330, 660, 260, 700, 620))]; grass = DOG + [('rectangle', (200, 420, 800, 620))]; front = [('ellipse', (400, 150, 600, 350)), ('rectangle', (410, 300, 590, 560)), ('rectangle', (410, 500, 460, 700)), ('rectangle', (540, 500, 590, 700))]
        for name, shapes, want in (('sitting', sitting, 'not_standing'), ('grass', grass, 'legs_hidden'), ('front', front, 'not_side_view')):
            with self.subTest(name): codes = self.codes(draw(*shapes)); self.assertIn(want, codes); self.assertTrue(C.stops(codes))
        tiny = np.zeros(SIZE[::-1], bool); tiny[300:460, 300:500] = draw(*DOG)[::4, ::4][:160, 50:250]; self.assertIn('too_small', self.codes(tiny)); self.assertEqual(self.codes(np.zeros(SIZE[::-1], bool)), ['no_dog'])

    def test_cut_off_is_only_a_warning(self):
        m = np.roll(draw(*DOG), 205, 0); m[:150] = False; codes = self.codes(m); self.assertIn('cut_off', codes); self.assertFalse(C.stops(codes))

    def test_lead_is_trimmed_and_the_tail_stays(self):
        plain = draw(*DOG); mask = draw(*DOG, ('line', (720, 180, 720, 0), 7)); _, codes, _ = prepare(mask); self.assertEqual(codes, ['lead_removed'])
        clean, _ = C.clean(mask); self.assertFalse(clean[:120].any()); self.assertGreater((clean & plain).sum() / plain.sum(), .99)

    def test_thick_lead_goes_and_long_tail_stays(self):
        for name, tail in (('curved', ('arc', (110, 130, 370, 340), 60, 200)), ('short', TAIL[0])):
            with self.subTest(name):
                im = Image.new('L', SIZE); d = ImageDraw.Draw(im); im.paste(255, mask=Image.fromarray(draw(*BODY, *LEGS, *(TAIL if name == 'short' else []))))
                if name == 'curved': d.arc(tail[1], tail[2], tail[3], 255, 20)
                plain = np.asarray(im) > 0; mask = plain | draw(('line', (690, 240, 560, 20), 14)); clean, found = C.clean(mask); self.assertEqual(found, ['lead_removed'])
                self.assertFalse(clean[:90].any()); self.assertGreater((clean & plain).sum() / plain.sum(), .985)

    def test_bigger_object_is_not_taken_for_the_dog(self):
        dog = draw(*DOG); prize = [('rectangle', (10, 40, 180, 780)), ('rectangle', (180, 20, 600, 130)), ('line', (600, 100, 740, 190), 8)]; mask = draw(*DOG, *prize); rough = np.roll(dog, 6, 1)
        clean, found = C.clean(mask, rough); self.assertIn('object_removed', found); self.assertGreater((clean & dog).sum() / (clean | dog).sum(), .97)

    def test_person_behind_goes_and_person_in_front_stops(self):
        dog = draw(*DOG); behind = draw(('rectangle', (830, 0, 950, 700)), ('line', (840, 250, 800, 230), 30)) & ~dog; codes = self.codes(dog | behind, dog, behind); self.assertIn('object_removed', codes); self.assertFalse(C.stops(codes))
        front = draw(('rectangle', (430, 0, 560, 700))); self.assertIn('covered', self.codes(dog | front, dog & ~front, front))

    def test_choose(self):
        def t(label, score, box): m = np.zeros((100, 100), bool); m[box[1]:box[3], box[0]:box[2]] = True; return {'label': label, 'score': score, 'box': box, 'mask': m}
        dog, person, same, small = t(F.DOG, .9, (10, 10, 60, 50)), t(F.PERSON, .95, (50, 0, 99, 99)), t(21, .6, (12, 10, 60, 50)), t(F.DOG, .9, (70, 70, 80, 80)); main, others = F.choose([person, small, same, dog])
        self.assertIs(main, dog); self.assertEqual([id(o) for o in others], [id(person), id(small)]); self.assertEqual(F.choose([person]), (None, [])); self.assertEqual(F.around((10, 10, 60, 50), (64, 100)), (2, 2, 64, 58))


if __name__ == '__main__': unittest.main()

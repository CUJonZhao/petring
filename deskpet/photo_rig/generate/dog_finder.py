"""Find the dog, and the people and other animals around it, with torchvision's Mask R-CNN (trained on COCO).

Runs on the processor, so it does not compete with the 3D model for GPU memory.
"""
from pathlib import Path
import numpy as np

WEIGHTS = 'https://download.pytorch.org/models/maskrcnn_resnet50_fpn_v2_coco-73cbd019.pth'     # 177 MB; the name carries the start of its SHA-256
PERSON, CAT, DOG = 1, 17, 18
ANIMALS = range(16, 26)     # bird to giraffe: an unusual dog is sometimes taken for a bear or a sheep


def weights_path(home): return Path(home) / 'models' / WEIGHTS.rsplit('/', 1)[1]


class Finder:
    def __init__(self, path):
        import torch
        from torchvision.models.detection import maskrcnn_resnet50_fpn_v2
        self.torch = torch; self.model = maskrcnn_resnet50_fpn_v2(weights=None, weights_backbone=None, num_classes=91, box_score_thresh=.4, box_detections_per_img=20)
        self.model.load_state_dict(torch.load(path, map_location='cpu', weights_only=True)); self.model.eval()

    def __call__(self, photo):
        """[{label, score, box, mask}] for everything seen with some certainty, in photo pixels."""
        x = self.torch.from_numpy(np.asarray(photo).copy()).permute(2, 0, 1).float() / 255
        with self.torch.inference_mode(): r = self.model([x])[0]
        return [{'label': int(l), 'score': float(s), 'box': [float(v) for v in b], 'mask': m[0].numpy() > .5} for l, s, b, m in zip(r['labels'], r['scores'], r['boxes'], r['masks'])]


def choose(things):
    """The main dog, and the people and animals that are not it. The dog is the biggest one that is clearly seen."""
    size = lambda t: t['mask'].sum()
    dogs = [t for t in things if t['label'] == DOG and t['score'] > .5] or [t for t in things if t['label'] in ANIMALS and t['score'] > .6]
    if not dogs: return None, []
    dog = max(dogs, key=lambda t: size(t) * t['score']); others = []
    for t in things:
        if t is dog or t['label'] not in (PERSON, *ANIMALS): continue
        both = (t['mask'] & dog['mask']).sum()
        if t['label'] != PERSON and both > .6 * min(size(t), size(dog)): continue      # the same dog seen twice
        if t['score'] > .5: others.append(t)
    return dog, others


def around(box, size, margin=.15):
    """The dog's box with some room, in whole pixels inside the photo."""
    x0, y0, x1, y1 = box; m = margin * max(x1 - x0, y1 - y0); w, h = size
    return max(0, int(x0 - m)), max(0, int(y0 - m)), min(w, int(x1 + m) + 1), min(h, int(y1 + m) + 1)

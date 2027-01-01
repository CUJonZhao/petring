"""Offline checks for the generator scripts: workflow wiring, downloads and the local API client. No GPU needed.

  python test_make_dog.py
"""
import contextlib, hashlib, http.server, io, json, re, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock
from PIL import Image, ImageDraw
import make_dog as M, setup_generator as S

DATA = bytes(range(256)) * 9000


def drawing(standing=True):
    """A white dog on black: also the mask that the fake background remover returns."""
    im = Image.new('L', (900, 700)); d = ImageDraw.Draw(im); d.rectangle((200, 200, 700, 380), 255); d.rectangle((620, 100, 800, 240), 255)
    for x in (210, 280, 600, 650): d.rectangle((x, 300, x + 45, 600), 255)
    if not standing: d.rectangle((20, 250, 700, 600), 255)
    return im


def png(im): b = io.BytesIO(); im.save(b, 'PNG'); return b.getvalue()


class Handler(http.server.BaseHTTPRequestHandler):
    cut = 0; fail = False; prompts = []; mask = b''
    def log_message(self, *a): pass
    def reply(self, body, code=200, **headers):
        self.send_response(code); self.send_header('Content-Length', str(headers.pop('length', len(body))))
        for k, v in headers.items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        cls = type(self)
        if self.path == '/model':
            start = int((self.headers.get('Range') or 'bytes=0-')[6:-1]); rest = DATA[start:]
            if cls.cut: cls.cut -= 1; self.close_connection = True; return self.reply(rest[:len(rest) // 2], 206 if start else 200, length=len(rest))
            return self.reply(rest, 206 if start else 200)
        if self.path.startswith('/history'):
            if cls.fail: return self.reply(json.dumps({'p': {'status': {'completed': False, 'status_str': 'error', 'messages': [['execution_error', {'node_type': 'KSampler', 'exception_message': 'out of memory'}]]}, 'outputs': {}}}).encode())
            return self.reply(json.dumps({'p': {'status': {'completed': True, 'status_str': 'success', 'messages': []}, 'outputs': {'900': {'3d': [{'filename': 'm.glb', 'subfolder': 'dog', 'type': 'output'}]}} if '900' in cls.prompts[-1] else {'902': {'images': [{'filename': 'c.png', 'subfolder': 'dog', 'type': 'output'}]}}}}).encode())
        self.reply(b'glTF' if 'm.glb' in self.path else cls.mask if 'c.png' in self.path else b'{}')
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        if self.path == '/upload/image': return self.reply(json.dumps({'name': 'up.jpg'}).encode())
        type(self).prompts.append(json.loads(body)['prompt']); self.reply(b'{"prompt_id": "p"}')


class GeneratorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name); Handler.cut = 0; Handler.fail = False; Handler.prompts = []; Handler.mask = png(drawing())
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler); self.port = self.server.server_port; threading.Thread(target=self.server.serve_forever, daemon=True).start()
    def tearDown(self): self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def test_workflow_links_exist(self):
        graph = M.build_graph('a.jpg', 7, 1536, 90000); first = M.mask_graph('a.jpg')
        for g in (graph, first):
            for n in g.values():
                for v in n['inputs'].values():
                    if isinstance(v, list): self.assertIn(v[0], g)
        self.assertEqual({graph[n]['inputs']['seed'] for n in M.SAMPLERS}, {7}); self.assertEqual(graph['94']['inputs']['target_resolution'], 1536)
        names = {u.rsplit('/', 1)[1] for _, u, _ in S.MODELS}     # setup fetches exactly what the workflow loads
        self.assertEqual({v for g in (graph, first) for n in g.values() for v in n['inputs'].values() if isinstance(v, str) and v.endswith('.safetensors')}, names)

    def test_download_resumes(self):
        Handler.cut = 2; target = self.dir / 'm.bin'
        with mock.patch.object(S.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()): S.download(f'http://127.0.0.1:{self.port}/model', target)
        self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), hashlib.sha256(DATA).digest()); self.assertFalse(list(self.dir.glob('*.part')))

    def test_damaged_model_is_not_kept(self):
        with mock.patch.object(S, 'expected_sha256', return_value='0' * 64), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            S.download(f'http://127.0.0.1:{self.port}/model?huggingface.co'.replace('/model?', '/model#'), self.dir / 'm.bin')
        self.assertFalse(list(self.dir.iterdir()))

    def test_pytorch_download_is_checked_by_its_name(self):
        good = hashlib.sha256(DATA).hexdigest()[:8]; url = f'http://127.0.0.1:{self.port}/model'
        for name, ok in ((good, True), ('00000000', False)):
            with self.subTest(name), mock.patch.object(S.re, 'search', lambda p, u, n=name: re.match('.*-([0-9a-f]{8})', 'x-' + n)), contextlib.redirect_stdout(io.StringIO()):
                if ok: S.download(url, self.dir / name)
                else:
                    with self.assertRaises(SystemExit): S.download(url, self.dir / name)
                self.assertEqual((self.dir / name).exists(), ok)

    def run_photos(self, *more):
        photo = self.dir / 'my dog.jpg'; Image.new('RGB', (900, 700), (90, 120, 60)).save(photo)
        with mock.patch.object(sys, 'argv', ['make_dog.py', str(photo), '--seeds', '2', '--home', str(self.dir), '--port', str(self.port), *more]), contextlib.redirect_stdout(io.StringIO()): M.main()

    def test_photo_to_files(self):
        self.run_photos(); out = self.dir / 'results' / 'my_dog'
        self.assertEqual({p.name for p in out.iterdir()}, {'photo.jpg', 'cutout.png', 'seed1.glb', 'seed2.glb', 'report.json'}); self.assertEqual((out / 'seed2.glb').read_bytes(), b'glTF')
        report = json.loads((out / 'report.json').read_text()); self.assertIsNone(report['best']); self.assertIn('PaintError', report['runs'][0]['paint_error'])     # a fake mesh is kept, not painted
        self.assertEqual([g['3']['inputs']['seed'] for g in Handler.prompts if '3' in g], [1, 2]); self.assertEqual(Handler.prompts[0]['122']['inputs']['image'], 'up.jpg')

    def test_bad_photo_is_refused_before_the_mesh(self):
        Handler.mask = png(drawing(standing=False)); self.run_photos(); out = self.dir / 'results' / 'my_dog'; report = json.loads((out / 'report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['photo_check']['codes'], ['legs_hidden']); self.assertEqual(report['runs'], []); self.assertFalse(list(out.glob('*.glb'))); self.assertEqual(len(Handler.prompts), 1)
        self.run_photos('--force'); self.assertTrue((out / 'seed1.glb').is_file())

    def test_check_only_leaves_results_alone(self):
        self.run_photos('--check-only'); self.assertTrue((self.dir / 'checks' / 'my_dog' / 'cutout.png').is_file()); self.assertFalse((self.dir / 'results').exists())

    def test_best_version_has_separate_legs(self):
        runs = [{'file': 'a', 'legs_ok': False, 'match': .99}, {'file': 'b', 'legs_ok': True, 'match': .90}, {'file': 'c', 'legs_ok': True, 'match': .95}, {'error': 'x'}]
        self.assertEqual(M.best(runs)['file'], 'c'); self.assertIsNone(M.best(runs[:1]))

    def test_failure_is_reported(self):
        Handler.fail = True
        with self.assertRaises(SystemExit): self.run_photos()
        self.assertIn('out of memory', (self.dir / 'results' / 'my_dog' / 'report.json').read_text())


if __name__ == '__main__': unittest.main()

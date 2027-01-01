"""Offline checks for the generator scripts: workflow wiring, downloads and the local API client. No GPU needed.

  python test_make_dog.py
"""
import contextlib, hashlib, http.server, io, json, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock
import make_dog as M, setup_generator as S

DATA = bytes(range(256)) * 9000


class Handler(http.server.BaseHTTPRequestHandler):
    cut = 0; fail = False; prompts = []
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
            return self.reply(json.dumps({'p': {'status': {'completed': True, 'status_str': 'success', 'messages': []}, 'outputs': {'900': {'3d': [{'filename': 'm.glb', 'subfolder': 'dog', 'type': 'output'}]}, '302': {'images': [{'filename': 'c.png', 'subfolder': 'dog', 'type': 'output'}]}}}}).encode())
        self.reply(b'glTF' if 'm.glb' in self.path else b'PNG' if 'c.png' in self.path else b'{}')
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        if self.path == '/upload/image': return self.reply(json.dumps({'name': 'up.jpg'}).encode())
        type(self).prompts.append(json.loads(body)['prompt']); self.reply(b'{"prompt_id": "p"}')


class GeneratorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.dir = Path(self.tmp.name); Handler.cut = 0; Handler.fail = False; Handler.prompts = []
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler); self.port = self.server.server_port; threading.Thread(target=self.server.serve_forever, daemon=True).start()
    def tearDown(self): self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def test_workflow_links_exist(self):
        graph = M.build_graph('a.jpg', 7, 1536, 90000)
        for n in graph.values():
            for v in n['inputs'].values():
                if isinstance(v, list): self.assertIn(v[0], graph)
        self.assertEqual({graph[n]['inputs']['seed'] for n in M.SAMPLERS}, {7}); self.assertEqual(graph['94']['inputs']['target_resolution'], 1536)
        names = {u.rsplit('/', 1)[1] for _, u, _ in S.MODELS}     # setup fetches exactly what the workflow loads
        self.assertEqual({v for n in graph.values() for v in n['inputs'].values() if isinstance(v, str) and v.endswith('.safetensors')}, names)

    def test_download_resumes(self):
        Handler.cut = 2; target = self.dir / 'm.bin'
        with mock.patch.object(S.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()): S.download(f'http://127.0.0.1:{self.port}/model', target)
        self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), hashlib.sha256(DATA).digest()); self.assertFalse(list(self.dir.glob('*.part')))

    def test_damaged_model_is_not_kept(self):
        with mock.patch.object(S, 'expected_sha256', return_value='0' * 64), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            S.download(f'http://127.0.0.1:{self.port}/model?huggingface.co'.replace('/model?', '/model#'), self.dir / 'm.bin')
        self.assertFalse(list(self.dir.iterdir()))

    def run_photos(self):
        photo = self.dir / 'my dog.jpg'; photo.write_bytes(b'x')
        with mock.patch.object(sys, 'argv', ['make_dog.py', str(photo), '--seeds', '2', '--home', str(self.dir), '--port', str(self.port)]), contextlib.redirect_stdout(io.StringIO()): M.main()

    def test_photo_to_files(self):
        self.run_photos(); out = self.dir / 'results' / 'my_dog'
        self.assertEqual({p.name for p in out.iterdir()}, {'photo.jpg', 'cutout.png', 'seed1.glb', 'seed2.glb', 'report.json'}); self.assertEqual((out / 'seed2.glb').read_bytes(), b'glTF')
        report = json.loads((out / 'report.json').read_text()); self.assertIsNone(report['best']); self.assertIn('PaintError', report['runs'][0]['paint_error'])     # a fake mesh is kept, not painted
        self.assertEqual([g['3']['inputs']['seed'] for g in Handler.prompts], [1, 2]); self.assertEqual(Handler.prompts[0]['122']['inputs']['image'], 'up.jpg')

    def test_best_version_has_separate_legs(self):
        runs = [{'file': 'a', 'legs_ok': False, 'match': .99}, {'file': 'b', 'legs_ok': True, 'match': .90}, {'file': 'c', 'legs_ok': True, 'match': .95}, {'error': 'x'}]
        self.assertEqual(M.best(runs)['file'], 'c'); self.assertIsNone(M.best(runs[:1]))

    def test_failure_is_reported(self):
        Handler.fail = True
        with self.assertRaises(SystemExit): self.run_photos()
        self.assertIn('out of memory', (self.dir / 'results' / 'my_dog' / 'report.json').read_text())


if __name__ == '__main__': unittest.main()

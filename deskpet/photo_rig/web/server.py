"""The dog site, for this computer only: photo in, walking 3D dog out.

  python server.py [--home D:\\ComfyUI\\dog3d] [--port 8200]

Each dog has a folder in <home>/dogs with dog.json as its state, so work goes on after a restart. One thread
uses the GPU (checking photos goes before making meshes), another puts in skeletons with Blender's bpy.
"""
import argparse, asyncio, io, itertools, json, os, queue, re, secrets, shutil, subprocess, sys, threading, time, traceback, urllib.parse, webbrowser
from pathlib import Path
from aiohttp import web

HERE = Path(__file__).resolve().parent; RIG = HERE.parent
sys.path.insert(0, str(RIG / 'generate'))
import make_dog as M, photo_check as C

MAX_PHOTO = 30 << 20; TRIES = 4; GOOD_MATCH = .90
FILES = {'photo.jpg': 'image/jpeg', 'cutout.png': 'image/png', 'dog.glb': 'model/gltf-binary', 'walk.glb': 'model/gltf-binary'}
JOINTS = ['nose', 'poll', 'neck_base', 'hips', 'tail_base', 'tail_mid', 'tail_tip'] + [f'{t}_{p}' for t in ('fl', 'fr', 'hl', 'hr') for p in ('top', 'mid', 'ankle')]
BUSY = ('checking', 'waiting', 'making', 'rigging')
RIG_ADVICE = (('swapped', '左右或前后的腿标反了，请检查关节'), ('not in order', '有一条腿的关节上下顺序不对'), ('not level', '脖子根和尾巴根的位置不对'), ('no length', '有两个关节重叠在一起'), ('no weight', '有关节在身体外面'))

LEAKY = '这一版模型有破洞，走路时身体可能会裂开。建议点“重新生成一版”'      # no inside, so nearly every joint counts as outside


class Dog:
    """State of one dog; every change is written to disk at once."""
    def __init__(self, folder, data=None):
        self.folder = folder; self.lock = threading.RLock(); self.data = data or json.loads((folder / 'dog.json').read_text(encoding='utf-8'))
    def __getitem__(self, k): return self.data.get(k)
    def set(self, **change):
        with self.lock:
            self.data.update(change, changed=time.time()); part = self.folder / 'dog.json.part'
            if not self.folder.is_dir(): return      # deleted meanwhile
            part.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding='utf-8'); os.replace(part, self.folder / 'dog.json')


class Site:
    def __init__(self, home, comfy_port=8190, rig_python=None):
        self.home = Path(home); self.root = self.home / 'dogs'; self.root.mkdir(parents=True, exist_ok=True); self.comfy = M.Comfy(f'http://127.0.0.1:{comfy_port}'); self.comfy_port = comfy_port; self.comfy_server = None
        self.rig_python = rig_python or self.home / 'rig' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python'); self.finder = None; self.gpu, self.cpu = queue.PriorityQueue(), queue.PriorityQueue(); self.order = itertools.count(); self.dogs = {}
        for f in sorted(self.root.iterdir()):
            if (f / 'dog.json').is_file():
                try: self.dogs[f.name] = Dog(f)
                except ValueError: M.say(f'skipping damaged folder {f.name}')
        for d in sorted(self.dogs.values(), key=lambda d: d['created']):      # go on where the last run stopped
            if d['status'] == 'checking': self.check(d)
            elif d['status'] in ('waiting', 'making'): self.make(d, d['tries'] or TRIES)
            elif d['status'] == 'rigging': self.rig(d)

    # ---- queues
    def check(self, d): d.set(status='checking', problem=None); self.gpu.put((0, next(self.order), d, self.do_check))
    def make(self, d, tries=TRIES): d.set(status='waiting', tries=tries, problem=None); self.gpu.put((1, next(self.order), d, self.do_make))
    def rig(self, d): d.set(status='rigging', problem=None); self.cpu.put((0, next(self.order), d, self.do_rig))
    def start(self):
        for q, first in ((self.gpu, self.warm_up), (self.cpu, None)): threading.Thread(target=self.work, args=(q, first), daemon=True).start()

    def work(self, q, first):
        if first:
            try: first()
            except (Exception, SystemExit) as e: M.say(f'warm-up failed: {e}')
        while True:
            *_, d, step = q.get()
            if d.folder.name not in self.dogs: continue
            try: step(d)
            except (Exception, SystemExit) as e: traceback.print_exc(); d.set(status='failed', problem='出了意外，请再试一次', detail=f'{type(e).__name__}: {e}')

    def warm_up(self):
        from dog_finder import Finder, weights_path
        if weights_path(self.home).is_file(): self.finder = Finder(weights_path(self.home))
        else: M.say('the dog finder is not installed: run setup_generator.bat')
        self.need_comfy()

    def need_comfy(self):
        if not self.comfy.up(): M.say('starting ComfyUI'); self.comfy_server = M.start_and_wait(self.comfy, self.home, self.comfy_port); M.say('ready')

    def close(self): M.stop(self.comfy_server)

    # ---- steps
    def do_check(self, d):
        self.need_comfy(); verdict = M.cut_out(self.comfy, d.folder / 'photo.jpg', d.folder, self.finder)
        if verdict['ok']: d.set(check=verdict); self.make(d)
        else: d.set(check=verdict, status='refused')

    def do_make(self, d):
        """One version at a time, so that other people's photos are checked in between."""
        runs = d['runs'] or []; d.set(status='making', version=len(runs) + 1, began=time.time()); self.need_comfy()
        image = self.comfy.upload((d.folder / 'cutout.png').read_bytes(), f'dog_{secrets.token_hex(4)}.png'); run = M.one_version(self.comfy, image, d.folder, len(runs) + 1); runs = runs + [run]; d.set(runs=runs)
        M.say(f"{d.folder.name}: version {run['seed']}: {run}"); more = len(runs) < d['tries']; good = [r for r in runs if r.get('legs_ok') and r.get('match', 0) >= GOOD_MATCH]
        if more and (not good or d['again']): return self.make(d, d['tries'])
        pick = run if d['again'] and run.get('legs_ok') else M.best(runs)
        if not pick:
            broken = all('error' in r for r in runs)
            return d.set(status='failed', again=False, problem='生成程序没能运行，请稍后再试' if broken else '试了几次，腿都粘在一起或少了一条。请换一张四条腿都看得清、分得开的照片', detail=runs[-1].get('error'))
        shutil.copyfile(d.folder / pick.get('painted_file', pick['file']), d.folder / 'own.glb'); d.set(paws=self.better_paws(d.folder)); (d.folder / 'joints.json').unlink(missing_ok=True); d.set(chosen=pick['seed'], side=pick.get('side', 'right'), turned=False, again=False); self.rig(d)

    def better_paws(self, folder):
        """Writes dog.glb. Paws that came out as stumps, as they do in grass, are replaced."""
        import fix_paws
        try:
            if fix_paws.stumps(folder / 'own.glb') and fix_paws.fix(folder / 'own.glb', folder / 'dog.glb'): return True
        except Exception: traceback.print_exc()
        shutil.copyfile(folder / 'own.glb', folder / 'dog.glb'); return False

    def guess(self, d, turned=False):
        from guess_joints import guess_file
        joints, sure = guess_file(d.folder / 'dog.glb', turned); return joints, sure

    def do_paws(self, d):
        """Put sculpted paws on, or the generated ones back. The joints stay where they are."""
        import fix_paws; own, dog = d.folder / 'own.glb', d.folder / 'dog.glb'
        if d['paws']: shutil.copyfile(own, dog); d.set(paws=False)
        else:
            if not own.is_file(): shutil.copyfile(dog, own)
            part = d.folder / 'dog.part.glb'
            if not fix_paws.fix(own, part): return d.set(status='done', problem='四只脚连在一起，没法换爪子')
            os.replace(part, dog); d.set(paws=True)
        self.rig(d)

    def do_rig(self, d):
        file = d.folder / 'joints.json'
        if not file.is_file(): joints, sure = self.guess(d, d['turned']); save_joints(file, joints); d.set(by_hand=False, sure=sure)
        part = d.folder / 'walk.part.glb'; r = subprocess.run([str(self.rig_python), str(RIG / 'fit_dog_rig.py'), str(d.folder / 'dog.glb'), str(file), str(part)], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=600); said = r.stdout + r.stderr
        if r.returncode or not part.is_file():
            error = next((l.split('error: ', 1)[1] for l in said.splitlines() if '[rig] error: ' in l), said[-400:]); M.say(f'{d.folder.name}: {error}')
            return d.set(status='failed' if not d['walk'] else 'done', problem='装骨骼没有成功：' + next((zh for en, zh in RIG_ADVICE if en in error), '请调整关节后再试'), detail=error, fix_joints=True)
        report = json.loads((d.folder / 'walk.part.report.json').read_text(encoding='utf-8')); os.replace(part, d.folder / 'walk.glb'); d.set(status='done', walk=report['walk'], warnings=report['warnings'], fix_joints=False, problem=LEAKY if any(w.startswith('joints outside') and w.count(',') >= 9 for w in report['warnings']) else None)

    # ---- what the page sees
    def view(self, d):
        ahead = sum(1 for x in self.dogs.values() if x is not d and x['status'] in ('waiting', 'making') and (x['status'] == 'making' or x['queued'] < d['queued'])) if d['status'] == 'waiting' else 0
        keep = {k: d[k] for k in ('name', 'status', 'check', 'problem', 'created', 'version', 'walk', 'by_hand', 'fix_joints', 'turned', 'side', 'paws')}; began = d['began'] if d['status'] == 'making' else None
        return {'id': d.folder.name, **keep, 'busy': d['status'] in BUSY, 'ahead': ahead, 'elapsed': round(time.time() - began) if began else None, 'stamp': d['changed'], 'files': [f for f in FILES if (d.folder / f).is_file()], 'versions': sum('file' in r for r in d['runs'] or [])}


def save_joints(path, joints): Path(path).write_text(json.dumps({'up_axis': 'Y', 'joints': joints}), encoding='utf-8')


def refuse(text, code=400): raise {400: web.HTTPBadRequest, 404: web.HTTPNotFound, 409: web.HTTPConflict, 403: web.HTTPForbidden}[code](text=json.dumps({'error': text}, ensure_ascii=False), content_type='application/json')


def build(site, port):
    routes = web.RouteTableDef(); hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}

    @web.middleware
    async def own_page_only(request, handler):
        """Other web pages open in this browser must not be able to use the site."""
        if request.host not in hosts: refuse('unknown address', 403)
        if request.method != 'GET' and (request.headers.get('X-Dog') != '1' or request.headers.get('Origin', f'http://{request.host}') != f'http://{request.host}'): refuse('not from this page', 403)
        reply = await handler(request); reply.headers.setdefault('Cache-Control', 'no-store'); reply.headers['X-Content-Type-Options'] = 'nosniff'; return reply

    def dog(request):
        d = site.dogs.get(request.match_info['id'])
        if not d: refuse('找不到这只狗', 404)
        return d
    def idle(d):
        if d['status'] in BUSY: refuse('还在处理中，请稍等', 409)
        return d

    @routes.get('/')
    async def page(request): return web.FileResponse(HERE / 'index.html')

    @routes.get('/vendor/{name}')
    async def vendor(request):
        f = HERE / 'vendor' / request.match_info['name']
        if not re.fullmatch(r'[\w.-]+\.js', f.name) or not f.is_file(): refuse('no such file', 404)
        return web.FileResponse(f, headers={'Content-Type': 'text/javascript', 'Cache-Control': 'max-age=86400'})

    @routes.get('/api/dogs')
    async def dogs(request): return web.json_response([site.view(d) for d in sorted(site.dogs.values(), key=lambda d: -d['created'])])

    @routes.post('/api/dogs')
    async def add(request):
        form = await request.post(); up = form.get('photo'); name = str(form.get('name') or '').strip()[:40]
        if not isinstance(up, web.FileField): refuse('请选择一张照片')
        data = up.file.read(); folder = site.root / (time.strftime('%Y%m%d-%H%M%S-') + secrets.token_hex(3))
        try: image = C.load_photo(io.BytesIO(data))
        except Exception: refuse('打不开这张照片，请用 JPG 或 PNG 格式')
        folder.mkdir(); image.save(folder / 'photo.jpg', quality=95)      # also drops the place and date stored by the phone
        d = Dog(folder, {'name': name or '我的狗', 'created': time.time(), 'queued': time.time()}); site.dogs[folder.name] = d; site.check(d); return web.json_response(site.view(d))

    @routes.post('/api/dogs/{id}/make')
    async def make(request):
        """Make a mesh although the photo was refused, or try another version."""
        d = idle(dog(request))
        if not (d.folder / 'cutout.png').is_file(): refuse('这张照片里没有找到狗')
        made = len(d['runs'] or []); d.set(queued=time.time(), again=d['status'] == 'done'); site.make(d, made + (1 if d['status'] == 'done' else TRIES)); return web.json_response(site.view(d))

    @routes.post('/api/dogs/{id}/paws')
    async def paws(request):
        d = idle(dog(request))
        if not (d.folder / 'dog.glb').is_file(): refuse('模型还没有生成', 409)
        d.set(status='rigging', problem=None); site.cpu.put((0, next(site.order), d, site.do_paws)); return web.json_response(site.view(d))

    @routes.get('/api/dogs/{id}/joints')
    async def joints(request):
        d = dog(request); f = d.folder / 'joints.json'
        if not (d.folder / 'dog.glb').is_file(): refuse('模型还没有生成', 409)
        if 'turned' in request.query: j, _ = await asyncio.get_running_loop().run_in_executor(None, site.guess, d, request.query['turned'] == '1')
        elif f.is_file(): j = json.loads(f.read_text(encoding='utf-8'))['joints']
        else: j, _ = await asyncio.get_running_loop().run_in_executor(None, site.guess, d, bool(d['turned']))
        return web.json_response({'joints': j, 'turned': bool(d['turned'])})

    @routes.post('/api/dogs/{id}/joints')
    async def set_joints(request):
        d = idle(dog(request)); body = await request.json(); j = body.get('joints') if isinstance(body, dict) else None
        ok = isinstance(j, dict) and set(j) <= set(JOINTS) and all(isinstance(p, list) and len(p) == 3 and all(isinstance(c, (int, float)) and abs(c) < 100 for c in p) for p in j.values())
        if not ok or set(JOINTS) - set(j) - {'tail_mid', 'tail_tip'}: refuse('关节数据不完整')
        if not (d.folder / 'dog.glb').is_file(): refuse('模型还没有生成', 409)
        save_joints(d.folder / 'joints.json', j); d.set(by_hand=True, turned=bool(body.get('turned'))); site.rig(d); return web.json_response(site.view(d))

    @routes.get('/api/dogs/{id}/file/{name}')
    async def file(request):
        d = dog(request); name = request.match_info['name']
        if name not in FILES or not (d.folder / name).is_file(): refuse('没有这个文件', 404)
        head = {'Content-Type': FILES[name]}
        if 'download' in request.query: head['Content-Disposition'] = "attachment; filename*=UTF-8''" + urllib.parse.quote(re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', d['name']) + '.glb')
        return web.FileResponse(d.folder / name, headers=head)

    @routes.delete('/api/dogs/{id}')
    async def delete(request):
        d = dog(request); site.dogs.pop(d.folder.name); await asyncio.get_running_loop().run_in_executor(None, lambda: shutil.rmtree(d.folder, ignore_errors=True)); return web.json_response({})

    app = web.Application(client_max_size=MAX_PHOTO, middlewares=[own_page_only]); app.add_routes(routes); return app


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--home', type=Path, default=Path(os.environ.get('DOG3D_HOME', r'D:\ComfyUI\dog3d'))); ap.add_argument('--port', type=int, default=8200); ap.add_argument('--no-browser', action='store_true'); o = ap.parse_args()
    site = Site(o.home)
    if not Path(site.rig_python).is_file(): raise SystemExit('[dog] run setup_web.bat first')
    site.start(); M.say(f'open http://127.0.0.1:{o.port} in a browser; close this window to stop')
    if not o.no_browser: threading.Timer(1.5, webbrowser.open, (f'http://127.0.0.1:{o.port}',)).start()
    try: web.run_app(build(site, o.port), host='127.0.0.1', port=o.port, print=None)
    finally: site.close()


if __name__ == '__main__': main()

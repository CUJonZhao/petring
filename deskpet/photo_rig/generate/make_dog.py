"""Turn dog photos into textured GLB meshes with TRELLIS.2 on this computer's GPU.

  python make_dog.py photo.jpg [more.jpg ...] [--seeds 3] [--resolution 1024] [--home D:\\ComfyUI\\dog3d]

Results go to <home>/results/<photo name>/: cutout.png, seed<N>.glb as generated, seed<N>-photo.glb
with the photo's colours, and report.json with the time, the highest GPU memory in use and whether
the legs are apart. ComfyUI is started and stopped automatically.
"""
import argparse, json, os, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLERS = ('3', '18', '23', '12')     # structure, shape, fine shape, texture
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # never send local calls to a proxy


def say(text): print(f'[dog] {text}', flush=True)


class GpuMemory(threading.Thread):
    """Samples the memory in use on the whole GPU, other programs included."""
    def __init__(self): super().__init__(daemon=True); self.peak = None; self.total = None; self.start_use = None; self.done = threading.Event()
    def run(self):
        while not self.done.wait(.5):
            try: used, total = map(int, subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'], text=True).splitlines()[0].split(','))
            except (OSError, ValueError, IndexError, subprocess.SubprocessError): return
            self.total = total; self.start_use = self.start_use or used; self.peak = max(self.peak or 0, used)


class Comfy:
    def __init__(self, url): self.url = url
    def call(self, path, data=None, headers=None, timeout=30):
        with LOCAL.open(urllib.request.Request(self.url + path, data=data, headers=headers or {}), timeout=timeout) as r: return r.read()
    def up(self):
        try: self.call('/system_stats', timeout=3); return True
        except OSError: return False
    def upload(self, photo, name):
        edge = uuid.uuid4().hex
        body = (f'--{edge}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--{edge}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + photo.read_bytes() + f'\r\n--{edge}--\r\n'.encode()
        return json.loads(self.call('/upload/image', body, {'Content-Type': f'multipart/form-data; boundary={edge}'}))['name']
    def run(self, graph, limit=3600):
        """Run a graph and return its saved files as [(node id, file entry)]."""
        try: pid = json.loads(self.call('/prompt', json.dumps({'prompt': graph}).encode(), {'Content-Type': 'application/json'}))['prompt_id']
        except urllib.error.HTTPError as e: raise RuntimeError('ComfyUI refused the workflow: ' + e.read().decode(errors='replace')[:1500]) from None
        end = time.time() + limit
        while time.time() < end:
            entry = json.loads(self.call(f'/history/{pid}')).get(pid)
            if entry and entry['status'].get('completed') is not None:
                if entry['status']['status_str'] != 'success':
                    fault = next((m[1] for m in entry['status']['messages'] if m[0] == 'execution_error'), {})
                    raise RuntimeError(f"{fault.get('node_type', 'ComfyUI')}: {str(fault.get('exception_message', 'stopped')).strip()}")
                return [(n, f) for n, out in entry['outputs'].items() for files in out.values() if isinstance(files, list) for f in files if isinstance(f, dict) and 'filename' in f]
            time.sleep(1)
        raise RuntimeError(f'no result after {limit // 60} minutes')
    def fetch(self, entry): return self.call('/view?' + urllib.parse.urlencode({k: entry.get(k, '') for k in ('filename', 'subfolder', 'type')}), timeout=120)


def start_server(home, port):
    python = home / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not python.is_file(): raise SystemExit(f'[dog] nothing installed in {home}. Run setup_generator.bat first.')
    log = open(home / 'comfyui.log', 'w', encoding='utf-8')
    return subprocess.Popen([str(python), 'main.py', '--listen', '127.0.0.1', '--port', str(port), '--disable-auto-launch', '--disable-api-nodes', *os.environ.get('DOG3D_ARGS', '').split()],
                            cwd=home / 'app', stdout=log, stderr=subprocess.STDOUT)


def build_graph(image, seed, resolution, faces):
    graph = json.loads((HERE / 'trellis2_dog.json').read_text(encoding='utf-8'))
    graph['122']['inputs']['image'] = image; graph['94']['inputs']['target_resolution'] = resolution; graph['186']['inputs']['target_face_count'] = faces
    for n in SAMPLERS: graph[n]['inputs']['seed'] = seed
    return graph


def finish(out, run):
    """Check the legs and paint the mesh from the photo. A problem here never loses the generated mesh."""
    try:
        import paint_from_photo as P
        mesh = out / run['file']; painted = out / f"{mesh.stem}-photo.glb"; painted.unlink(missing_ok=True)
        run['legs_apart'] = P.legs_apart(P.Glb(mesh.read_bytes())); run['legs_ok'] = run['legs_apart'] >= P.LEGS_APART
        run.update(P.paint(out / 'cutout.png', mesh, painted)); run['painted_file'] = painted.name
    except Exception as e: run['paint_error'] = f'{type(e).__name__}: {e}'


def best(runs):
    """The version to rig: legs apart, then the closest match to the photo."""
    good = [r for r in runs if r.get('legs_ok')]
    return max(good, key=lambda r: r.get('match', 0)) if good else None


def main():
    ap = argparse.ArgumentParser(description='Dog photos to GLB meshes.'); ap.add_argument('photos', nargs='+', type=Path)
    ap.add_argument('--seeds', type=int, default=3, help='how many versions of each photo'); ap.add_argument('--resolution', type=int, default=1024, choices=(1024, 1280, 1536))
    ap.add_argument('--faces', type=int, default=150000); ap.add_argument('--home', type=Path, default=Path(r'D:\ComfyUI\dog3d')); ap.add_argument('--port', type=int, default=8190); o = ap.parse_args()
    for p in o.photos:
        if not p.is_file(): raise SystemExit(f'[dog] no such photo: {p}')
        if p.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp'): raise SystemExit(f'[dog] {p.name}: save it as JPG or PNG first')
    comfy = Comfy(f'http://127.0.0.1:{o.port}'); server = None; failed = 0
    if not comfy.up():
        say('starting ComfyUI'); server = start_server(o.home, o.port); end = time.time() + 300
        while not comfy.up():
            if server.poll() is not None or time.time() > end: server.kill(); raise SystemExit(f"[dog] ComfyUI did not start; see {o.home / 'comfyui.log'}")
            time.sleep(1)
    try:
        for photo in o.photos:
            name = re.sub(r'[^\w-]+', '_', photo.stem); out = o.home / 'results' / name; out.mkdir(parents=True, exist_ok=True); runs = []
            shutil.copyfile(photo, out / ('photo' + photo.suffix.lower())); image = comfy.upload(photo, f'dog_{uuid.uuid4().hex[:8]}{photo.suffix.lower()}')
            for seed in range(1, o.seeds + 1):
                say(f'{photo.name}: version {seed} of {o.seeds}'); gpu = GpuMemory(); gpu.start(); began = time.time(); run = {'seed': seed, 'resolution': o.resolution}
                try:
                    files = comfy.run(build_graph(image, seed, o.resolution, o.faces))
                    for node, entry in files:
                        if node == '900': (out / f'seed{seed}.glb').write_bytes(comfy.fetch(entry)); run['file'] = f'seed{seed}.glb'
                        elif node == '302': (out / 'cutout.png').write_bytes(comfy.fetch(entry))
                    if 'file' not in run: raise RuntimeError('no mesh was saved')
                except (RuntimeError, OSError) as e: run['error'] = str(e); failed += 1
                gpu.done.set(); gpu.join(); run.update(seconds=round(time.time() - began, 1), gpu_peak_mb=gpu.peak, gpu_before_mb=gpu.start_use, gpu_total_mb=gpu.total); runs.append(run)
                if 'file' in run and 'error' not in run: finish(out, run)
                pick = best(runs); summary = {'photo': photo.name, 'best': pick and pick.get('painted_file', pick['file']), 'runs': runs}
                (out / 'report.json').write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
                say(f"error: {run['error']}" if 'error' in run else f"{run['file']}: {run['seconds']} s, GPU peak {run['gpu_peak_mb']} MB")
                if 'legs_ok' in run: say(f"legs {'apart' if run['legs_ok'] else 'JOINED, do not use this version'}")
                if 'paint_error' in run: say(f"could not finish the colours: {run['paint_error']}")
            say(f"best version: {summary['best']}" if runs and summary['best'] else 'no version has four separate legs: try more --seeds or another photo'); say(f'results: {out}')
    finally:
        if server:
            server.terminate()
            try: server.wait(20)
            except subprocess.TimeoutExpired: server.kill()
    if failed: sys.exit(1)


if __name__ == '__main__': main()

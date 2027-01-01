"""Install a separate ComfyUI with TRELLIS.2 for make_dog.py. Uses only the standard library.

  python setup_generator.py D:\\ComfyUI\\dog3d

Safe to run again: finished steps are skipped and a broken download resumes.
"""
import hashlib, os, re, subprocess, sys, tarfile, time, urllib.error, urllib.request
from pathlib import Path

VERSION = 'v0.50.0'
SOURCE = f'https://github.com/Comfy-Org/ComfyUI/archive/refs/tags/{VERSION}.tar.gz'
TORCH = ['torch==2.11.0', 'torchvision==0.26.0', '--index-url', 'https://download.pytorch.org/whl/cu130']   # RTX 50 cards need CUDA 12.8 or newer
HF = 'https://huggingface.co/Comfy-Org'
MODELS = [  # folder, address, rough size in GB
    ('diffusion_models', f'{HF}/TRELLIS.2/resolve/main/diffusion_models/trellis_2_int8_convrot.safetensors', 5.25),
    ('vae', f'{HF}/TRELLIS.2/resolve/main/vae/trellis_2_shape_vae_bf16.safetensors', 1.1),
    ('vae', f'{HF}/TRELLIS.2/resolve/main/vae/trellis_2_texture_vae_bf16.safetensors', .95),
    ('clip_vision', f'{HF}/Pixal3D/resolve/main/clip_vision/dino_v3_L_naf_fp32.safetensors', 1.22),
    ('background_removal', f'{HF}/BiRefNet/resolve/main/background_removal/birefnet.safetensors', .44)]


def say(text): print(f'[setup] {text}', flush=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None


def expected_sha256(url):
    """Hugging Face names a large file's SHA-256 in the first response, before it redirects."""
    try: headers = urllib.request.build_opener(NoRedirect).open(urllib.request.Request(url, method='HEAD'), timeout=60).headers
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308): raise
        headers = e.headers
    tag = (headers.get('X-Linked-ETag') or '').strip('"')
    return tag if len(tag) == 64 else None


def download(url, target, tries=5):
    target = Path(target); part = target.with_name(target.name + '.part')
    if target.is_file(): say(f'already here: {target.name}'); return
    target.parent.mkdir(parents=True, exist_ok=True); short = re.search(r'-([0-9a-f]{8})\.pth$', url)     # PyTorch puts the start of the hash in the name
    want = expected_sha256(url) if 'huggingface.co' in url else short and short[1]
    for attempt in range(1, tries + 1):
        have = part.stat().st_size if part.is_file() else 0
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'Range': f'bytes={have}-'} if have else {}), timeout=60) as r:
                if have and r.status != 206: have = 0     # the server sent the whole file again
                total = have + int(r.headers.get('Content-Length') or 0); shown = time.time()
                with open(part, 'ab' if have else 'wb') as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk); have += len(chunk)
                        if time.time() - shown > 5: say(f'{target.name}: {have / 1e9:.2f} / {total / 1e9:.2f} GB'); shown = time.time()
            if total > 0 and have < total: raise OSError('the connection closed early')
            break
        except urllib.error.HTTPError as e:
            if e.code == 416: break     # nothing left to fetch
            error = e
        except OSError as e: error = e
        if attempt == tries: raise SystemExit(f'[setup] could not download {url}: {error}. Run this again to resume.')
        say(f'{target.name}: {error}; trying again'); time.sleep(3 * attempt)
    if want:
        digest = hashlib.sha256()
        with open(part, 'rb') as f:
            while chunk := f.read(1 << 22): digest.update(chunk)
        if not digest.hexdigest().startswith(want): part.unlink(); raise SystemExit(f'[setup] {target.name} is damaged and was removed. Run this again.')
    part.replace(target); say(f'done: {target.name}')


def main():
    home = Path(sys.argv[1] if len(sys.argv) > 1 else r'D:\ComfyUI\dog3d').resolve(); app = home / 'app'; home.mkdir(parents=True, exist_ok=True)
    say(f'installing into {home}; about 9 GB of models plus PyTorch')
    if not (app / 'main.py').is_file():
        archive = home / 'comfyui.tar.gz'; download(SOURCE, archive); fresh = home / 'unpacked'
        with tarfile.open(archive) as t: t.extractall(fresh, filter='data')
        next(fresh.iterdir()).rename(app); fresh.rmdir(); archive.unlink()
    python = home / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    if not python.is_file(): say('making a Python environment'); subprocess.run([sys.executable, '-m', 'venv', str(home / 'venv')], check=True)
    pip = [str(python), '-m', 'pip', 'install', '--disable-pip-version-check']
    say('installing PyTorch'); subprocess.run(pip + TORCH, check=True)
    say('installing ComfyUI requirements'); subprocess.run(pip + ['-r', str(app / 'requirements.txt')], check=True)
    from dog_finder import WEIGHTS, weights_path
    download(WEIGHTS, weights_path(home))
    for folder, url, _ in MODELS: download(url, app / 'models' / folder / url.rsplit('/', 1)[1])
    subprocess.run([str(python), '-c', "import torch; assert torch.cuda.is_available(), 'PyTorch cannot see the GPU'; torch.ones(8, device='cuda').sum().item(); print('[setup] GPU:', torch.cuda.get_device_name(0), torch.__version__)"], check=True)
    (home / 'READY').write_text(VERSION + '\n'); say('ready. Drag a photo onto make_dog.bat')


if __name__ == '__main__':
    try: main()
    except subprocess.CalledProcessError as e: raise SystemExit(f'[setup] this step failed: {e}')

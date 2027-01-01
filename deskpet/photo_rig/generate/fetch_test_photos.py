"""Download the nine test dogs from Wikimedia Commons, with their credits. Standard library only.

  python fetch_test_photos.py D:\\ComfyUI\\dog3d\\photos\\web

For local testing. The photos stay out of this repository; anything published from them needs the credit in
CREDITS.txt, and CC BY-SA also asks for the same licence on what is made from them.
"""
import hashlib, sys, time, urllib.request
from pathlib import Path

AGENT = 'petring-dog-test/1.0 (https://github.com/CUJonZhao/petring)'      # Wikimedia refuses unnamed programs
FILES = 'https://upload.wikimedia.org/wikipedia/commons/'
PAGES = 'https://commons.wikimedia.org/wiki/File:'
PHOTOS = [  # our name, build, file, SHA-1, author, licence
    ('boxer', 'short coat, medium', '6/6f/Male_fawn_Boxer_undocked.jpg', '0bff468a64b8129d638b0ac69038a602dca7e3bb', 'Mood210', 'CC BY-SA 3.0'),
    ('whippet', 'short coat, thin', '2/29/Anakin_Whippet.jpg', 'aea4b6ad9d1043f61831b3168e9f6c22e294039d', 'Winky', 'CC BY 2.0'),
    ('golden', 'long coat', '9/93/Golden_Retriever_Carlos_%2810581910556%29.jpg', 'c3f27f2250c3b787fe4dc1900434079945a88188', 'Dirk Vorderstraße', 'CC BY 2.0'),
    ('eurasier', 'long coat', '2/29/Mabel_the_Eurasier.jpg', '791da25f66105be0a07b33f9723e8fad529b1dcf', 'Edleweiss Eurasiers', 'CC0'),
    ('corgi', 'short legs, long coat', '4/45/Pembroke_Welsh_Corgi.jpg', '9cb472e829192c2955cf2af9b6b7578481fbd019', 'Marsiyanka', 'CC BY-SA 3.0'),
    ('dachshund', 'short legs, black', '0/07/Dachshund_standard.JPG', 'acde8d6192da420b6cdaa090a5fa575ad370defb', 'Томасина', 'CC BY-SA 3.0'),
    ('bullmastiff', 'large, heavy', 'a/ac/Bullmastiff_in_Riga_4.JPG', '29affe1ac078f622b9126f8b7f845806a2ea4d8c', 'Томасина', 'CC BY-SA 3.0'),
    ('ridgeback', 'large', 'b/b9/Rhodesian_Ridgeback_%286_years%29.jpg', '81dbf9c6ab9698c0275409813a8a0f4bb085c503', 'Jérémy Toma', 'CC BY-SA 4.0'),
    ('chihuahua', 'small', 'e/ee/Grupp_9%2C_CHIHUAHUA%2C_KORTH%C3%85RIG%2C_C.I.B._DK_UCH_EE_CH_FI_UCH_HR_CH_SE_UCH_Jamie-Lynn%E2%80%99s_Gambling_with_Hearts_%2824227702781%29.jpg',
     'b0ae7afdbd735324dcd5cb2841684c9e098797bc', 'Svenska Mässan from Sweden', 'CC BY 2.0')]


def fetch(url, sha, target, tries=4):
    good = lambda data: hashlib.sha1(data).hexdigest() == sha
    if target.is_file() and good(target.read_bytes()): return 'already here'
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': AGENT}), timeout=60) as r: data = r.read()
            if not good(data): raise OSError('the file is not the one that was chosen')
            target.write_bytes(data); return f'{len(data) / 1e6:.1f} MB'
        except OSError as e:
            if attempt == tries: return f'FAILED: {e}'
            time.sleep(5 * attempt)


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True); failed = 0
    for name, _, path, sha, _, _ in PHOTOS:
        result = fetch(FILES + path, sha, out / f'{name}.jpg'); failed += result.startswith('FAILED'); print(f'[photos] {name}: {result}', flush=True); time.sleep(1)
    (out / 'CREDITS.txt').write_text(''.join(f"{n}.jpg ({b}): {a}, {lic}, {PAGES}{p.split('/', 2)[2]}\n" for n, b, p, _, a, lic in PHOTOS), encoding='utf-8')
    if failed: sys.exit(f'[photos] {failed} could not be downloaded; run this again to retry')


if __name__ == '__main__': main()

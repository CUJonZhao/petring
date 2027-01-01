"""Download the test dogs from Wikimedia Commons, with their credits. Standard library only.

PHOTOS are nine good side views for the 3D model; HARD are twelve photos for the photo check.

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
HARD = [  # the second entry says what is difficult, and whether the photo check should refuse it
    ('sit_side', 'refuse: sitting, from the side', 'd/dd/2015_Mixture_dog_male_1.jpg', 'ec835ce8f63f6928f3a6b7b991f4f46cf3d2bd29', 'Kreuzschnabel', 'CC BY-SA 3.0'),
    ('sit_puppy', 'refuse: sitting puppy', '9/93/2009-08-16_Puppy_at_Duke_East_1.jpg', 'f2301891d18e8f679e56bd1d7d518930a7e7e698', 'Ildar Sagdejev (Specious)', 'CC BY-SA 4.0'),
    ('sit_front', 'refuse: sitting, from the front', '5/57/7weeks_old.JPG', 'f08459b51a9fa45538545adddbbfd092203329cd', 'Bodlina', 'CC BY-SA 3.0'),
    ('lying', 'refuse: lying', '4/4a/0312_Black_Labrador_IMG_8845.JPG', 'e2a9968e18bf46e18c71e754f0308b5472729b66', 'losch', 'CC BY-SA 3.0'),
    ('portrait', 'refuse: head and chest only', '0/06/A_basenji.jpg', '4697e715e1dc5e09155824bc195f46b0437e113d', 'PxHere', 'CC0'),
    ('two_dogs', 'accept one: two dogs and a person', 'd/df/2009_05_16_Old_Town_Waterfront_1036_edited-1.jpg', 'b86ad57ad1e5173c42384ca790b54ec680fe9b72', 'Mr. Johnson, often nefarious', 'CC BY-SA 2.0'),
    ('mastiff_lead', 'accept: on a lead', '9/9d/5_Year_old_male_in_Napoli_Stance.JPG', 'ea9e52260fbd69afaeb51ec04665ab4b01138d61', 'Phil2511 at English Wikipedia', 'CC BY-SA 3.0'),
    ('dane_handler', 'accept: a person behind', 'c/c5/000072_-_Perro_%281239614698%29.jpg', '8bae0139c7e7c7f447a73342a4d9d1ae9f32564c', 'M.Peinado from Alcalá de Henares, España', 'CC BY 3.0 es'),
    ('dalmatian_handler', 'accept: a person behind', 'b/bb/Dalmatian_at_Easton_Lodge_Gardens_open_day%2C_Little_Easton%2C_Essex%2C_England_02.jpg', '7991695ca6746c659a4e0c668a8cb88ee608381f', 'Acabashi', 'CC BY-SA 4.0'),
    ('pinscher_legs', 'accept: touches a person', '7/7b/015844_-_Perro_-_Flickr_-_M.Peinado.jpg', '7600069115c29a1fa5c93920d19a5d471daa854f', 'M.Peinado from Alcalá de Henares, España', 'CC BY 2.0'),
    ('dachshund_show', 'accept: other dogs behind', 'd/d4/%22A%22_Covent_Garden_Fashion_Fete.jpg', '7f940edf5736abf668e9ae9ce986de9fd5eb7783', 'BitchBuzz', 'CC BY 2.0'),
    ('terrier_grass', 'accept: in short grass', '5/55/05052842_PRT_braun_glatt.jpg', '37dce2259f119a42d681e10b519a45392d3d9978', 'Alephalpha', 'CC BY-SA 3.0')]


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
    for name, _, path, sha, _, _ in PHOTOS + HARD:
        result = fetch(FILES + path, sha, out / f'{name}.jpg'); failed += result.startswith('FAILED'); print(f'[photos] {name}: {result}', flush=True); time.sleep(1)
    (out / 'CREDITS.txt').write_text(''.join(f"{n}.jpg ({b}): {a}, {lic}, {PAGES}{p.split('/', 2)[2]}\n" for n, b, p, _, a, lic in PHOTOS + HARD), encoding='utf-8')
    if failed: sys.exit(f'[photos] {failed} could not be downloaded; run this again to retry')


if __name__ == '__main__': main()

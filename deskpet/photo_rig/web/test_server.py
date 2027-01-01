"""Checks for the site's queue, state and access rules, with the GPU work, painting and Blender replaced by fakes.

  python test_server.py        (needs aiohttp, numpy, scipy, Pillow)
"""
import asyncio, io, json, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
from PIL import Image
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer
import server as S

OK = {'ok': True, 'codes': [], 'advice': []}; BAD = {'ok': False, 'codes': ['legs_hidden'], 'advice': ['看不清腿']}; HEAD = {'X-Dog': '1'}
GOOD_JOINTS = {n: [0, i / 10, 0] for i, n in enumerate(S.JOINTS)}
RIG = '''import sys, json, pathlib
m, j, o = map(pathlib.Path, sys.argv[1:4]); d = json.loads(j.read_text())["joints"]
if d["nose"][0] == 9: sys.exit("[rig] error: left and right front legs are swapped")
o.write_bytes(b"walk"); o.with_suffix(".report.json").write_text(json.dumps({"walk": {"speed_per_second": .5}, "warnings": []}))'''


def photo(fmt='JPEG'): b = io.BytesIO(); Image.new('RGB', (64, 48), (90, 60, 30)).save(b, fmt); return b.getvalue()


class SiteTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.home = Path(self.tmp.name); self.verdict = OK; self.legs = [True] * 9; self.match = .95; self.made = []; self.stumps = False
        (self.home / 'fit_dog_rig.py').write_text(RIG)
        def cut(comfy, path, out, finder): (out / 'cutout.png').write_bytes(photo('PNG')); return self.verdict
        def one(comfy, image, out, seed):
            self.made.append(seed); (out / f'seed{seed}.glb').write_bytes(b'%d' % seed); (out / f'seed{seed}-photo.glb').write_bytes(b'p%d' % seed); return {'seed': seed, 'file': f'seed{seed}.glb', 'painted_file': f'seed{seed}-photo.glb', 'legs_ok': self.legs[seed - 1], 'match': self.match, 'side': 'left'}
        patches = [mock.patch.object(S.M, 'cut_out', cut), mock.patch.object(S.M, 'one_version', one), mock.patch.object(S.M, 'say'), mock.patch.object(S, 'RIG', self.home), mock.patch.object(S.Site, 'warm_up'), mock.patch.object(S.Site, 'need_comfy'), mock.patch.object(S.M.Comfy, 'upload', return_value='x.png'), mock.patch.dict(sys.modules, fix_paws=mock.Mock(stumps=lambda p: self.stumps, fix=lambda a, b: bool(Path(b).write_bytes(b'paws')))), mock.patch.object(S.Site, 'guess', lambda s, d, turned=False: ({**GOOD_JOINTS, 'nose': [0, 1, -1 if turned else 1]}, True))]
        for p in patches: p.start(); self.addCleanup(p.stop)
        self.site = S.Site(self.home, rig_python=sys.executable); await self.serve()
    async def serve(self):
        self.server = TestServer(S.build(self.site, 0), host='127.0.0.1'); await self.server.start_server(); port = self.server.port; await self.server.close(); self.server = TestServer(S.build(self.site, port), host='127.0.0.1', port=port); self.web = TestClient(self.server); await self.web.start_server()
    async def asyncTearDown(self): await self.web.close(); self.tmp.cleanup()

    async def add(self, data=None, **head):
        f = FormData(); f.add_field('name', '小白'); f.add_field('photo', data or photo(), filename='a.jpg', content_type='image/jpeg'); return await self.web.post('/api/dogs', data=f, headers={**HEAD, **head})
    async def until(self, *states, n=0):
        for _ in range(200):
            d = (await (await self.web.get('/api/dogs')).json())[n]
            if d['status'] in states: return d
            await asyncio.sleep(.03)
        self.fail(f'still {d}')

    async def test_photo_to_walk(self):
        self.site.start(); self.legs[0] = False; self.assertEqual((await self.add()).status, 200); d = await self.until('done'); self.assertEqual((d['name'], d['files'], self.made, d['side']), ('小白', list(S.FILES), [1, 2], 'left'))
        r = await self.web.get(f"/api/dogs/{d['id']}/file/dog.glb"); self.assertEqual(await r.read(), b'p2'); self.assertIn('%E5%B0%8F%E7%99%BD.glb', (await self.web.get(f"/api/dogs/{d['id']}/file/walk.glb?download=1")).headers['Content-Disposition']); self.assertEqual((await self.web.get(f"/api/dogs/{d['id']}/file/dog.json")).status, 404)
        await self.web.post(f"/api/dogs/{d['id']}/make", headers=HEAD); d = await self.until('done'); self.assertEqual(self.made, [1, 2, 3]); self.assertEqual(await (await self.web.get(f"/api/dogs/{d['id']}/file/dog.glb")).read(), b'p3')     # another version replaces it
        await self.web.delete(f"/api/dogs/{d['id']}", headers=HEAD); self.assertEqual(await (await self.web.get('/api/dogs')).json(), []); self.assertFalse(list(self.site.root.iterdir()))

    async def test_refused_photo_can_be_forced(self):
        self.verdict = BAD; self.site.start(); await self.add(); d = await self.until('refused'); self.assertEqual((d['check']['advice'], self.made), (['看不清腿'], [])); await self.web.post(f"/api/dogs/{d['id']}/make", headers=HEAD); await self.until('done')

    async def test_joined_legs_give_up_after_a_few_tries(self): self.legs = [False] * 9; self.site.start(); await self.add(); d = await self.until('failed'); self.assertEqual(self.made, [1, 2, 3, 4]); self.assertIn('粘', d['problem'])

    async def test_paws(self):
        self.stumps = True; self.site.start(); await self.add(); d = await self.until('done'); at = f"/api/dogs/{d['id']}"; read = lambda: self.web.get(at + '/file/dog.glb'); self.assertTrue(d['paws']); self.assertEqual(await (await read()).read(), b'paws')
        await self.web.post(at + '/paws', headers=HEAD); d = await self.until('done'); self.assertFalse(d['paws']); self.assertEqual(await (await read()).read(), b'p1')
        await self.web.post(at + '/paws', headers=HEAD); d = await self.until('done'); self.assertTrue(d['paws']); self.assertEqual(await (await read()).read(), b'paws')

    async def test_joints(self):
        self.site.start(); await self.add(); d = await self.until('done'); at = f"/api/dogs/{d['id']}/joints"; self.assertEqual((await (await self.web.get(at + '?turned=1')).json())['joints']['nose'], [0, 1, -1])
        send = lambda j: self.web.post(at, json={'joints': j}, headers=HEAD)
        for bad in ({}, {**GOOD_JOINTS, 'wing': [0, 0, 0]}, {**GOOD_JOINTS, 'nose': [0, 0]}, {**GOOD_JOINTS, 'nose': ['x', 0, 0]}): self.assertEqual((await send(bad)).status, 400)
        moved = {**GOOD_JOINTS, 'nose': [.5, 1, 1]}; self.assertEqual((await send(moved)).status, 200); d = await self.until('done'); self.assertTrue(d['by_hand']); self.assertEqual((await (await self.web.get(at)).json())['joints']['nose'], [.5, 1, 1])
        await send({**GOOD_JOINTS, 'nose': [9, 0, 0]}); d = await self.until('done'); self.assertIn('标反了', d['problem']); self.assertIn('walk.glb', d['files'])      # the old walk stays

    async def test_work_goes_on_after_a_restart(self):
        await self.add(); await self.add(); a, b = [x['id'] for x in await (await self.web.get('/api/dogs')).json()]; (self.site.dogs[a].folder / 'cutout.png').write_bytes(photo('PNG')); self.site.dogs[a].set(status='making', runs=[{'seed': 1, 'file': 'seed1.glb', 'legs_ok': False}], tries=4); self.made.clear()
        again = S.Site(self.home, rig_python=sys.executable); again.start(); end = time.time() + 8
        while time.time() < end and {d['status'] for d in again.dogs.values()} != {'done'}: await asyncio.sleep(.05)
        self.assertEqual({d['status'] for d in again.dogs.values()}, {'done'}); self.assertEqual(sorted(self.made), [1, 2])

    async def test_only_this_page_may_use_it(self):
        self.assertEqual((await self.web.get('/api/dogs', headers={'Host': 'evil.example'})).status, 403); self.assertEqual((await self.add(Origin='http://evil.example')).status, 403); self.assertEqual((await self.web.post('/api/dogs', data=b'')).status, 403)
        self.assertEqual((await self.add(b'not a picture')).status, 400); self.assertFalse(list(self.site.root.iterdir())); self.assertEqual((await self.web.get('/vendor/..%2Fserver.py')).status, 404); self.assertEqual((await self.web.get('/')).status, 200)

    async def test_busy_dogs_are_left_alone(self):
        await self.add(); d = (await (await self.web.get('/api/dogs')).json())[0]
        for path in ('make', 'joints'): self.assertEqual((await self.web.post(f"/api/dogs/{d['id']}/{path}", json={}, headers=HEAD)).status, 409)


if __name__ == '__main__': unittest.main()

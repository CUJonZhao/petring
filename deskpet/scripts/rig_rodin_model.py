"""Rig the bundled Rodin Delta model and bake a looping walk into a new USDZ.

Run from deskpet/ with Blender 5.2+:
  blender --background --python scripts/rig_rodin_model.py -- \
      Resources/Delta-Rodin.usdz Resources/Delta-Rodin-rigged-walk.usdz [--blend .work/rig.blend]

The Rodin mesh is tens of thousands of loose fur shards, so Blender's automatic (heat)
weights fail on it. A closed voxel proxy is weighted instead, then the weights are
transferred to the original mesh, whose geometry and textures stay unchanged.
"""
import argparse,math,sys
from pathlib import Path
import bpy
from mathutils import Quaternion,Vector

ap=argparse.ArgumentParser()
ap.add_argument('source',type=Path);ap.add_argument('output',type=Path);ap.add_argument('--blend',type=Path)
opt=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
if not opt.source.is_file(): ap.error(f'source file does not exist: {opt.source}')
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.usd_import(filepath=str(opt.source.resolve()))
S=bpy.context.scene;m=bpy.data.objects['model']
B={  # name: (head, tail, parent), in model units; -Y is forward, +Z is up
'hips':((.17,.50,.92),(.17,.25,.92),None),
'spine':((.17,.25,.92),(.12,-.1,.92),'hips'),'chest':((.12,-.1,.92),(.04,-.50,.95),'spine'),
'neck':((.04,-.50,.95),(.01,-.62,1.28),'chest'),'head':((.01,-.62,1.28),(-.42,-.86,1.30),'neck'),
'tail1':((.16,.66,.97),(.12,.78,.82),'hips'),'tail2':((.12,.78,.82),(.06,.86,.67),'tail1'),'tail3':((.06,.86,.67),(0,.93,.52),'tail2')}
def leg(t,p,a,par):
    for i,n in enumerate(p): B[f'{n}_{t}']=(a[i],a[i+1],par if i==0 else f'{p[i-1]}_{t}')
F=['upperarm','forearm','paw'];H=['thigh','shin','foot']
leg('fl',F,[(.22,-.52,.82),(.17,-.50,.52),(.13,-.58,.20),(.11,-.72,.04)],'chest')
leg('fr',F,[(-.12,-.33,.82),(-.08,-.31,.52),(-.10,-.39,.20),(-.16,-.53,.04)],'chest')
leg('hl',H,[(.32,.44,.82),(.33,.36,.50),(.36,.48,.20),(.39,.34,.04)],'hips')
leg('hr',H,[(.03,.55,.82),(.01,.49,.50),(-.03,.60,.20),(-.10,.46,.04)],'hips')
A=bpy.data.objects.new('DeltaRig',bpy.data.armatures.new('DeltaRig'));S.collection.objects.link(A)
bpy.context.view_layer.objects.active=A;bpy.ops.object.mode_set(mode='EDIT')
for n,(h,t,p) in B.items():
    e=A.data.edit_bones.new(n);e.head=h;e.tail=t
    if p:e.parent=A.data.edit_bones[p]
bpy.ops.object.mode_set(mode='OBJECT')
def auto(o):
    bpy.ops.object.select_all(action='DESELECT');o.select_set(True);A.select_set(True);bpy.context.view_layer.objects.active=A
    bpy.ops.object.parent_set(type='ARMATURE_AUTO')
    return sum(1 for v in o.data.vertices if not any(g.weight>1e-4 for g in v.groups)),len(o.data.vertices)
# proxy
p=m.copy();p.data=m.data.copy();S.collection.objects.link(p);p.data.materials.clear()
r=p.modifiers.new('r','REMESH');r.mode='VOXEL';r.voxel_size=.018
bpy.ops.object.select_all(action='DESELECT');p.select_set(True);bpy.context.view_layer.objects.active=p;bpy.ops.object.modifier_apply(modifier='r')
unweighted,total=auto(p)
if unweighted: raise RuntimeError(f'{unweighted}/{total} proxy vertices have no weight')
print(f'[rig] proxy vertices weighted: {total}')
# transfer nearest-surface
for g in p.vertex_groups: m.vertex_groups.new(name=g.name)
t=m.modifiers.new('t','DATA_TRANSFER');t.object=p;t.use_vert_data=True;t.data_types_verts={'VGROUP_WEIGHTS'};t.vert_mapping='POLYINTERP_NEAREST'
t.layers_vgroup_select_src='ALL';t.layers_vgroup_select_dst='NAME'
bpy.ops.object.select_all(action='DESELECT');m.select_set(True);bpy.context.view_layer.objects.active=m;bpy.ops.object.modifier_apply(modifier='t')
bpy.ops.object.vertex_group_limit_total(group_select_mode='ALL',limit=4);bpy.ops.object.vertex_group_normalize_all(group_select_mode='ALL',lock_active=False)
missing=sum(1 for v in m.data.vertices if not any(g.weight>1e-4 for g in v.groups))
if missing: raise RuntimeError(f'{missing} model vertices have no weight after transfer')
bpy.data.objects.remove(p);m.parent=A;x=m.modifiers.new('a','ARMATURE');x.object=A
LAT=Vector((.99,-.135,0)).normalized();UP=Vector((0,0,1))
def rot(n,deg,ax=LAT):
    b=A.pose.bones[n];b.rotation_mode='QUATERNION';R=b.bone.matrix_local.to_quaternion()
    b.rotation_quaternion=R.inverted()@Quaternion(ax,math.radians(deg))@R
def move(v): b=A.pose.bones['hips'];b.location=b.bone.matrix_local.to_3x3().inverted()@Vector(v)
def clear():
    for b in A.pose.bones:b.rotation_mode='QUATERNION';b.rotation_quaternion=(1,0,0,0);b.location=(0,0,0)
def walk(u):
    clear()
    for t,ph in dict(hl=0,fl=.25,hr=.5,fr=.75).items():
        a=2*math.pi*(u+ph);sw=max(0,math.cos(a)) # forward swing when d/dt>0
        U,L,P=(F if t[0]=='f' else H)
        rot(f'{U}_{t}',-20*math.sin(a)); 
        k=34*sw
        if t[0]=='f': rot(f'{L}_{t}',k);rot(f'{P}_{t}',k*.8)
        else: rot(f'{U}_{t}',-18*math.sin(a)-k*.4);rot(f'{L}_{t}',k*1.1);rot(f'{P}_{t}',-k*.5)
    rot('neck',2*math.sin(4*math.pi*u));move((0,0,.012*math.sin(4*math.pi*u)))
    for i in (1,2,3): rot(f'tail{i}',9*math.sin(2*math.pi*u-i*.5),UP)

S.frame_start=1;S.frame_end=17;S.render.fps=16
for i in range(17):  # frame 17 repeats frame 1 so the loop closes
    walk(i/16)
    for b in A.pose.bones:
        b.keyframe_insert('rotation_quaternion',frame=i+1);b.keyframe_insert('location',frame=i+1)
opt.output.parent.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.usd_export(filepath=str(opt.output.resolve()),export_animation=True,export_armatures=True,
    only_deform_bones=False,export_lights=False,export_cameras=False,export_materials=True,generate_preview_surface=True)
if opt.blend:
    opt.blend.parent.mkdir(parents=True,exist_ok=True);bpy.ops.wm.save_as_mainfile(filepath=str(opt.blend.resolve()))
print(f'[rig] {len(B)} bones, wrote {opt.output.resolve()}')

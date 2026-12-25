"""Rig the bundled Rodin Delta model and bake a looping walk into a new USDZ.

Run from deskpet/ with Blender 5.2+ (its Python needs opencv-python-headless for the eyelid texture):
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

# ---- face: jaw and eyelids -------------------------------------------------
# The head is turned in the source scan, so face coordinates are (u forward, l left, v up)
# around FACE_O. The mouth is modelled open; +angle on the jaw's hinge closes it.
FU=Vector((-.87,-.49,0)).normalized();FV=Vector((0,0,1));FL=FV.cross(FU);FACE_O=Vector((-.2,-.76,1.27))
def face_point(u,l,v): return FACE_O+FU*u+FL*l+FV*v
def smooth(x): x=min(1,max(0,x));return x*x*(3-2*x)
def poly(pts,u):
    if u<=pts[0][0]: return pts[0][1]
    for (a,x),(b,y) in zip(pts,pts[1:]):
        if u<=b: return x+(y-x)*(u-a)/(b-a)
    return pts[-1][1]
UPPER=[(-.07,.02),(.01,.025),(.02,.02),(.045,.012),(.06,.003),(.08,-.012),(.11,-.028),(.2,-.075)] # between tongue and upper teeth
def jaw_weight(u,l,v):
    if u<-.08 or v<-.2: return 0
    soft=.003+.045*smooth((.03-u)/.09)
    return smooth((poly(UPPER,u)-v)/soft/2+.5)*smooth((u+.075)/.09)*smooth((.135-abs(l))/.045)*smooth((v+.165-.6*min(0,u))/.02)
EYES={ # name: (centre, view direction, opening half size, opening centre offset, closed-line corners/sag), offsets along (right, up) in the view
 'lid_r':((.041,-.094,.167),(.6,-.8,0),(.0325,.0195),(.0035,.0075),((-.030,.003),(.030,.001),-.0065)),
 'lid_l':((.041,.094,.167),(.6,.8,0),(.0325,.0185),(-.0105,.0095),((-.036,.005),(.026,.006),-.0065))}
LID_OUT=.03
def skull_weight(u,l,v): # the face and ears follow the head bone alone
    return max(smooth((u+.13)/.09)*smooth((v+.20-.11*smooth((.06-u)/.09))/.05)*smooth((.24-abs(l))/.06),smooth((v-.10)/.09)*smooth((u+.36)/.14))
def lid_frame(name):
    c,d,*_=EYES[name];d=(FU*d[0]+FL*d[1]+FV*d[2]).normalized();return face_point(*c),d,FV.cross(d).normalized(),FV
def add_face():
    import numpy as np,cv2,tempfile
    from mathutils.interpolate import poly_3d_calc
    bpy.ops.object.select_all(action='DESELECT');bpy.context.view_layer.objects.active=A;bpy.ops.object.mode_set(mode='EDIT')
    def bone(n,h,t,p): e=A.data.edit_bones.new(n);e.head=h;e.tail=t;e.parent=A.data.edit_bones[p]
    bone('jaw',face_point(-.05,0,.02),face_point(.17,0,-.133),'head')
    for n in EYES: c,d,_,_=lid_frame(n);bone(n,c-d*.03,c,'head')
    bpy.ops.object.mode_set(mode='OBJECT')
    J=m.vertex_groups.new(name='jaw');HEAD=m.vertex_groups['head'].index;moved=0
    for vert in m.data.vertices:
        p=vert.co-FACE_O;u,l,v=p.dot(FU),p.dot(FL),p.z
        k=skull_weight(u,l,v)
        if k>1e-3:
            for g in vert.groups: g.weight*=1-k
            old=sum(g.weight for g in vert.groups if g.group==HEAD);m.vertex_groups[HEAD].add([vert.index],old+k,'REPLACE')
        if not(-.08<u<.24 and abs(l)<.14 and -.2<v<.08): continue
        j=jaw_weight(u,l,v)
        if j<1e-3: continue
        for g in vert.groups: g.weight*=1-j
        J.add([vert.index],j,'REPLACE')
        moved+=1
    print(f'[rig] jaw vertices: {moved}')
    # Eyelids: a skin patch per eye, coloured by growing the surrounding coat over the eye.
    img=next(i for i in bpy.data.images if 'diffuse' in (i.name+i.filepath));w,h=img.size
    px=np.empty(w*h*4,'f');img.pixels.foreach_get(px);px=px.reshape(h,w,4)[...,:3]
    layer=m.data.uv_layers[0].data;N=192;HALF=.045;atlas=np.zeros((N,2*N,3),'f');verts=[];faces=[];uvs=[];owner=[]
    for e,name in enumerate(('lid_r','lid_l')):
        c,d,right,up=lid_frame(name);_,_,(a,b),(ox,oy),(p0,p1,sag)=EYES[name]
        X,Y=np.meshgrid((np.arange(N)+.5)/N*2*HALF-HALF,HALF-(np.arange(N)+.5)/N*2*HALF);D=np.zeros((N,N),'f');col=np.zeros((N,N,3),'f')
        for r in range(N):
            for q in range(N):
                o=c+right*float(X[r,q])+up*float(Y[r,q])+d*.3;ok,loc,_,f=m.ray_cast(o,-d)
                if not ok: continue
                pl=m.data.polygons[f];wt=poly_3d_calc([m.data.vertices[i].co for i in pl.vertices],loc)
                uv=sum((layer[i].uv*x for i,x in zip(pl.loop_indices,wt)),Vector((0,0)))
                D[r,q]=(loc-c).dot(d);col[r,q]=px[int(uv.y*h)%h,int(uv.x*w)%w]
        R=np.sqrt(((X-ox)/a)**2+((Y-oy)/b)**2);hole=(R<1.08).astype('u1')
        rgb=cv2.inpaint((col.clip(0,1)*255).astype('u1'),hole,5,cv2.INPAINT_TELEA).astype('f')/255
        soft=np.maximum(cv2.GaussianBlur(rgb,(0,0),9),np.array((.47,.44,.44),'f'));edge=np.clip((1.12-R)/.22,0,1)[...,None];rgb=rgb*(1-edge)+soft*edge
        grain=cv2.GaussianBlur(np.random.default_rng(e).normal(0,1,(N,N)).astype('f'),(0,0),sigmaX=3,sigmaY=.9);rgb+=(grain/grain.std()*.02*hole)[...,None]
        # closed-eye line, drawn from corner to corner with a slight sag, over a soft dark rim
        t=((X-p0[0])/(p1[0]-p0[0])).clip(0,1);line=p0[1]+(p1[1]-p0[1])*t+sag*4*t*(1-t);dist=np.hypot(Y-line,np.maximum(0,np.maximum(p0[0]-X,X-p1[0])))
        half=.0036*(.45+.55*np.sin(np.pi*t));ink=np.clip((half+.0012-dist)/.0016,0,1);rim=.45*np.exp(-(dist/.006)**2)
        rgb=rgb*(1-rim[...,None])*(1-ink[...,None])+np.array((.045,.04,.045),'f')*ink[...,None]
        atlas[:,e*N:(e+1)*N]=rgb.clip(0,1)
        # surface: the hole's depth is smoothed over and bulged; the border dips under the coat
        lo,hi=np.percentile(D[R<1.6],[2,98]);norm=((D.clip(lo,hi)-lo)/(hi-lo)*255).astype('u1')
        dep=cv2.inpaint(norm,hole,9,cv2.INPAINT_TELEA).astype('f')/255*(hi-lo)+lo
        real=D.clip(lo,hi).astype('f');dep=cv2.GaussianBlur(np.maximum(dep,cv2.dilate(real,np.ones((5,5)))),(0,0),7)
        rings,seg=14,40;base=len(verts)
        for i in range(rings+1):
            for k in range(seg):
                rr=1.30*i/rings;th=2*math.pi*k/seg;x=ox+a*rr*math.cos(th);y=oy+b*rr*math.sin(th)
                r=min(N-1,max(0,int((HALF-y)/(2*HALF)*N)));q=min(N-1,max(0,int((x+HALF)/(2*HALF)*N)))
                z=float(dep[r,q])+.0012*(1-smooth((rr-.95)/.35))-.002*smooth((rr-1.0)/.3)
                verts.append(c+right*x+up*y+d*(z-LID_OUT));uvs.append(((e+(x+HALF)/(2*HALF))/2,(y+HALF)/(2*HALF)));owner.append(name)
        for i in range(rings):
            for k in range(seg):
                k2=(k+1)%seg;faces.append((base+i*seg+k,base+(i+1)*seg+k,base+(i+1)*seg+k2,base+i*seg+k2))
    path=Path(tempfile.mkdtemp())/'eyelids.png';cv2.imwrite(str(path),(atlas[...,::-1]*255).astype('u1'))
    data=bpy.data.meshes.new('lids');data.from_pydata(verts,[],faces);layer2=data.uv_layers.new(name=m.data.uv_layers[0].name)
    for lp in data.loops: layer2.data[lp.index].uv=uvs[lp.vertex_index]
    data.polygons.foreach_set('use_smooth',[True]*len(faces))
    mat=bpy.data.materials.new('eyelids');mat.use_nodes=True;nt=mat.node_tree;bs=nt.nodes['Principled BSDF'];tex=nt.nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(path))
    nt.links.new(tex.outputs['Color'],bs.inputs['Base Color']);bs.inputs['Roughness'].default_value=.85;data.materials.append(mat)
    lids=bpy.data.objects.new('lids',data);S.collection.objects.link(lids);lids.matrix_world=m.matrix_world
    for n in EYES: lids.vertex_groups.new(name=n).add([i for i,o in enumerate(owner) if o==n],1,'REPLACE')
    bpy.ops.object.select_all(action='DESELECT');lids.select_set(True);m.select_set(True);bpy.context.view_layer.objects.active=m;bpy.ops.object.join()
add_face()
bpy.ops.object.select_all(action='DESELECT');m.select_set(True);bpy.context.view_layer.objects.active=m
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
print(f'[rig] {len(A.data.bones)} bones, wrote {opt.output.resolve()}')

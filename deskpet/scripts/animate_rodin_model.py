"""Bake Delta's idle, bedtime, sleep, drink, bark and pastime clips for the rigged Rodin model.

Run from deskpet/ with Blender 5.2+:
  blender --background --python scripts/animate_rodin_model.py -- \
      Resources/Delta-Rodin-rigged-walk.usdz Resources/

Writes one Delta-clip-<name>.usdz per clip. Each holds the same skeleton with its
animation and a tiny stand-in mesh; DeskPet plays it on the full rigged model.
Paws are planted with two-bone IK. Poses are absolute model-space rotations relative
to the bind pose, so a planted paw simply keeps the identity. -Y is forward, +Z is up.
"""
import argparse,math,sys
from pathlib import Path
import bpy
from mathutils import Matrix,Quaternion,Vector


LAT=Vector((.99,-.135,0)).normalized();UP=Vector((0,0,1));FWD=UP.cross(LAT)*-1
LEGS={'fl':('upperarm','forearm','paw','chest'),'fr':('upperarm','forearm','paw','chest'),
      'hl':('thigh','shin','foot','hips'),'hr':('thigh','shin','foot','hips')}
I=Quaternion()
def pitch(d): return Quaternion(LAT,math.radians(d))   # + tips the nose down
def yaw(d): return Quaternion(UP,math.radians(d))      # + turns toward the dog's left
def roll(d): return Quaternion(FWD,math.radians(d))

FU=Vector((-.87,-.49,0)).normalized();FL=UP.cross(FU)   # the scan's own head forward / left
FACE=('jaw','lids')   # degrees closed from the modelled open mouth, eyelids 0-1
EYE_DIR={'lid_r':(FU*.6-FL*.8).normalized(),'lid_l':(FU*.6+FL*.8).normalized()};LID_OUT=.03

def frame(d,n):
    d=d.normalized();n=(n-d*n.dot(d)).normalized();return Matrix((d,n,d.cross(n))).transposed()

class Rig:
    def __init__(self,arm):
        self.arm=arm;self.b={x.name:x for x in arm.data.bones}
        self.head={n:x.head_local.copy() for n,x in self.b.items()};self.tail={n:x.tail_local.copy() for n,x in self.b.items()}
        self.order=[x.name for x in arm.data.bones];self.last_hips=I
        global RIG;RIG=self
    def solve(self,p):
        """p: hips offset 'move', rotations by bone, 'legs': {tag:(wrist offset, paw rotation, knee yaw in degrees)}."""
        D={};H={}
        def place(n):
            par=self.b[n].parent
            H[n]=self.head[n]+p.get('move',Vector()) if par is None else H[par.name]+D[par.name]@(self.head[n]-self.head[par.name])
        for n in ('hips','spine','chest','neck','head','tail1','tail2','tail3'):
            place(n);D[n]=p.get(n) or (D[self.b[n].parent.name] if self.b[n].parent else I)
        self.stretch={}
        for t,(u,l,f,_) in LEGS.items():
            u,l,f=(f'{x}_{t}' for x in (u,l,f));off,rot,splay=p.get('legs',{}).get(t,(Vector(),I,0))
            place(u);s=H[u];w=self.head[f]+off
            a=(self.head[l]-self.head[u]);b=(self.head[f]-self.head[l]);la,lb=a.length,b.length
            v=w-s;d=v.length;lim=(la+lb)*.998;self.stretch[t]=d/(la+lb)
            if d>lim: v=v*(lim/d);d=lim
            d=max(d,abs(la-lb)*1.02)
            n0=LAT;n=yaw(splay)@LAT;n=(n-v*(n.dot(v)/v.length_squared)).normalized()
            side=1 if t[0]=='h' else -1                       # knees bend forward, elbows back
            x=(la*la-lb*lb+d*d)/(2*d);h=math.sqrt(max(0,la*la-x*x));vd=v.normalized()
            bend=n.cross(vd)
            if bend.dot(FWD)<0: bend=-bend
            k=s+vd*x+bend*(h*side)
            D[u]=(frame(k-s,n)@frame(a,n0).transposed()).to_quaternion()
            D[l]=(frame(s+vd*d-k,n)@frame(b,n0).transposed()).to_quaternion();D[f]=rot
        return D
    def face(self,p):
        def put(n,rot=I,move=Vector()):
            pb=self.arm.pose.bones[n];pb.rotation_mode='QUATERNION';M=self.b[n].matrix_local;R=M.to_quaternion()
            pb.rotation_quaternion=R.inverted()@rot@R;pb.location=M.to_3x3().inverted()@move
        j=p.get('jaw',0);put('jaw',Quaternion(FL,math.radians(-j)),FU*-.012*max(0,j)/26)
        for n,d in EYE_DIR.items(): put(n,move=d*LID_OUT*p.get('lids',0))
    def apply(self,p):
        self.face(p)
        D=self.solve(p)
        for n in self.order:
            if n in ('jaw','lid_r','lid_l'): continue
            pb=self.arm.pose.bones[n];pb.rotation_mode='QUATERNION';R=self.b[n].matrix_local.to_quaternion()
            par=self.b[n].parent;rel=(D[par.name].inverted()@D[n]) if par else D[n]
            q=R.inverted()@rel@R
            if q.dot(pb.rotation_quaternion)<0:q.negate()
            pb.rotation_quaternion=q;pb.location=(0,0,0)
        hips=self.arm.pose.bones['hips'];M=self.b['hips'].matrix_local;move=p.get('move',Vector())
        if 'turn' in p:   # carry the whole body around a point on the floor
            deg,c=p['turn'];Q=yaw(deg);R=M.to_quaternion();h=self.head['hips'];q=R.inverted()@Q@D['hips']@R
            if q.dot(self.last_hips)<0:q.negate()
            hips.rotation_quaternion=q;move=c+Q@(h+move-c)-h
        if 'root' in p:   # rotate the whole body about the hip joint, which sits at bind + offset
            Q,W=p['root'];R=M.to_quaternion();q=R.inverted()@Q@D['hips']@R
            if q.dot(self.last_hips)<0:q.negate()
            hips.rotation_quaternion=q;move=W
        self.last_hips=hips.rotation_quaternion.copy();hips.location=M.to_3x3().inverted()@move

def lerp(a,b,t):
    """Blend two pose dicts; t may be a float or a function of the key."""
    T=t if callable(t) else (lambda k:t);o={}
    for k in set(a)|set(b):
        if k=='legs':
            o[k]={}
            for g in LEGS:
                x=a.get(k,{}).get(g,(Vector(),I,0));y=b.get(k,{}).get(g,(Vector(),I,0));u=T(g)
                o[k][g]=(x[0].lerp(y[0],u),x[1].slerp(y[1],u),x[2]+(y[2]-x[2])*u)
        elif k in FACE: o[k]=a.get(k,0)+(b.get(k,0)-a.get(k,0))*T(k)
        elif k=='move': o[k]=a.get(k,Vector()).lerp(b.get(k,Vector()),T(k))
        else: o[k]=a.get(k,I).slerp(b.get(k,I),T(k))
    return o

V=Vector
S=lambda x:math.sin(2*math.pi*x)
def ease(x): x=min(1,max(0,x));return x*x*x*(x*(6*x-15)+10)
def win(t,a,b): return ease((t-a)/(b-a))
def bump(t,a,b,c,d): return win(t,a,b)*(1-win(t,c,d))
def tail(amp,ph,lift=0):
    return {f'tail{i}':yaw(amp*(.5+.4*i)*S(ph-.08*i))@pitch(lift*i/3) for i in (1,2,3)}

# Key poses for lying down and getting up: sit, down with the head up, asleep.
SIT=dict(move=V((0,-.09,-.525)),hips=pitch(-36),spine=pitch(-30),chest=pitch(-21),neck=pitch(6),head=pitch(6),jaw=24,
 tail1=pitch(34),tail2=pitch(54),tail3=pitch(62),
 legs=dict(fl=(V(),I,0),fr=(V(),I,0),hl=(V((.05,-.06,-.085)),pitch(-34),14),hr=(V((-.05,-.06,-.085)),pitch(-34),-14)))
DOWN=dict(move=V((0,-.05,-.565)),hips=pitch(-12),spine=pitch(-10),chest=pitch(-2),neck=pitch(12),head=pitch(10),jaw=26,
 tail1=yaw(-8)@pitch(26),tail2=yaw(-22)@pitch(44),tail3=yaw(-40)@pitch(54),
 legs=dict(fl=(V((.03,-.16,-.06)),pitch(-20),4),fr=(V((-.04,-.20,-.06)),pitch(-20),-4),
  hl=(V((.05,-.14,-.075)),pitch(-26),8),hr=(V((-.05,-.12,-.075)),pitch(-26),-8)))
SLEEP=dict(DOWN,move=V((.02,-.05,-.575)),hips=roll(-8)@pitch(-10),spine=roll(-4)@pitch(-7),chest=pitch(4),
 neck=yaw(-4)@pitch(92),head=yaw(4)@roll(-7)@pitch(14),lids=1,
 tail1=yaw(-22)@pitch(27),tail2=yaw(-55)@pitch(44),tail3=yaw(-92)@pitch(50))
DRINK=dict(move=V((0,-.03,-.04)),hips=pitch(5),spine=pitch(9),chest=pitch(17),neck=yaw(10)@pitch(99),head=pitch(50)@yaw(42),**tail(0,0))

def blink(t,*at): return max(bump(t,a,a+.012,a+.02,a+.036) for a in at)
def idle(t):   # 6 s loop: breathing with a light pant, slow wag, blinks, one glance to the side
    b=S(t*2);g=bump(t,.30,.40,.62,.74);n=bump(t,.08,.16,.2,.28)
    return dict(move=V((0,0,.004*(b-1))),spine=pitch(-.5*b),chest=pitch(-.9*b),neck=yaw(6*g)@pitch(-1*b+3*n),
        head=yaw(17*g)@pitch(-1*b+6*n)@roll(5*g),jaw=4+2.5*S(t*12),lids=blink(t,.10,.33,.70),**tail(9,t*6))
def step(p,q,t,lift):   # one paw step: planted, up and over, planted
    u=ease(t);return (p[0].lerp(q[0],u)+V((0,0,lift*math.sin(math.pi*u))),p[1].slerp(q[1],u),p[2]+(q[2]-p[2])*u)
# Going to bed is one continuous motion: drop the nose to one side, follow it round once or
# twice, fold down with the nose still at the floor, rest the head on the paws and doze off.
PAW={'fl':V((.13,-.58,.20)),'fr':V((-.10,-.39,.20)),'hl':V((.36,.48,.20)),'hr':V((-.03,.60,.20))}  # bind wrists and hocks
NOSE=V((-.2,-.76,1.27))+FU*.285+UP*.03
LEAD=.5;TURN=2.45;STRIDES=6;STANCE=.52;FOLD=2.6   # seconds before the first step, per circle, steps per circle, lying down
def bed_seconds(turns): return LEAD+TURN*turns+.25+FOLD
def ramp(x,e): # constant speed with eased ends of width e
    x=min(1,max(0,x));return (x*x/(2*e) if x<e else x-e/2 if x<1-e else 1-e-(1-x)**2/(2*e))/(1-e)
def nose_height(p):
    """Height of the nose for a pose, following only the spine chain."""
    r=RIG;at=r.head['hips']+p['move'];n0='hips'
    for n in ('spine','chest','neck','head'): at=at+p[n0]@(r.head[n]-r.head[n0]);n0=n
    return (at+p['head']@(NOSE-r.head['head'])).z
def bed(s,side,turns):   # side +1 turns to the dog's left, -1 to its right
    move_time=TURN*turns+.25;total=STRIDES*turns;g=ramp((s-LEAD)/move_time,.16/turns);done=LEAD+move_time
    c=V((.10,.02,0))+LAT*(.17*side);G=lambda u:side*360*turns*u
    low=win(s,0,.74);go=win(s,LEAD-.1,LEAD+.4)*(1-win(s,done-.5,done));sweep=S(s/.95)*(1-win(s,done-.2,done+.7));puff=S(s*3.4)*(1-win(s,done,done+1))
    k=1.4 if side>0 else 1   # the scan leans to its right, so bend further to the left
    low_pose=dict(move=V((0,-.02,-.075)),hips=yaw(-8*side)@pitch(6),spine=yaw(6*k*side)@pitch(11),chest=yaw(17*k*side)@pitch(21),
        neck=yaw((35*k+5*sweep)*side)@pitch(99+1.2*puff),head=yaw((46*k+9*sweep)*side)@pitch(43+2.5*puff)@yaw(52),jaw=25,
        tail1=yaw(-7*side),tail2=yaw(-16*side+3*sweep),tail3=yaw(-26*side+5*sweep))
    p=lerp({},low_pose,low);p['jaw']=25*win(s,0,.35);p['move']=p['move']+V((0,0,.010*go*S(g*total*2)))
    now=G(g);p['turn']=(now,c);p['legs']={}
    for leg,phase in dict(hl=0,fl=.25,hr=.5,fr=.75).items():
        if side<0: phase=(phase+.5)%1       # lead with the inside legs
        # Plant m is centred on stride m+phase. Plants at either end are the standing pose, and a
        # swing cut off by the start or the end is squeezed into the walk, so all paws start and finish down.
        clock=g*total;m=math.floor(clock-phase);half=STANCE/2
        def at(m):
            c0=m+phase;return G(0 if c0-half<=.1 else 1 if c0+half>=total-.1 else c0/total)
        start,end=max(0,m+phase+half),min(total,m+1+phase-half)
        w=0 if clock<=start else 1 if clock>=end else (clock-start)/(end-start);A0,A1=at(m),at(m+1)
        yw=A0+(A1-A0)*smooth(w);up=math.sin(math.pi*w)*min(1,abs(A1-A0)/30)
        h=PAW[leg];rel=yw-now;off=c+yaw(rel)@(h-c)-h+V((0,0,.085*up))
        p['legs'][leg]=(off,yaw(rel)@pitch(22*up),rel)
    f=s-(done-.3)            # the body starts to sink during the last step
    if f<=0: return p
    down=dict(DOWN,neck=SLEEP['neck'],head=SLEEP['head'])
    turn=p.pop('turn')
    q=lerp(p,down,lambda key:win(f,*dict(move=(.1,1.75),hips=(0,1.3),hl=(.3,1.25),hr=(.42,1.4),fl=(.75,1.35),fr=(.5,1.1),
        spine=(0,1.35),chest=(0,1.4),neck=(.3,2.0),head=(.3,2.0),tail1=(0,1.1),tail2=(0,1.2),tail3=(0,1.35)).get(key,(.1,1.6))))
    for leg,(a,b) in dict(fl=(.75,1.35),fr=(.5,1.1)).items():   # reach out one paw after the other
        o,r,y=q['legs'][leg];q['legs'][leg]=(o+V((0,0,.045*math.sin(math.pi*win(f,a,b)))),r,y)
    r=lerp(q,SLEEP,lambda key:win(f,1.3,2.35));r['turn']=turn;r['jaw']=26
    # Keep the nose skimming the floor while the shoulders drop.
    want=.105+(nose_height(SLEEP)-.105)*win(f,.4,2.2);keep=win(f,0,.25)*(1-win(f,2.0,2.4))
    if keep>0:
        lo,hi=-70.0,25.0;neck=r['neck']
        for _ in range(24):
            mid=(lo+hi)/2;r['neck']=pitch(mid)@neck
            if nose_height(r)>want: lo=mid
            else: hi=mid
        r['neck']=pitch(lo*keep)@neck
    r['lids']=max(.55*bump(f,1.75,1.85,1.95,2.1),win(f,2.3,2.75));return r
def smooth(x): x=min(1,max(0,x));return x*x*(3-2*x)
def settle(s):   # s in seconds: sit 0-1.1, walk the paws out 1.0-2.3, head down 2.6-3.7
    p=lerp(dict(jaw=25),SIT,lambda k:win(s,*dict(hl=(.1,.9),hr=(.2,1.0),neck=(.3,1.1),head=(.3,1.1)).get(k,(0,1.1))))
    q=lerp(p,DOWN,lambda k:win(s,1.1,2.35))
    F0=SIT['legs'];F1=DOWN['legs']
    if s>1.0:
        half={k:(F0[k][0].lerp(F1[k][0],.5),F0[k][1].slerp(F1[k][1],.35),0) for k in('fl','fr')}
        for k,a in (('fr',1.05),('fl',1.35)):
            q['legs'][k]=step(F0[k],half[k],(s-a)/.42,.05) if s<a+.45 else step(half[k],F1[k],(s-a-.55)/.42,.03)
    at=dict(neck=(2.55,3.7),head=(2.6,3.75),chest=(2.5,3.6),lids=(3.45,3.95))
    r=lerp(q,SLEEP,lambda k:win(s,*at.get(k,(2.3,3.5))))
    r['lids']=max(r['lids'],.0 if s<2.5 else bump(s,2.6,2.68,2.76,2.86));return r
def rest_out(t):   # wakes, lifts the head, sits up and stands: the same path backwards, eyes first
    p=settle(3.8*(1-ease(t)*.55-t*.45));p['lids']=1-win(t,.02,.14);return p
def rest(t):   # 4.4 s breathing loop, asleep
    b=.5-.5*math.cos(2*math.pi*t);p=dict(SLEEP);p['move']=SLEEP['move']+V((0,0,.005*b))
    p['spine']=pitch(-1.3*b)@SLEEP['spine'];p['chest']=pitch(-2.0*b)@SLEEP['chest'];p['neck']=pitch(-.3*b)@SLEEP['neck'];return p
# Asleep on the back: the body rolls over its right side until the belly shows, the head stays
# on its cheek, the paws flop and the hind legs hang loosely bent.
ROLL_SIGN=1 if (Quaternion(FWD,math.radians(90))@V((0,0,-1))).x>0 else -1   # the belly turns toward the dog's left
def rollover(d): return Quaternion(FWD,math.radians(d*ROLL_SIGN))
BELLY_YAW=-60
def face_to(n,u):   # head rotation that points the scanned nose along n with the skull's top toward u
    return (frame(n,u)@frame(FU,UP).transposed()).to_quaternion()
def belly_root(roll_deg,yaw_deg,tilt): return yaw(yaw_deg)@pitch(tilt)@rollover(roll_deg)
_f=yaw(BELLY_YAW)@FWD;_l=yaw(BELLY_YAW)@LAT
BELLY_HEAD=face_to(_f*.45+_l*.85-UP*.10,_f*.85-_l*.45+UP*.30)   # on its right cheek, nose toward the viewer
BELLY=dict(move=V(),hips=rollover(8)@pitch(-4),spine=pitch(-2),chest=rollover(-10)@pitch(4),neck=rollover(-28)@pitch(54),
    tail1=yaw(6)@pitch(48),tail2=yaw(14)@pitch(66),tail3=yaw(22)@pitch(72),jaw=24,lids=1,
    legs=dict(fl=(V((.10,-.04,.24)),pitch(66),20),fr=(V((-.06,-.10,.20)),pitch(52),-10),
        hl=(V((.02,-.02,.27)),yaw(5)@pitch(38),8),hr=(V((-.02,-.06,.31)),yaw(-5)@pitch(30),-8)))
BELLY_AT=V((.27,-.36,0))       # floor position of the hips, keeps the body centred in the window
BELLY_LIFT=[-0.575,-0.569,-0.567,-0.570,-0.571,-0.565,-0.551,-0.532,-0.514,-0.504,-0.507,-0.535,-0.587,-0.645,-0.683,-0.697,-0.702,-0.708,-0.714,-0.715,-0.711,-0.706,-0.702,-0.700,-0.699] # hip height that keeps the lowest point on the floor, sampled over the roll
# The sleeping pose with paw positions measured from the body, so the legs stay tucked while rolling.
TUCKED=dict(SLEEP,move=V(),legs={k:(o-SLEEP['move'],q,y) for k,(o,q,y) in SLEEP['legs'].items()})
def belly_at(u):
    """The roll from asleep (u=0) to belly up (u=1): shoulders lead, hips follow, legs relax last."""
    span=dict(chest=(.02,.62),neck=(.05,.75),spine=(.05,.7),hips=(.15,.85),move=(.05,.7),fl=(.12,.8),fr=(.2,.9),hl=(.4,1),hr=(.3,.95),jaw=(0,.5),lids=(0,.5))
    p=lerp(TUCKED,dict(BELLY,head=I),lambda k:win(u,*span.get(k,(.1,.95))))
    turn=win(u,.04,.92);Q=belly_root(150*turn,BELLY_YAW*win(u,0,.95),-8*win(u,.4,1))
    lead=rollover(26*math.sin(math.pi*win(u,0,.95)));p['chest']=lead@p['chest'];p['neck']=lead@p['neck']
    p['head']=Q.inverted()@SLEEP['head'].slerp(BELLY_HEAD,win(u,.08,.85))
    x=min(1,max(0,u))*(len(BELLY_LIFT)-1);n=min(int(x),len(BELLY_LIFT)-2);z=BELLY_LIFT[n]+(BELLY_LIFT[n+1]-BELLY_LIFT[n])*(x-n)
    where=SLEEP['move'].lerp(BELLY_AT,win(u,0,.95));p['root']=(Q,V((where.x,where.y,z)));return p
def belly(t):   # 8 s loop: slow belly breathing, a dreaming paw flick, a hind leg sways
    b=.5-.5*math.cos(4*math.pi*t);p=belly_at(1);p['legs']=dict(p['legs']);f=bump(t,.34,.36,.37,.40)+.8*bump(t,.41,.43,.44,.47)
    p['spine']=pitch(2.2*b)@p['spine'];p['chest']=pitch(1.4*b)@p['chest']
    for k,amount,a in (('fl',f,-26),('fr',.35*f,-20),('hl',.5*f,14)):
        o,r,y=p['legs'][k];p['legs'][k]=(o+V((0,0,-.012*b))+V((0,-.03,-.02))*amount,pitch(a*amount)@r,y)
    o,r,y=p['legs']['hl'];p['legs']['hl']=(o+V((.02*b,0,-.015*b)),r,y);return p
def belly_in(t):   # rolls over, then wriggles into place
    s=3.4*t;p=belly_at(min(1,s/2.6));w=win(s,2.1,2.5)*(1-win(s,2.8,3.4))*math.sin(2*math.pi*(s-2.1)/.65)
    Q,W=p['root'];p['hips']=yaw(5*w)@p['hips'];p['chest']=yaw(-5*w)@p['chest'];return p
def belly_out(t): return belly_at(1-t)
def lap(p,t):  # the mouth is open at the water and closes on the way up
    a=.5-.5*math.cos(2*math.pi*t);p=dict(p);p['neck']=pitch(-2.2*a)@p['neck'];p['head']=pitch(-4*a)@p['head'];p['jaw']=18-14*a;return p
def drink_in(t): return lerp({},dict(DRINK,jaw=18),lambda k:win(t,.12,1) if k in('neck','head') else win(t,0,.9))
def drink(t):  # 1.6 s loop: four laps
    p=lap(DRINK,t*4);p.update(tail(5,t));return p
def bark(t):   # 1.6 s loop: two barks from a closed mouth, then a pause
    k=lambda a:bump(t,a,a+.05,a+.10,a+.19);d=k(.08)+k(.36);wind=bump(t,.0,.05,.06,.10)+bump(t,.28,.33,.34,.38)
    return dict(move=V((0,-.022*d+.008*wind,-.008*d)),spine=pitch(-1*d),chest=pitch(-1.5*d+1*wind),neck=yaw(5)@pitch(-8*d+3*wind+2),
        head=yaw(12)@pitch(-14*d+5*wind+3),jaw=25-38*d,**tail(7,t*2,-14))
# Small things Delta does when left idle, and tidier ways out of a pose.
def look(y,tilt=0,nod=0):   # turn the head by y (+ is toward the viewer), then tilt it about the nose
    Q=yaw(y);n=Q@FU;return Quaternion(n,math.radians(tilt))@Quaternion(UP.cross(n)*-1,math.radians(-nod))@Q
def headtilt(t):   # 3.6 s: mouth closes, looks at you, tips the head one way and then the other
    s=3.6*t;a=win(s,0,.55)*(1-win(s,2.95,3.55));x=23*win(s,.45,.8)-43*win(s,1.65,2.05)+20*win(s,2.8,3.2);b=S(s/3)
    return dict(neck=yaw(9*a)@roll(.25*x)@pitch(3*a-b),head=look(30*a,x,2*a),chest=pitch(-.7*b),jaw=4*(1-a)+25*a,lids=blink(t,.13,.5,.88),**tail(9,t*3.6*1.0))
def shake(t):   # 1.9 s: a shake that starts at the head and runs out through the tail
    s=1.9*t
    def w(lag,amp): return amp*win(s,.15+lag,.42+lag)*(1-win(s,1.05+lag,1.45+lag))*S((s-lag)*4.6)
    a=win(s,0,.3)*(1-win(s,1.4,1.9))
    return dict(move=V((0,0,-.02*a)),hips=roll(w(.18,5)),spine=roll(w(.13,8)),chest=roll(w(.08,11))@pitch(3*a),neck=roll(w(.04,19))@pitch(16*a),
        head=roll(w(0,25))@pitch(16*a)@yaw(46*a),tail1=yaw(w(.24,16)),tail2=yaw(w(.29,24)),tail3=yaw(w(.34,30)),jaw=4+21*a,lids=win(s,.12,.22)*(1-win(s,1.35,1.5)))
BOW=dict(move=V((0,.10,-.05)),hips=pitch(17),spine=pitch(22),chest=pitch(24),neck=yaw(10)@pitch(2),head=look(28,0,8),
    tail1=pitch(24),tail2=pitch(30),tail3=pitch(26),legs=dict(fl=(V((.01,-.17,-.03)),pitch(-10),0),fr=(V((-.01,-.13,-.03)),pitch(-10),0),hl=(V(),I,0),hr=(V(),I,0)))
def bow(t):   # 4.6 s: walks the paws forward, sinks into a long stretch with a yawn, and comes back up
    s=4.6*t;out=win(s,2.95,4.2)
    d=dict(fl=win(s,.62,1.07),fr=win(s,.36,.81));u=dict(fl=win(s,3.05,3.5),fr=win(s,3.35,3.8))
    p=lerp(dict(jaw=4),dict(BOW,jaw=25),lambda k:d[k]*(1-u[k]) if k in d else win(s,.25,1.45)*(1-out))
    for k in d:
        o,q,y=p['legs'][k];p['legs'][k]=(o+V((0,0,.04*(math.sin(math.pi*d[k])+math.sin(math.pi*u[k])))),q,y)
    y=win(s,1.35,1.85)*(1-win(s,2.6,3.0));p['jaw']=p['jaw']*(1-y)-13*y;p['head']=pitch(-15*y)@p['head'];p['neck']=pitch(-7*y)@p['neck']
    p['chest']=pitch(3*y)@p['chest'];p['lids']=max(win(s,1.45,1.75)*(1-win(s,2.7,2.95)),blink(t,.75));return p
SITTING=dict(SIT,neck=yaw(8)@pitch(6),head=look(26,0,4),jaw=25)
def sit_at(t): return lerp(dict(jaw=4),SITTING,lambda k:win(t,*dict(hl=(.1,.85),hr=(.18,.95),move=(0,.95),hips=(0,.9),neck=(.15,1),head=(.15,1),jaw=(.05,.5)).get(k,(0,1))))
def sit_in(t): return sit_at(t)
def sit_out(t): return sit_at(1-t)
def sit(t):   # 12 s loop: watches you, looks off to the side, tips the head, pants a little, sweeps the tail
    b=.5-.5*math.cos(2*math.pi*t*4);g=bump(t,.22,.27,.42,.47);x=bump(t,.58,.61,.70,.73);pant=bump(t,.76,.80,.94,.98)
    p=dict(SITTING);p['chest']=pitch(-1.1*b)@SIT['chest'];p['neck']=yaw(8-14*g)@pitch(6-.5*b)
    p['head']=look(26-34*g+4*x,15*x,4-.5*b);p['jaw']=25-pant*(17+3*S(t*36));p['lids']=blink(t,.09,.25,.53,.74)
    for i in (1,2,3): p[f'tail{i}']=yaw((3+3*i)*S(t*4-.06*i)*(.35+.65*(1-g)))@SIT[f'tail{i}']
    return p
def drink_out(t):   # 1.5 s: lifts the head from the bowl and licks its lips
    s=1.5*t;p=lerp(dict(DRINK,jaw=18),dict(jaw=4),lambda k:win(s,.05,.85) if k in('neck','head') else win(s,0,1.0))
    p['jaw']=18+7*win(s,0,.3)-21*win(s,1.3,1.5)-12*(bump(s,.5,.6,.64,.76)+bump(s,.84,.94,.98,1.1));return p
# name: (function, seconds, loops)
CLIPS=dict(idle=(idle,6,True),rest=(rest,4.4,True),rest_out=(rest_out,2.0,False),belly_in=(belly_in,3.4,False),belly=(belly,8,True),belly_out=(belly_out,2.2,False),drink_in=(drink_in,1.0,False),drink=(drink,1.6,True),drink_out=(drink_out,1.5,False),tilt=(headtilt,3.6,False),shake=(shake,1.9,False),stretch=(bow,4.6,False),
    sit_in=(sit_in,1.3,False),sit=(sit,12,True),sit_out=(sit_out,1.2,False),bark=(bark,1.6,True))
for _side,_word in ((1,'left'),(-1,'right')):
    for _turns in (1,2):
        CLIPS[f'bed_{_word}_{_turns}']=((lambda t,a=_side,n=_turns:bed(t*bed_seconds(n),a,n)),bed_seconds(_turns),False)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('rigged',type=Path);ap.add_argument('outdir',type=Path)
    opt=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if not opt.rigged.is_file(): ap.error(f'rigged model does not exist: {opt.rigged}')
    bpy.ops.wm.read_factory_settings(use_empty=True);bpy.ops.wm.usd_import(filepath=str(opt.rigged.resolve()))
    scene=bpy.context.scene;arm=next(o for o in bpy.data.objects if o.type=='ARMATURE');mesh=next(o for o in bpy.data.objects if o.type=='MESH')
    # Match the rigged file's node paths (/root/DeltaRig/DeltaRig), which the importer nests one level deeper.
    arm.parent=None
    for o in [o for o in bpy.data.objects if o.type=='EMPTY']: bpy.data.objects.remove(o)
    arm.name=arm.data.name='DeltaRig';mesh.parent=arm;mesh.name='model'
    # Stand-in mesh: one small triangle per bone, so every joint stays bound.
    vs=[];fs=[]
    for b in arm.data.bones:
        i=len(vs);vs+=[b.head_local+Vector(d) for d in ((0,0,0),(.01,0,0),(0,.01,0))];fs.append((i,i+1,i+2))
    data=bpy.data.meshes.new('model');data.from_pydata(vs,[],fs);mesh.data=data;mesh.vertex_groups.clear()
    for i,b in enumerate(arm.data.bones): mesh.vertex_groups.new(name=b.name).add([3*i,3*i+1,3*i+2],1,'REPLACE')
    rig=Rig(arm);scene.render.fps=30;opt.outdir.mkdir(parents=True,exist_ok=True)
    for name,(pose,seconds,_) in CLIPS.items():
        arm.animation_data_clear();n=round(seconds*30);scene.frame_start=1;scene.frame_end=n+1
        action=bpy.data.actions.get('DeltaRigAction')
        if action: bpy.data.actions.remove(action)
        for i in range(n+1):
            rig.apply(pose(i/n))
            for b in arm.pose.bones:
                b.keyframe_insert('rotation_quaternion',frame=i+1);b.keyframe_insert('location',frame=i+1)
        out=opt.outdir/f'Delta-clip-{name}.usdz'
        bpy.ops.wm.usd_export(filepath=str(out.resolve()),export_animation=True,export_armatures=True,only_deform_bones=False,
            export_lights=False,export_cameras=False,export_materials=False)
        print(f'[clip] {name}: {n+1} frames, {seconds}s, wrote {out}')

if __name__=='__main__': main()

"""FR3 forward kinematics and a small studio renderer. No hardware writes."""
import numpy as np
import math,sys
from PyQt5.QtGui import QImage
from pathlib import Path
BASE=Path(sys.executable if getattr(sys,'frozen',False) else __file__).resolve().parent
PI=math.pi
HOME=[0,-.37,0,-2.1,.0,1.68,.79]
LIMITS=[(-2.9007,2.9007),(-1.8361,1.8361),(-2.9007,2.9007),(-3.077,-.1169),(-2.8763,2.8763),(.4398,4.6216),(-3.0508,3.0508)]

def mat(x=0,y=0,z=0,a=0,b=0):
    c,s=math.cos(a),math.sin(a); C,S=math.cos(b),math.sin(b)
    return np.array([[C,-S,0,x],[c*S,c*C,-s,y],[s*S,s*C,c,z],[0,0,0,1.]])
def chain(q,width=68.):
    h=PI/2; ms=[mat()]
    for v,j in zip([(0,0,.333,0),(0,0,0,-h),(0,-.316,0,h),(.0825,0,0,h),(-.0825,.384,0,-h),(0,0,0,h),(.088,0,0,h)],q):
        ms.append(ms[-1]@mat(*v,j))
    hand=ms[-1]@mat(z=.107,b=-PI/4)
    half=width/2000.
    return ms+[hand,hand@mat(y=half,z=.0584),hand@mat(y=-half,z=.0584,b=PI)]

VS="""#version 330
in vec3 p, n, albedo;
uniform mat4 model,view;
uniform vec2 scales;
out vec3 norm,world,base;
void main(){
 vec4 pt=model*vec4(p,1);world=pt.xyz;
 norm=mat3(view)*mat3(model)*n;
 vec3 t=(view*pt).xyz;
 gl_Position=vec4(t.xy*scales,-t.z*.4,1);
 base=albedo;
}"""
FS="""#version 330
in vec3 norm,world,base;
uniform float alpha,flow,plane;
uniform vec3 pulse;
out vec4 frag;
void main(){
 vec3 N=normalize(norm); vec3 V=vec3(0,0,1);
 if(N.z<0.) N=-N;
 vec3 L=normalize(vec3(-0.55,0.85,0.6));
 vec3 R=normalize(vec3(0.8,0.4,-0.35));
 float edge=pow(1.-max(N.z,0.),3.);
 vec3 cyan=vec3(.06,.96,.88);
 vec3 metal=vec3(.13,.17,.235);
 vec3 paint=vec3(.86,.91,.97);
 vec3 col=base.g>.55?paint:metal;
 float light=max(dot(N,L),0.);
 col*=vec3(.37,.46,.56)+vec3(.62,.58,.53)*light+.12*N.y;
 col+=vec3(.15,.3,.54)*max(dot(R,N),0.);
 col+=vec3(.55,.66,.75)*pow(max(dot(N,normalize(V+L)),0.),48.)*.53;
 col+=vec3(.10,.64,.81)*pow(max(dot(N,normalize(R+V)),0.),20.)*.7;
 col+=edge*mix(cyan,vec3(.24,.46,.84),.5+.5*N.y)*.72;
 if(base.r>.8 && base.g<.15) col=mix(cyan,vec3(.7,1.,1.),light*.6);
 col+=cyan*exp(-max(0.,world.z)*21.)*.42;
 if(base.b<0.){
   vec3 tint=abs(base);
   col=tint*(.48+.46*light+.2*N.y)+.14*edge*cyan;
   col+=.32*pow(max(0.,dot(N,normalize(L+V))),42.);
   col+=.24*pow(max(0.,dot(N,normalize(R+V))),22.);
 }
 // A shell of light that travels outwards from the base.
 float band=exp(-pow((length(world)-flow)*7.5,2.));
 col+=pulse*band*(.34+1.5*edge);
 float a=alpha;
 if(plane>-5.) a*=smoothstep(.34,0.,plane-world.z);   // reflection, fading with depth
 if(alpha<.6 && plane<-5.) a*=.35+1.9*edge;           // hologram, bright at its outline
 a=clamp(a,0.,1.);
 frag=vec4(min(col,vec3(1.))*a,a);
}"""

def cup_mesh(rgb):
    # Lathed tapered cup, with a rolled lip and rounded top.
    rings=[(0,0),(34,0),(35,1.4),(35,3),(33.5,5),(26.6,80),(26.3,86),
           (25.5,89),(23,90),(21,90),(19,88.5),(0,88.5)]
    data=[]
    for (r,z),(s,h) in zip(rings,rings[1:]):
        m=math.hypot(h-z,s-r)
        for i in range(56):
            for b,k in ((0,0),(1,0),(1,1),(0,0),(1,1),(0,1)):
                a=math.tau*(i+b)/56;co,si=math.cos(a),math.sin(a)
                rad=(s if k else r)*.001
                data.append([co*rad,si*rad,(h if k else z)*.001,co*(h-z)/m,si*(h-z)/m,(r-s)/m,*rgb])
    return np.array(data,'f')

FLOOR=("""
#version 330
uniform mat4 view;
uniform vec2 scales;
in vec2 p;
out vec2 at;
void main(){vec4 v=view*vec4(p,0.,1.);at=p;gl_Position=vec4(v.x*scales.x,v.y*scales.y,-v.z*.4,1.);}
""","""
#version 330
in vec2 at;
uniform float time;
uniform vec3 tone;
out vec4 frag;
float near(vec2 v,float w){vec2 d=abs(fract(v-.5)-.5)/fwidth(v);return max(1.-smoothstep(w,w+1.,d.x),1.-smoothstep(w,w+1.,d.y));}
float hash(float n){return fract(sin(n*127.1)*43758.5453);}
void main(){
 // Grid on the floor, metres. Lights run along its lines and waves leave the base.
 float far=length(at-vec2(.35,0.)),fade=pow(clamp(1.-far/1.75,0.,1.),1.4);
 float a=near(at*10.,.15)*.30+near(at*2.,.35)*.34;vec3 col=vec3(.31,.60,.95)*a;
 if(time>0.){
  for(int k=0;k<2;k++){
   vec2 v=k==0?at:at.yx;float row=floor(v.y*5.+.5),d=abs(v.y*5.-row)/fwidth(v.y*5.),h=hash(row+k*31.);
   float s=fract(v.x*.33*(h>.5?1.:-1.)-time*(.05+.07*h)+h*7.);
   col+=vec3(.36,.86,1.)*(1.-smoothstep(.5,2.,d))*pow(s,26.)*step(.35,h)*1.25;
  }
  for(int k=0;k<3;k++){float s=fract(time*.13+k/3.),r=.17+s*1.25;col+=tone*exp(-pow((length(at)-r)/(.006+.02*s),2.))*.55*pow(1.-s,1.5);}
 }
 col*=fade;float o=clamp(max(col.r,max(col.g,col.b)),0.,1.);frag=vec4(min(col,vec3(o)),o);
}
""")

def block(x,y,lo,hi,rgb):
    """A small box, for the fitted fingertips."""
    v=np.array([[-x,-y,lo],[x,-y,lo],[x,y,lo],[-x,y,lo],[-x*.8,-y*.7,hi],[x*.8,-y*.7,hi],[x*.8,y*.7,hi],[-x*.8,y*.7,hi]]);data=[]
    for f in ((0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)):
        n=np.cross(v[f[1]]-v[f[0]],v[f[2]]-v[f[0]]);n/=np.linalg.norm(n)
        for k in (0,1,2,0,2,3):data.append([*v[f[k]],*n,*rgb])
    return np.array(data,'f')

class Studio:
    def __init__(self):
        import moderngl as gl
        try:self.ctx=gl.create_standalone_context()
        except Exception:self.ctx=gl.create_standalone_context(backend='egl',device_index=1)
        ctx=self.ctx; ctx.enable(gl.DEPTH_TEST)
        self.shader=ctx.program(vertex_shader=VS,fragment_shader=FS)
        self.mesh={}; self.bounds={}
        with np.load(BASE/'assets/fr3.npz') as raw:
            for key,d in raw.items():
                self.bounds[key]=d[::36,:3].astype('f')
                self.mesh[key]=ctx.vertex_array(self.shader,[(ctx.buffer(d.astype('f').tobytes()),'3f 3f 3f','p','n','albedo')])
        self.names=['link'+str(i) for i in range(8)]+['hand','finger','finger']
        for c,rgb in {'红':(1.,.12,-.19),'蓝':(.08,.46,-1.),'绿':(.15,.97,-.51),'其他':(.95,.73,-.40)}.items():
            self.mesh[c]=ctx.vertex_array(self.shader,[(ctx.buffer(cup_mesh(rgb).tobytes()),'3f 3f 3f','p','n','albedo')])
        self.mesh['tip']=ctx.vertex_array(self.shader,[(ctx.buffer(block(.0095,.0045,-.004,.058,(.16,.2,.27)).tobytes()),'3f 3f 3f','p','n','albedo')])
        self.ground=ctx.program(*FLOOR);self.sheet=ctx.vertex_array(self.ground,[(ctx.buffer(np.array([[-1.5,-1.8],[2.2,-1.8],[2.2,1.8],[-1.5,-1.8],[2.2,1.8],[-1.5,1.8]],'f').tobytes()),'2f','p')])
        self.fbo=self.soft=None;self.plain()
    def plain(self):
        for k,v in dict(alpha=1.,flow=-9.,plane=-9.,pulse=(0.,0.,0.)).items():self.shader[k].value=v
    def target(self,w,h):
        ctx=self.ctx
        if not self.fbo or self.fbo.size!=(w,h):
            for f in (self.fbo,self.soft):
                if f:f.release()
            # Without a graphics card smooth edges cost more than half the frame.
            n=1 if 'llvmpipe' in ctx.info['GL_RENDERER'] else min(4,ctx.max_samples)
            self.fbo=ctx.simple_framebuffer((w,h),components=4)
            self.soft=ctx.framebuffer([ctx.renderbuffer((w,h),4,samples=n)],ctx.depth_renderbuffer((w,h),samples=n)) if n>1 else None
        fb=self.soft or self.fbo;fb.use();fb.clear(0,0,0,0,depth=1.)
    def image(self,w,h):
        if self.soft:self.ctx.copy_framebuffer(self.fbo,self.soft)
        return QImage(self.fbo.read(components=4),w,h,w*4,QImage.Format_RGBA8888_Premultiplied).mirrored(False,True)
    def draw(self,key,model):
        self.shader['model'].write(model.T.astype('f').tobytes());self.mesh[key].render()
    def scene(self,q,w,h,az,el,scale,centre,width=68.,cups=(),ghosts=(),flow=-9.,pulse=(0.,0.,0.),table=.095,shine=True,time=0.,tone=(.3,1.,.95)):
        """The arm and solid cups in one fixed frame. scale is pixels per metre, centre the world point in the middle.
        cups and ghosts: (mesh key, lower edge xyz in mm, height in mm, opacity)."""
        gl=self.ctx;x=np.array([-math.sin(az),math.cos(az),0]);z=np.array([math.cos(el)*math.cos(az),math.cos(el)*math.sin(az),math.sin(el)])
        v=np.eye(4);v[:3,:3]=np.stack([x,np.cross(z,x),z]);v[:2,3]=-(v[:3,:3]@np.asarray(centre,float))[:2]
        self.target(w,h);self.plain();u=self.shader
        u['view'].write(v.T.astype('f').tobytes());u['scales'].value=(scale*2/w,scale*2/h)
        ms=chain(q,width);parts=list(zip(ms,self.names))+[(m@mat(z=.045),'tip') for m in ms[9:]]
        def cup(row):
            k,p,tall,_=row;m=mat(*np.asarray(p,float)*.001);m[2,2]=tall/90.;return k if k in self.mesh else '其他',m
        gl.enable(gl.BLEND);gl.blend_func=gl.ONE,gl.ONE_MINUS_SRC_ALPHA
        gl.disable(gl.DEPTH_TEST);g=self.ground
        g['view'].write(v.T.astype('f').tobytes());g['scales'].value=(scale*2/w,scale*2/h);g['time'].value=time;g['tone'].value=tuple(tone);self.sheet.render();gl.enable(gl.DEPTH_TEST)
        if shine:
            # Polished table and floor: the same things once more, upside down and fading.
            for plane,rows,a in ((-.003,[(k,m) for m,k in parts[:4]],.30),(table,[cup(r) for r in cups],.42)):
                flip=np.diag([1.,1.,-1.,1.]);flip[2,3]=2*plane;u['alpha'].value=a;u['plane'].value=plane
                for k,m in rows:self.draw(k,flip@m)
        self.plain();u['flow'].value=flow;u['pulse'].value=tuple(pulse)
        for m,k in parts:self.draw(k,m)
        for r in cups:self.draw(*cup(r))
        for r in ghosts:u['alpha'].value=min(.59,r[3]);self.draw(*cup(r))
        self.plain();gl.disable(gl.BLEND)
        return self.image(w,h)
    def render(self,q,w,h,az,el,zoom,width=68.,objects=None):
        ms=chain(q,width)
        x=np.array([-math.sin(az),math.cos(az),0])
        z=np.array([math.cos(el)*math.cos(az),math.cos(el)*math.sin(az),math.sin(el)])
        rot=np.stack([x,np.cross(z,x),z])
        points=np.concatenate([self.bounds[k]@m[:3,:3].T+m[:3,3] for m,k in zip(ms,self.names)])@rot.T
        v=np.eye(4);v[:3,:3]=rot
        v[:2,3]=-(points.min(0)+points.max(0))[:2]/2
        span=np.ptp(points,axis=0)
        scale=min(.88*h/max(.5,span[1]),.89*w/max(.52,span[0]))*zoom
        if objects:
            v[:2,3]=-(rot@np.array([.33,0,.36]))[:2]
            scale=h*.912*zoom
        self.target(w,h);self.plain()
        self.shader['view'].write(v.T.astype('f').tobytes())
        self.shader['scales'].value=(scale*2/w,scale*2/h)
        for m,key in zip(ms,self.names):
            self.shader['model'].write(m.T.astype('f').tobytes())
            self.mesh[key].render()
        for key,point in (objects or {}).items():
            model=mat(*np.asarray(point)*.001)
            self.shader['model'].write(model.T.astype('f').tobytes())
            self.mesh[key].render()
        image=self.image(w,h)
        def project(p):
            a,b=(v@p)[:2]
            return (w/2+a*scale,h/2-b*scale)
        return image,project([0,0,0,1]),project(ms[8]@[0,0,.1034,1]),scale


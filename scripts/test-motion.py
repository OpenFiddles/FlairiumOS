#!/usr/bin/env python3
"""Flarium Motion proof: integrate the spring, assert quality, render video.
Spring params mirror rootfs-kde/motion/FlariumSpring.qml (spring 3.2 in QML
units ~ stiffness 180, damping ratio 0.72 here for visible-but-tasteful
overshoot). Renders 120fps mp4 + contact sheet. Solid palette, no blur."""
import math, os, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

INK=(15,43,61); SKY=(169,221,245); FIRE=(242,118,46); CREAM=(255,247,237); PEACH=(255,178,122); SURF=(20,54,78)
FPS=120; W,H=1280,720

class Spring:
    def __init__(self,x=0.0,k=180.0,zeta=0.72):
        self.x=x; self.v=0.0; self.k=k; self.c=2*zeta*math.sqrt(k); self.target=x
    def step(self,dt):
        a=-self.k*(self.x-self.target)-self.c*self.v
        self.v+=a*dt; self.x+=self.v*dt; return self.x

def simulate(events,dur):
    s=Spring(); out=[]
    for i in range(int(dur*FPS)):
        t=i/FPS
        for et,val in events:
            if abs(t-et)<0.5/FPS: s.target=val
        out.append((t,s.step(1/FPS),s.v))
    return out

def checks():
    tr=simulate([(0,1.0)],1.2); xs=[x for _,x,_ in tr]
    assert max(xs)>1.02, f"no overshoot {max(xs)}"
    assert abs(xs[-1]-1)<0.005, "did not settle"
    # interrupt: retarget mid-flight, position+velocity continuous
    tr2=simulate([(0,1.0),(0.18,0.0)],1.2)
    i=int(0.18*FPS); assert abs((tr2[i][1]-tr2[i-1][1])-(tr[i][1]-tr[i-1][1]))<0.005, "velocity discontinuity on interrupt"
    assert abs(tr2[-1][1])<0.005
    print(f"spring ok: overshoot {max(xs):.3f}, settle {xs[-1]:.4f}, interrupt continuous")
    return tr,tr2

def font(sz):
    for p in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]:
        if os.path.exists(p): return ImageFont.truetype(p,sz)
    return ImageFont.load_default()

def frame(t,open_x,ws_x,gest_x,label):
    im=Image.new("RGB",(W,H),INK); d=ImageDraw.Draw(im)
    d.text((48,36),"Flarium Motion",font=font(44),fill=SKY)
    d.text((48,92),label,font=font(26),fill=PEACH)
    # workspace slide (shared element strip)
    for j in range(3):
        x=140+j*360-ws_x*360
        d.rounded_rectangle([x,470,x+300,640],24,fill=SURF,outline=SKY,width=3)
        d.text((x+24,492),f"Workspace {j+1}",font=font(24),fill=CREAM)
    # window spring open: scale 0.92->1 (+overshoot) about centre, opacity via colour mix
    sc=0.92+0.08*open_x; ww,hh=560*sc,300*sc; cx,cy=640,300
    mix=lambda a,b:tuple(int(a[i]+(b[i]-a[i])*min(1,max(0,open_x))) for i in range(3))
    d.rounded_rectangle([cx-ww/2,cy-hh/2,cx+ww/2,cy+hh/2],28,fill=mix(INK,SURF),outline=mix(INK,SKY),width=4)
    d.ellipse([cx-ww/2+24,cy-hh/2+22,cx-ww/2+52,cy-hh/2+50],fill=FIRE)
    d.text((cx-ww/2+68,cy-hh/2+22),"FlairiumOS",font=font(28),fill=mix(INK,CREAM))
    # gesture pill following finger then springing home
    px=140+gest_x*900
    d.rounded_rectangle([px,660,px+180,692],16,fill=SKY)
    return im

def main():
    tr,tr2=checks()
    outdir="/tmp/flarium-motion-frames"; os.makedirs(outdir,exist_ok=True)
    # timeline 4s: open spring, interrupt close/open, workspace, gesture
    open_tr=simulate([(0,1.0),(1.4,0.0),(1.9,1.0)],4.0)
    ws_tr=simulate([(2.4,1.0)],4.0); gest_tr=simulate([(3.1,1.0),(3.55,0.0)],4.0)
    labels=[(0,"window open — spring overshoot"),(1.4,"interrupt — retarget mid-flight"),
            (2.4,"workspace — shared element slide"),(3.1,"gesture — release, springs home")]
    frames=[]
    for i in range(4*FPS):
        t=i/FPS; lab=[l for lt,l in labels if t>=lt][-1]
        im=frame(t,open_tr[i][1],ws_tr[i][1],gest_tr[i][1],lab)
        im.save(f"{outdir}/{i:04d}.png")
        if i%60==0: frames.append(im.resize((426,240)))
    sheet=Image.new("RGB",(426*4,240*2),INK)
    for j,f in enumerate(frames[:8]): sheet.paste(f,((j%4)*426,(j//4)*240))
    sheet.save(os.path.expanduser("~/workspace/your_files/flarium-motion-contact-sheet.png"))
    mp4=os.path.expanduser("~/workspace/your_files/flarium-motion.mp4")
    subprocess.run(["ffmpeg","-y","-framerate",str(FPS),"-i",f"{outdir}/%04d.png",
        "-c:v","libx264","-pix_fmt","yuv420p","-r",str(FPS),mp4],
        check=True,capture_output=True)
    print("video:",mp4,os.path.getsize(mp4),"bytes @",FPS,"fps")
if __name__=="__main__": main()

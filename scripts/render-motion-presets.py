#!/usr/bin/env python3
"""Render Flarium Motion preset proof video (60fps) + contact sheet.
Presets mirror rootfs-kde/motion/FlariumMotionPresets.qml. Solid palette;
blur is a transition only (focus arriving), never a resting surface."""
import math, os, subprocess
from PIL import Image, ImageDraw, ImageFont, ImageFilter

INK=(15,43,61); SKY=(169,221,245); FIRE=(242,118,46); CREAM=(255,247,237)
PEACH=(255,178,122); SURF=(20,54,78); SURF2=(29,74,102); MUT=(185,210,224)
W,H,FPS=1280,720,60
SCENE=1.7  # seconds each

def font(sz,bold=True):
    p="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(p,sz) if os.path.exists(p) else ImageFont.load_default()

def spring(t,k=180,zeta=0.72,delay=0.0):
    """Spring 0->1 sampled analytically-ish by integration cache."""
    if t<delay: return 0.0
    x=v=0.0; dt=1/480; c=2*zeta*math.sqrt(k)
    for _ in range(int((t-delay)/dt)):
        a=-k*(x-1)-c*v; v+=a*dt; x+=v*dt
    return x

def ease(t): t=max(0,min(1,t)); return 1-(1-t)**3
def lerp(a,b,t): return a+(b-a)*t
def mix(a,b,t): return tuple(int(lerp(a[i],b[i],max(0,min(1,t)))) for i in range(3))

def base(title,sub,idx):
    im=Image.new("RGB",(W,H),INK); d=ImageDraw.Draw(im)
    d.text((48,34),title,font=font(40),fill=SKY)
    d.text((48,86),sub,font=font(23,False),fill=PEACH)
    for i in range(8):
        cx=48+i*26
        d.ellipse([cx,676,cx+14,690],fill=FIRE if i==idx else SURF2)
    d.text((1040,668),f"{idx+1} / 8",font=font(22),fill=MUT)
    return im,d

def desktop(d,x,y,w,h,scale=1.0,alpha=1.0):
    ww,hh=w*scale,h*scale; cx,cy=x+w/2,y+h/2
    x0,y0=cx-ww/2,cy-hh/2
    d.rounded_rectangle([x0,y0,x0+ww,y0+hh],24,fill=mix(INK,SURF,alpha),outline=mix(INK,SKY,alpha),width=3)
    d.ellipse([x0+ww/2-34,y0+hh/2-70,x0+ww/2+34,y0+hh/2-2],fill=mix(INK,FIRE,alpha))
    d.text((x0+ww/2,y0+hh/2+16),"FlairiumOS",font=font(30),fill=mix(INK,CREAM,alpha),anchor="ma")
    # panel stamps in at bottom
    d.rounded_rectangle([x0+18,y0+hh-58,x0+ww-18,y0+hh-14],14,fill=mix(INK,SURF2,alpha))
    for i,c in enumerate([SKY,FIRE,PEACH,CREAM]):
        px=x0+44+i*54; d.ellipse([px,y0+hh-48,px+24,y0+hh-24],fill=mix(INK,c,alpha))
    d.text((x0+ww-44,y0+hh-50),"11:49",font=font(22),fill=mix(INK,CREAM,alpha),anchor="ra")

def window(d,cx,cy,w,h,title="Store",alpha=1.0):
    d.rounded_rectangle([cx-w/2,cy-h/2,cx+w/2,cy+h/2],24,fill=mix(INK,SURF,alpha),outline=mix(INK,SKY,alpha),width=3)
    d.ellipse([cx-w/2+22,cy-h/2+20,cx-w/2+48,cy-h/2+46],fill=mix(INK,FIRE,alpha))
    d.text((cx-w/2+62,cy-h/2+19),title,font=font(26),fill=mix(INK,CREAM,alpha))
    for i in range(3):
        yy=cy-h/2+84+i*62
        d.rounded_rectangle([cx-w/2+28,yy,cx+w/2-28,yy+44],12,fill=mix(INK,SURF2,alpha))
        d.ellipse([cx-w/2+44,yy+10,cx-w/2+68,yy+34],fill=mix(INK,[SKY,PEACH,CREAM][i],alpha))

def s_boot(t):
    im,d=base("1 · Boot stamp","desktop lands — firm spring, panel follows",0)
    s=spring(t,k=260,zeta=0.78)
    scale=lerp(1.06,1.0,s); dy=lerp(-24,0,s)
    if 0.25<t<0.75:  # impact ring
        r=(t-0.25)*700; a=max(0,1-(t-0.25)*2)
        d.ellipse([640-r,400-r*0.45,640+r,400+r*0.45],outline=mix(INK,SKY,a*0.7),width=3)
    desktop(d,240,150+dy,800,470,scale)
    return im

def s_unblur(t):
    im,d=base("2 · Blur to unblur","focus arriving — transition only, resting state solid + sharp",1)
    layer=Image.new("RGB",(W,H),INK); ld=ImageDraw.Draw(layer)
    window(ld,640,400,720,420,"Notes")
    p=ease(t/0.85); radius=lerp(18,0,p)
    if radius>0.4: layer=layer.filter(ImageFilter.GaussianBlur(radius))
    im.paste(layer,(0,0)); d=ImageDraw.Draw(im)
    d.text((48,34),"2 · Blur to unblur",font=font(40),fill=SKY)
    d.text((48,86),"focus arriving — transition only, resting state solid + sharp",font=font(23,False),fill=PEACH)
    for i in range(8):
        cx=48+i*26; d.ellipse([cx,676,cx+14,690],fill=FIRE if i==1 else SURF2)
    d.text((1040,668),"2 / 8",font=font(22),fill=MUT)
    d.text((640,648),f"blur {radius:.0f}px → 0",font=font(22),fill=MUT,anchor="ma")
    return im

def s_notif(t):
    im,d=base("3 · Notifications","slide + spring overshoot, stack pushes down",2)
    desktop(d,140,150,700,470)
    notes=[("Store","android-runtime ready",0.05),("AirCake","3 updates available",0.55),("Messages","Alyshia: ship it 🔥",1.0)]
    for i,(ttl,body,delay) in enumerate(notes):
        s=spring(t,k=200,zeta=0.68,delay=delay)
        x=lerp(1320,872,s); y=168+i*118+ (12*spring(t,delay=delay+0.4) if i==0 else 0)
        d.rounded_rectangle([x,y,x+360,y+100],18,fill=SURF,outline=SKY,width=2)
        d.ellipse([x+18,y+18,x+50,y+50],fill=FIRE)
        d.text((x+64,y+16),ttl,font=font(24),fill=CREAM)
        d.text((x+64,y+50),body,font=font(19,False),fill=MUT)
    return im

def s_window(t):
    im,d=base("4 · Window open / close","spring open 320ms · close 220ms · interruptible",3)
    desktop(d,240,150,800,470)
    if t<0.95:
        s=spring(t,k=220,zeta=0.70); sc=lerp(0.92,1.0,s); a=min(1,s*1.4)
    else:
        p=ease((t-0.95)/0.38); sc=lerp(1.0,0.94,p); a=1-p
    if a>0.02: window(d,640,385,560*sc,330*sc,"Settings",a)
    return im

def s_workspace(t):
    im,d=base("5 · Workspace","shared-element slide, wallpaper parallax",4)
    s=spring(t,k=170,zeta=0.74,delay=0.15)
    for j in range(3):
        x=240+(j-s)*860
        desktop(d,x,150,800,470)
        d.text((x+400,132),f"Workspace {j+1}",font=font(24),fill=PEACH,anchor="ma")
    return im

def s_launch(t):
    im,d=base("6 · App launch","icon morphs into window — shared element",5)
    desktop(d,240,150,800,470)
    s=spring(t,k=210,zeta=0.70,delay=0.2)
    # icon at dock (288,562) -> window centre (640,375)
    cx,cy=lerp(300,640,s),lerp(565,375,s)
    w,h=lerp(56,620,s),lerp(56,360,s)
    if s<0.55:
        d.rounded_rectangle([cx-w/2,cy-h/2,cx+w/2,cy+h/2],18,fill=FIRE)
        d.text((cx,cy),"S",font=font(30),fill=CREAM,anchor="mm")
    else:
        window(d,cx,cy,w,h,"Store",min(1,(s-0.4)*2))
    return im

def s_lock(t):
    im,d=base("7 · Lock / unlock","sheet springs up with your swipe, desktop already there",6)
    desktop(d,390,130,500,500)
    s=spring(t,k=230,zeta=0.72,delay=0.45)
    y=lerp(130,130-560,s)
    d.rounded_rectangle([390,y,890,y+500],28,fill=SURF2,outline=SKY,width=3)
    d.text((640,y+90),"11:49",font=font(72),fill=CREAM,anchor="ma")
    d.text((640,y+180),"Saturday, December 12",font=font(24,False),fill=SKY,anchor="ma")
    d.rounded_rectangle([560,y+440,720,y+456],8,fill=CREAM)
    return im

def s_setup(t):
    im,d=base("8 · Setup steps","card slides, sidebar indicator springs",7)
    steps=["Language","Network","Prepare","Copy","Make it yours","Desktop","Runtimes","Finish"]
    active=3 if t<0.85 else 4
    s=spring(t if t<0.85 else t-0.85,k=200,zeta=0.72)
    d.rounded_rectangle([180,150,1100,620],24,fill=SURF,outline=SKY,width=3)
    for i,name in enumerate(steps):
        y=185+i*52
        if i==active: d.rounded_rectangle([205,y-6,430,y+38],12,fill=SKY)
        d.text((225,y),name,font=font(23),fill=INK if i==active else MUT)
    dx=lerp(64,0,s); a=min(1,s*1.5)
    d.text((480+dx,200),steps[active],font=font(36),fill=mix(SURF,CREAM,a))
    for i in range(3):
        yy=270+i*86
        d.rounded_rectangle([480+dx,yy,1050+dx,yy+64],14,fill=mix(SURF,SURF2,a),outline=mix(SURF,SKY if i==0 else SURF2,a),width=2)
    d.rounded_rectangle([880,545,1050,595],14,fill=FIRE)
    d.text((965,557),"Continue",font=font(23),fill=CREAM,anchor="ma")
    return im

SCENES=[s_boot,s_unblur,s_notif,s_window,s_workspace,s_launch,s_lock,s_setup]

def main():
    total=int(SCENE*len(SCENES)*FPS)
    mp4=os.path.expanduser("~/workspace/your_files/flarium-motion-presets.mp4")
    proc=subprocess.Popen(["ffmpeg","-y","-f","rawvideo","-pix_fmt","rgb24",
        "-s",f"{W}x{H}","-r",str(FPS),"-i","-","-c:v","libx264","-pix_fmt","yuv420p",
        "-r",str(FPS),"-movflags","+faststart",mp4],stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    sheet_frames=[]
    for i in range(total):
        scene=min(len(SCENES)-1,int(i/(SCENE*FPS))); t=(i-scene*SCENE*FPS)/FPS
        im=SCENES[scene](t)
        if abs(t-(0.32 if scene==1 else 0.62))<0.5/FPS: sheet_frames.append(im.resize((426,240)))
        proc.stdin.write(im.tobytes())
    proc.stdin.close(); proc.wait()
    assert proc.returncode==0
    sheet=Image.new("RGB",(426*4,240*2),INK)
    for j,f in enumerate(sheet_frames[:8]): sheet.paste(f,((j%4)*426,(j//4)*240))
    sp=os.path.expanduser("~/workspace/your_files/flarium-motion-presets-contact-sheet.png")
    sheet.save(sp)
    print("video:",mp4,os.path.getsize(mp4),"bytes",total,"frames @",FPS,"fps")
    print("sheet:",sp,len(sheet_frames),"frames")

if __name__=="__main__": main()

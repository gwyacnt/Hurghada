"""Stream the original video through one local, isolated OpenCV process.

One output frame per decoded source frame. No frame interpolation or audio
synthesis. A new subject is rendered separately, matted and registered to
the source camera. For general edits propagate the edited keyframe's color
residuals with backward optical flow.
"""
from fractions import Fraction
from pathlib import Path
import contextlib
import json
import subprocess
import sys

import cv2
import numpy as np

sys.path.append(str(Path(__file__).resolve().parent))
import person_matte

cv2.setNumThreads(3)

# Keep the isolated worker independent of the desktop Python environment.
_MP4_INPUT=('-max_alloc','134217728','-protocol_whitelist','file',
            '-format_whitelist','mov,mp4,m4a,3gp,3g2,mj2','-f','mov',
            '-probesize','8388608','-analyzeduration','6000000','-max_streams','2',
            '-threads','3','-max_pixels','16777216')


@contextlib.contextmanager
def frames(path, size):
    """Use only the MP4 demuxer. No network protocols or external references."""
    with subprocess.Popen(['ffmpeg','-nostdin','-v','error','-xerror',
            *_MP4_INPUT,'-noautorotate','-i',path,
            '-map','0:v:0','-an','-fps_mode','passthrough','-pix_fmt','bgr24',
            '-threads','2','-f','rawvideo','-'], stdout=subprocess.PIPE) as proc:
        def read():
            pixels=proc.stdout.read(size[0]*size[1]*3)
            if not pixels:
                # A decoder can fail after emitting the advertised frame count.
                # EOF is clean only after FFmpeg exits successfully.
                try:
                    status=proc.wait(timeout=10)
                except subprocess.TimeoutExpired as exc:
                    raise ValueError('The video decoder did not finish.') from exc
                if status:
                    raise ValueError('The video could not be decoded completely.')
                return None
            if len(pixels)!=size[0]*size[1]*3:
                raise ValueError('The video contains an incomplete frame.')
            return np.frombuffer(pixels,np.uint8).reshape(size[1],size[0],3)
        try:
            yield read
        finally:
            proc.stdout.close()
            if proc.poll() is None:proc.kill()


def gray(frame):
    return cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)


class Camera:
    """Track background corners, rejecting independently moving foreground."""
    def __init__(self):
        self.previous=None
        self.matrix=np.eye(3)
        self.points=None
        self.scene=None
        self.before_cut=None

    def check_scene(self,frame,tracked):
        # A hard cut can strand the inserted layer in another scene. Require
        # a large, persistent color change across the frame and lost tracking.
        # A single flash or a locally moving subject should not stop an edit.
        thumb=cv2.resize(frame,(48,32),interpolation=cv2.INTER_AREA)
        hist=cv2.calcHist([thumb],[0,1,2],None,[6,6,6],[0,256,0,256,0,256])
        hist/=hist.sum()
        def changed(scene):
            previous,colors=scene
            return (np.minimum(colors,hist).sum()<.28 and
                    np.median(cv2.absdiff(previous,thumb).max(axis=2))>64)
        if self.before_cut is not None:
            if changed(self.before_cut):
                raise ValueError('The video changes shots. Use one continuous shot for this edit.')
            self.before_cut=None
        elif self.scene is not None and not tracked and changed(self.scene):
            self.before_cut=self.scene
        self.scene=(thumb,hist)

    def track(self,frame,occupied):
        current=gray(frame)
        tracked=False
        if self.previous is not None and self.points is not None:
            pts,ok,_=cv2.calcOpticalFlowPyrLK(self.previous,current,self.points,None,
                                             winSize=(21,21),maxLevel=3)
            if pts is not None and ok.sum()>=8:
                live=ok.ravel()==1
                old,new=self.points[live],pts[live]
                transform,inliers=cv2.estimateAffinePartial2D(old,new,method=cv2.RANSAC,
                                                             ransacReprojThreshold=1.6)
                if (transform is not None and inliers.sum()>=max(7,len(new)*.55)
                        and .93 < np.linalg.det(transform[:,:2]) < 1.07
                        and np.linalg.norm(transform[:,2]) < max(current.shape)*.15):
                    tracked=True
                    # Suppress subpixel codec noise from a locked camera.
                    movement=np.linalg.norm((new-old).reshape(-1,2),axis=1)
                    if np.median(movement)>.12:
                        self.matrix=np.vstack([transform,[0,0,1]])@self.matrix
        self.check_scene(frame,tracked)
        self.previous=current
        self.points=cv2.goodFeaturesToTrack(current,250,.008,7,mask=(occupied<.12).astype('uint8'))
        return self.matrix[:2]


def composite(frame,layer,matte,occupied,matrix):
    h,w=frame.shape[:2]
    packed=np.dstack((layer*matte[:,:,None],matte))
    moved=cv2.warpAffine(packed,matrix,(w,h),flags=cv2.INTER_LINEAR)
    visible=(1.-occupied)[:,:,None]
    alpha=moved[:,:,3:]*visible
    edited=frame*(1.-alpha)+moved[:,:,:3]*visible
    return np.clip(edited+.5,0,255).astype('uint8'),float(alpha.mean())


def usable_motion(spec,models):
    """Find an unintended fade or cut at the end of the generated layer.

    Only the added motion may be retimed. Read one frame at a time, keeping
    just brightness values and end-of-shot face boxes for this preflight.
    """
    count=spec['layerFrames']
    rate=spec['rateRatio']
    used=min(count,int((spec['frames']-1)*rate)+1)
    window=min(used//3,max(1,round(2*float(Fraction(spec['fps']))*rate)))
    start=used-window
    levels=[]
    tail=[]
    with frames(spec['layer'],tuple(spec['layerSize'])) as read:
        for i in range(used):
            frame=read()
            if frame is None:
                raise ValueError('The added subject animation ended early.')
            levels.append(cv2.mean(gray(frame))[0])
            if i>=start:
                tail.append(person_matte.faces(frame,models))
    if not tail:return used
    level=max(1.,float(np.median(levels[:start])))
    anchor=next((boxes[0] for boxes in tail if len(boxes)==1),None)
    if anchor is None:
        raise ValueError('The added person left the shot. Use a portrait with more space around the face.')
    # An intentional fade in the original footage is never examined here.
    fading=levels[-1]<level*.45
    for i in range(used-1,start-1,-1):
        boxes=tail[i-start]
        if len(boxes)!=1 or fading and levels[i]<level*.93:
            continue
        _,_,w,h=boxes[0]
        if .7*anchor[2]<w<1.45*anchor[2] and .7*anchor[3]<h<1.45*anchor[3]:
            # Keep a small margin before a generator's cut to avoid motion blur.
            return max(start,i+1-(1 if i<used-1 else 0))
    raise ValueError('The new animation fades too early. Try a more evenly lit photo.')


class SubjectTrack:
    """Reject abrupt cuts or a second actor in the independently generated layer.

    Hold only that layer through a short detection gap. Never pause or
    discard a source frame. A sustained loss needs another animation.
    """
    def __init__(self,fps):
        self.limit=max(1,int(Fraction(fps)/4))
        self.held=self.gap=0
        self.last=None
        self.box=None

    def select(self,img,boxes):
        valid=len(boxes)==1
        if valid and self.box is not None:
            x,y,w,h=boxes[0]
            a,b,c,d=self.box
            valid=(.72*c<=w<=1.38*c and .72*d<=h<=1.38*d and
                   abs(x+w/2-a-c/2)<c*.38 and abs(y+h/2-b-d/2)<d*.38)
        if valid:
            self.last,self.box,self.gap=img,boxes[0],0
        elif self.last is None:
            raise ValueError('Choose a clear photo of one person facing the camera.')
        else:
            self.gap+=1
            self.held+=1
            if self.gap>self.limit:
                raise ValueError('The new person moved out of view. Retry with a steady, front-facing portrait.')
        return self.last


class Propagation:
    """Warp a change field instead of repeatedly resampling already edited frames."""
    def __init__(self,frame,guide):
        h,w=frame.shape[:2]
        guide=cv2.resize(guide,(w,h),interpolation=cv2.INTER_AREA)
        delta=guide.astype(np.float32)-frame
        magnitude=np.max(np.abs(delta),axis=2)
        weight=np.clip((cv2.GaussianBlur(magnitude,(0,0),1.6)-4.)/13.,0,1)
        if weight.mean()<.001:
            raise ValueError('The editor returned an unchanged frame. Specify a visible change.')
        self.delta=delta*weight[:,:,None]
        self.flow=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        self.previous=None
        self.grid=np.indices((h,w),np.float32)[::-1].transpose(1,2,0).copy()
        self.coords=self.grid.copy()

    def apply(self,frame):
        current=gray(frame)
        if self.previous is not None:
            back=self.flow.calc(current,self.previous,None)
            lookup=self.grid+back
            # A different shot needs a separate keyframe rather than a ghost of the old one.
            match=cv2.remap(self.previous,lookup,None,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
            if cv2.absdiff(current,match).mean()>42:
                raise ValueError('The video changes shots. Use one continuous shot for this edit.')
            self.coords=cv2.remap(self.coords,lookup,None,cv2.INTER_LINEAR,
                                  borderMode=cv2.BORDER_CONSTANT,borderValue=(-1000,-1000))
        self.previous=current
        correction=cv2.remap(self.delta,self.coords,None,cv2.INTER_LINEAR)
        return np.clip(frame+correction+.5,0,255).astype('uint8')


def run(spec):
    size=tuple(spec['size'])
    fps=spec['fps']
    total=spec['frames']
    models=Path(spec['models'])
    actor=spec['kind']=='person'
    camera=Camera()
    area=[]
    with contextlib.ExitStack() as stack:
        source=stack.enter_context(frames(spec['source'],size))
        if actor:
            usable=usable_motion(spec,models)
            rate=spec['rateRatio']
            retimed=usable<=int((total-1)*rate)
            read=stack.enter_context(frames(spec['layer'],tuple(spec['layerSize'])))
            track=SubjectTrack(fps)
            index=-1
        else:
            guide=cv2.imread(spec['layer'])
            if guide is None:raise ValueError('The image editor produced an unreadable guide.')
        args=['ffmpeg','-nostdin','-v','error','-xerror','-f','rawvideo','-pixel_format','bgr24',
              '-video_size','%dx%d'%size,'-framerate',fps,'-i','-',
              *_MP4_INPUT,'-i',spec['source'],'-map','0:v:0']
        if spec['audio']:args+=['-map','1:a:0','-c:a','copy']
        args+=['-map_metadata','-1','-map_chapters','-1','-c:v','libx264','-preset','medium',
               '-threads','4','-pix_fmt','yuv420p','-crf','12','-movflags','+faststart','result.mp4']
        sink=stack.enter_context(subprocess.Popen(args,stdin=subprocess.PIPE))
        for i in range(total):
            frame=source()
            if frame is None:raise ValueError('The original video ended early.')
            if actor:
                target=round(i*(usable-1)/max(1,total-1)) if retimed else int(i*rate)
                while index<target:
                    subject=read()
                    if subject is None:raise ValueError('The added subject animation ended early.')
                    index+=1
                stable=track.select(subject,person_matte.faces(subject,models))
                if i==0:
                    color,mask,meta=person_matte.make_layer(frame,stable,models,spec['side'])
                else:
                    color,mask=person_matte.place_layer(stable,models,meta)
                occupied=person_matte.segment(frame,models)
                output,coverage=composite(frame,color,mask,occupied,camera.track(frame,occupied))
                area.append(coverage)
            else:
                if i==0:transfer=Propagation(frame,guide)
                output=transfer.apply(frame)
            sink.stdin.write(output.tobytes())
            if i%6==0 or i==total-1:print(f'frame {i+1}',flush=True)
        if source() is not None:raise ValueError('The source length changed while editing.')
        sink.stdin.close()
        if sink.wait(timeout=45)!=0:raise ValueError('Could not encode the video edit.')
    if actor and np.percentile(area,10)<.008:
        raise ValueError('The added person is obscured. Use a clearer portrait or a wider shot.')
    print('done '+json.dumps({'frames':total,'side':meta['side'] if actor else None,
                            'retimedSubject':retimed if actor else False,
                            'heldFrames':track.held if actor else 0,
                            'visibleFraction':round(float(np.mean(area)),4) if actor else None}),flush=True)


if __name__=='__main__':
    try:
        run(json.loads(Path('job.json').read_text()))
    except ValueError as exc:
        print('error '+str(exc)[:240],flush=True)
        sys.exit(1)

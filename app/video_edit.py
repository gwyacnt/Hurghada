"""Full-clip editing. Source frames and the original audio stay on this PC."""
from fractions import Fraction
from pathlib import Path
import contextlib
import json
import os
import secrets
import select
import shutil
import signal
import subprocess
import tempfile
import time

import turn_context
import features as f
import media_profiles
import media_render


# Bound MP4 demuxing before any media reaches the model or the compositor.
_MP4_INPUT=('-max_alloc','134217728','-protocol_whitelist','file',
            '-format_whitelist','mov,mp4,m4a,3gp,3g2,mj2','-f','mov',
            '-probesize','8388608','-analyzeduration','6000000','-max_streams','2',
            '-threads','1','-max_pixels','16777216')


def probe(path):
    """Bound decode work and check actual presentation times before generation."""
    def inspect(*args):
        return json.loads(subprocess.check_output(
            ['ffprobe','-v','error',*_MP4_INPUT,*args,'-of','json',path],
            timeout=20,stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL))
    try:
        data=inspect('-show_entries','stream=codec_type,codec_name,duration,width,height,'
                     'avg_frame_rate,r_frame_rate,nb_frames,start_time,time_base,sample_rate,channels:'
                     'stream_side_data=rotation')['streams']
        v,=[s for s in data if s['codec_type']=='video']
        audio=[s for s in data if s['codec_type']=='audio']
        rate=Fraction(v['avg_frame_rate'])
        n=int(v['nb_frames'])
        duration=float(v['duration'])
        w,h=v['width'],v['height']
        if (len(data)!=1+len(audio) or len(audio)>1 or v['codec_name']!='h264'
                or any(s.get('rotation') for s in v.get('side_data_list',[]))
                or not all(abs(float(s.get('start_time',0)))<=.005 for s in data)
                or rate!=Fraction(v['r_frame_rate']) or not 1<=rate<=60 or not 1<=n<=1215
                or not .1<=duration<=20.25 or abs(float(n/rate)-duration)>.005
                or min(w,h)<64 or max(w,h)>1920 or w*h>1920*1080 or w%2 or h%2):
            raise ValueError()
        if audio:
            a=audio[0]
            sample_rate=int(a['sample_rate'])
            # Allow up to two AAC blocks for encoder priming and end padding.
            if (a['codec_name']!='aac' or not 8000<=sample_rate<=192000
                    or not 1<=int(a['channels'])<=8 or not float(a['duration'])>0
                    or abs(float(a['duration'])-duration)>min(.1,2048/sample_rate+.005)):
                raise ValueError()
        # Matching nominal/average rates can hide uneven cadence. The MP4
        # samples arrive in decode order, so sort B-frames by their PTS.
        packets=inspect('-select_streams','v:0','-read_intervals',f'%+#{n+1}',
                        '-show_entries','packet=pts:packet_side_data=')['packets']
        pts=sorted(int(p['pts']) for p in packets)
        tick=Fraction(v['time_base'])
        if (len(pts)!=n or tick<=0 or abs(pts[0]*tick)>.005
                or any(abs((t-pts[0])*tick-i/rate)>min(tick/2,Fraction(1,1000))
                       for i,t in enumerate(pts))):
            raise ValueError()
        return dict(size=(w,h),fps=str(rate),frames=n,audio=bool(audio))
    except (ValueError,TypeError,KeyError,ZeroDivisionError,OverflowError,OSError,subprocess.SubprocessError) as exc:
        raise ValueError('Choose a single shot up to 20 seconds, H.264 MP4, constant frame rate, up to 1080p with optional AAC audio of the same length.') from exc


def audio_digest(path):
    try:
        return subprocess.check_output(['ffmpeg','-nostdin','-v','error','-xerror',
            *_MP4_INPUT,'-i',path,'-map','0:a:0',
            '-c:a','copy','-f','hash','-hash','sha256','-'],timeout=30,stderr=subprocess.DEVNULL)
    except (OSError,subprocess.SubprocessError) as exc:
        raise ValueError('The original soundtrack could not be verified.') from exc


def _worker(temp,spec,job,notify):
    """Never pass user or model text to the worker or a shell."""
    (temp/'job.json').write_text(json.dumps(spec))
    args=[f.ROOT/'portrait-venv/bin/python','-BI',f.ROOT/'video_edit_worker.py']
    deadline=time.monotonic()+1800
    report=None
    problem='Could not process the full video. Check your installation with ./setup.'
    with subprocess.Popen(args,cwd=temp,start_new_session=True,umask=0o077,bufsize=0,
                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        try:
            while True:
                media_render.check(job)
                if time.monotonic()>=deadline:
                    raise ValueError('Video compositing timed out.')
                if not select.select([proc.stdout],[],[],.2)[0]:continue
                event=proc.stdout.readline(1024).decode('utf-8','replace').strip()
                if not event:break
                if event.startswith('error '):problem=event[6:]
                if event.startswith('frame '):
                    notify(f"Editing frame {int(event[6:])} of {spec['frames']}")
                if event.startswith('done '):report=json.loads(event[5:])
            if proc.wait(timeout=5) or not report or report.get('frames')!=spec['frames']:
                raise ValueError(problem)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(problem) from exc
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):os.killpg(proc.pid,signal.SIGKILL)
    return report


def composite(source,layer,kind,side,output,job,notify):
    """Encode the changed picture stream and remux the unmodified AAC packets."""
    source,layer=map(f.allowed_file,(source,layer))
    poster=output.with_suffix('.jpg')
    if (kind not in ('person','propagate') or side not in ('left','right','auto')
            or output.parent!=f.GENERATED or output.suffix!='.mp4'
            or any(os.path.lexists(p) for p in (output,poster))):
        raise ValueError('Invalid video edit inputs.')
    media_render.check(job)
    settings=probe(source)
    spec=dict(settings,source=str(source),layer=str(layer),kind=kind,side=side,models=str(media_profiles.folder()))
    if kind=='person':
        person=probe(layer)
        spec.update(layerSize=person['size'],layerFrames=person['frames'],
                    rateRatio=float(Fraction(person['fps'])/Fraction(settings['fps'])))
    if shutil.disk_usage(f.GENERATED).free<2*1024**3:
        raise ValueError('Free 2 GiB on the application drive before editing.')
    with tempfile.TemporaryDirectory(dir=f.GENERATED,prefix='.video-edit-') as name:
        temp=Path(name)
        report=_worker(temp,spec,job,notify)
        result=temp/'result.mp4'
        notify('Checking frame count, timing and original audio')
        if probe(result)!=settings:
            raise ValueError('The edited video did not preserve the source timing or format.')
        if settings['audio'] and audio_digest(source)!=audio_digest(result):
            raise ValueError('The original audio changed. The edit was discarded.')
        media_render.run(['ffmpeg','-nostdin','-v','error','-xerror',*_MP4_INPUT,'-i','result.mp4',
                          '-frames:v','1','-q:v','2','-update','1','poster.jpg'],
                         temp,job,30,'Could not create the video preview.')
        media_render.check(job)
        (temp/'poster.jpg').replace(poster)
        try:
            result.replace(output)
        except BaseException:
            poster.unlink(missing_ok=True)
            raise
        return dict(report,fps=settings['fps'],audioCopied=settings['audio'],method=kind)


def prepare(flow):
    """Inspect this branch's MP4, independent of any previous preview image."""
    flow.source=flow.clip.source()
    info=probe(flow.source)
    flow.info=info
    w,h=info['size']
    flow.shape='landscape' if w/h>1.2 else 'portrait' if w/h<.83 else 'square'
    if not (f.ROOT/'portrait-venv/bin/python').is_file():
        raise ValueError('Run ./setup with both image and video support to enable full-clip editing.')
    if flow.method=='person':
        if len(flow.images)!=1:raise ValueError('Choose one new photo to add a person.')
        if not (media_profiles.folder()/'modnet.onnx').is_file():
            raise ValueError('The local person model is missing. Run ./setup to install it.')
    elif 'edit' not in flow.cache:
        # Use the actual first frame to guide the image editor only. The video
        # compositor subsequently decodes the complete source independently.
        frame=f.GENERATED/('Guide-'+secrets.token_hex(16)+'.png')
        flow.new.append(frame)
        media_render.run(['ffmpeg','-nostdin','-v','error','-xerror',*_MP4_INPUT,'-i',flow.source,'-frames:v','1','-update','1',frame],
                         f.GENERATED,flow.job,30,'Could not read the initial scene.')
        flow.plan['still']=turn_context.instructions(flow.clip,len(flow.images),flow.text)[0]
        flow.images.append(frame)
    else:
        flow.images=[flow.cache['edit'][0]]
    flow.flow.end(detail=f"{info['frames']} frames · "+('Original audio' if info['audio'] else 'Silent'))


def subject_settings(flow):
    """Render only the new person. Neither sound nor old motion is regenerated."""
    import chat
    duration=flow.info['frames']/Fraction(flow.info['fps'])
    seconds=next((x for x in media_profiles.DURATIONS if x>=duration),20)
    engine='ltx-open' if flow.profile=='unrestricted' else 'ltx'
    q=dict(video=True,picture=False,_modelProfile=flow.profile,_mediaSource=True,
           videoShape=chat._source_image({'path':str(flow.images[0])})[1],videoSeconds=seconds,
           videoEngine=engine,videoSound='silent')
    if 'promptMode' in flow.d:q['promptMode']=flow.d['promptMode']
    previous=flow.settings.get('subject',{})
    if previous:q['retry']=True
    media_profiles.resolve(flow.c,q,previous)
    flow.settings['subject']={k:q[k] for k in ('videoSeconds','videoEngine','videoSound','promptMode')}
    q['text']=('Animate only the one person in this photo. Keep the same face, clothing, scale and framing. '
               'Natural small movements, blinking and breathing, fixed camera. Keep the background still. '
               'Only perform the new person’s part of this direction. The other people and scene are composed separately.\n'
               +flow.text)
    return q

"""Generate timed picture and sound together with a local LTX-2.3 checkpoint."""
import json
from pathlib import Path
import shutil
import subprocess

import features as f
import media_profiles as profiles
import media_render as render_tools

# Each spatial dimension must be divisible by 32. An LTX sequence has 8n+1
# frames. Drop the shared endpoint after decoding to get exactly N seconds.
SIZES = {'landscape': (512,288), 'portrait': (288,512), 'square': (384,384)}
FPS = 24
SAMPLING = '1,0.99375,0.9875,0.98125,0.975,0.909375,0.725,0.421875,0'
INTERMEDIATE = 'rendered.avi'


def renderer(engine, size, seconds, sound, source):
    model, text, projection, decoder, audio = profiles.files(engine)
    args = render_tools.command(size) + ['-M','vid_gen','--diffusion-model',model,'--llm',text,
            '--embeddings-connectors',projection,'--vae',decoder,'--sampling-method','euler',
            '--steps','8','--sigmas',SAMPLING,'--video-frames',str(seconds*FPS+1),'--fps',str(FPS),
            '--attn-type','flash','--vae-tiling','--vae-tile-size','288x288' if min(size)==288 else '256x256','--vae-tile-overlap','0.125',
            # The pinned CLI returns before saving audio for a numbered PNG
            # pattern. Use its native AVI muxer to keep the PCM track intact.
            '--temporal-tiling','--compression-quality','100','-o',INTERMEDIATE]
    if sound=='generated':args+=['--audio-vae',audio]
    if source:args+=['--init-img','source.png','--strength','1']
    return args


def probe(path):
    try:
        raw = subprocess.check_output(['ffprobe','-v','error',
            '-show_entries','stream=codec_type,codec_name,duration,width,height,pix_fmt,nb_frames,avg_frame_rate',
            '-of','json',path], timeout=30, stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return json.loads(raw)['streams']
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        raise ValueError('The video or its sound could not be decoded.') from error


def check_audio(path,seconds):
    # AVI can omit stream duration for PCM. Count the decoded samples instead.
    # Limit the pipe output even if a damaged intermediate has bogus timestamps.
    try:
        signal=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-xerror','-i',path,
             '-map','0:a:0','-t',str(seconds+1),'-ac','1','-ar','8000','-f','s16le','-'],
             timeout=35,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except (OSError,subprocess.SubprocessError) as error:
        raise ValueError('Cannot read the generated audio track.') from error
    if abs(len(signal)/16000-seconds)>.5:
        raise ValueError('The generated audio did not match the scene duration.')
    if max(map(abs,memoryview(signal).cast('h')))<10:
        raise ValueError('The generated track was silent. Try describing the sounds in the scene.')


def validate(path,size,seconds,sound):
    streams=probe(path)
    try:
        video,=[s for s in streams if s['codec_type']=='video']
        audio=[s for s in streams if s['codec_type']=='audio']
        ok=(len(streams)==1+len(audio) and video['codec_name']=='h264' and video['pix_fmt']=='yuv420p'
            and (video['width'],video['height'])==size and video['avg_frame_rate']==f'{FPS}/1'
            and int(video['nb_frames'])==seconds*FPS and abs(float(video['duration'])-seconds)<.02)
        if sound=='generated':
            ok=ok and len(audio)==1 and audio[0]['codec_name']=='aac' and abs(float(audio[0]['duration'])-seconds)<.05
        else:ok=ok and not audio
    except (TypeError,KeyError,IndexError,ValueError):ok=False
    if not ok:raise ValueError('The generated MP4 was incomplete or out of sync.')


def encode(temp,size,job,seconds,sound):
    path=temp/INTERMEDIATE
    if path.is_symlink() or not path.is_file():
        raise ValueError('The model did not return a video.')
    streams=probe(path)
    video=[s for s in streams if s.get('codec_type')=='video']
    audio=[s for s in streams if s.get('codec_type')=='audio']
    if (len(video)!=1 or (video[0].get('width'),video[0].get('height'))!=size
            or video[0].get('avg_frame_rate')!=f'{FPS}/1'
            or video[0].get('nb_frames')!=str(seconds*FPS+1)):
        raise ValueError('The video model returned an incomplete sequence.')
    args=['ffmpeg','-nostdin','-v','error','-xerror','-i',INTERMEDIATE,'-map','0:v:0']
    if sound=='generated':
        if len(audio)!=1:
            raise ValueError('The model did not return generated audio. No silent replacement was saved.')
        check_audio(path,seconds)
        args+=['-map','0:a:0','-af','apad','-ar','48000','-c:a','aac','-b:a','192k']
    else:args+=['-an']
    args+=['-map_metadata','-1','-t',str(seconds),'-vf','scale=out_range=tv,format=yuv420p','-color_range','tv',
           '-c:v','libx264','-threads','5','-preset','medium',
           '-crf','16','-pix_fmt','yuv420p','-movflags','+faststart','clip.mp4']
    render_tools.run(args,temp,job,300,'Could not encode the video. Check FFmpeg, H.264 and AAC support.')
    validate(temp/'clip.mp4',size,seconds,sound)
    render_tools.run(['ffmpeg','-nostdin','-v','error','-xerror','-i','clip.mp4','-frames:v','1',
                      '-q:v','2','-update','1','poster.jpg'],temp,job,30,'Could not create the video preview.')


def render(prompt,shape,output,notify,job,*,engine,seconds,sound,source=None):
    if engine not in ('ltx','ltx-open') or shape not in SIZES or type(seconds) is not int or seconds not in profiles.DURATIONS or sound not in profiles.SOUNDS:
        raise ValueError('Invalid audiovisual settings.')
    if not profiles.installed(engine):raise ValueError('This LTX model is not ready. Check its drive or rerun setup.')
    output=Path(output)
    poster=output.with_suffix('.jpg')
    if output.parent.resolve()!=f.GENERATED.resolve() or output.suffix!='.mp4' or any(p.exists() or p.is_symlink() for p in (output,poster)):
        raise ValueError('Choose an unused video output in generated files.')
    size=SIZES[shape]
    f.GENERATED.mkdir(parents=True,exist_ok=True,mode=0o700)
    if shutil.disk_usage(f.GENERATED).free < 2*1024**3:raise ValueError('Free 2 GiB on the application drive before rendering.')
    try:
        with render_tools.session(prompt,notify,job) as temp:
            if source:render_tools.prepare_image(source,temp/'source.png',video_size=size)
            label=profiles.VIDEO_NAMES[engine]
            notify(('Animating' if source else 'Creating')+f' {seconds} s with {label}…')
            args=renderer(engine,size,seconds,sound,source)
            render_tools.run(args,temp,job,10800,'LTX generation failed. Check free memory and the model files.',notify)
            notify('Encoding picture and sound…' if sound=='generated' else 'Encoding the silent clip…')
            encode(temp,size,job,seconds,sound)
            render_tools.check(job)
            (temp/'poster.jpg').replace(poster)
            (temp/'clip.mp4').replace(output)
        return output
    except Exception:
        output.unlink(missing_ok=True)
        poster.unlink(missing_ok=True)
        raise

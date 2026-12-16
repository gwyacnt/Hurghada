"""Private, bounded previews of the current turn's local media attachment."""
from __future__ import annotations

import base64
import io
import json
import math
from pathlib import Path
import wave
from typing import NamedTuple

import features as f
import localtools


class Preview(NamedTuple):
    transcript: str
    images: list[str]
    notice: str


_EXTENSIONS = frozenset('aac aiff aif amr flac m4a m4b mp3 oga ogg opus wav wave wma '
                        '3gp 3g2 avi flv m4v mkv mov mp4 mpeg mpg mts m2ts ogv ts webm wmv'.split())
# No playlist, concatenation, image sequence, capture device or network demuxers.
_FORMATS = ('aac,aiff,amr,asf,avi,flac,flv,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,'
            'mp3,mpeg,mpegts,ogg,wav')
_INPUT = ('-v','error','-max_alloc','134217728','-protocol_whitelist','fd',
          '-format_whitelist',_FORMATS,'-probesize','8388608','-analyzeduration','6000000',
          '-threads','1','-max_pixels','16777216')
# The sandbox supplies one read-only, seekable descriptor. It mounts no user files.
_DESCRIPTOR = ('-fd','0','-i','fd:')
_WORKER = ('-nostdin','-filter_threads','1','-filter_complex_threads','1',*_INPUT)
_SECONDS = 180
_UNAVAILABLE = (OSError, RuntimeError, ValueError, TypeError, KeyError, IndexError, OverflowError)


def supported(name, mime):
    suffix=Path(name or '').suffix.lower().lstrip('.')
    # A .ts TypeScript file is text unless the upload was identified as a video stream.
    return (mime or '').lower().startswith(('audio/','video/')) or (suffix in _EXTENSIONS and suffix!='ts')


def _duration(value):
    try: number=float(value)
    except (ValueError,TypeError,OverflowError):return 0
    return number if math.isfinite(number) and 0<number<=604800 else 0


def _check(job):
    if job.get('cancel'):raise InterruptedError()


def _decode(path, args, limit):
    return localtools._sandbox('ffmpeg',files={'source':path},args=(*_WORKER,*args),
                               timeout=12,max_output=limit)


def _audio(path,index):
    pcm=_decode(path,(*_DESCRIPTOR,'-t',str(_SECONDS),'-map',f'0:{index}','-vn','-sn','-dn',
                      '-ac','1','-ar','16000','-threads','1','-c:a','pcm_s16le','-f','s16le','pipe:1'),
                _SECONDS*32000+65536)[:_SECONDS*32000]
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as out:
        out.setparams((1,2,16000,0,'NONE','not compressed'))
        out.writeframes(pcm)
    return buffer.getvalue(),len(pcm)/32000


def _frame(path,index,at):
    # Resize within the worker. Pixel data crosses the boundary only as a small JPEG.
    scale="scale='min(768,iw)':'min(768,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    data=_decode(path,('-ss',f'{at:.3f}',*_DESCRIPTOR,'-map',f'0:{index}','-an','-sn','-dn',
                       '-frames:v','1','-vf',scale,'-threads','1','-c:v','mjpeg','-q:v','3',
                       '-f','image2pipe','pipe:1'),2*1024**2)
    if not (data.startswith(b'\xff\xd8') and data.endswith(b'\xff\xd9')):
        raise ValueError('Missing video frame')
    return 'data:image/jpeg;base64,'+base64.b64encode(data).decode('ascii')


def preview(path, *, frames, budget, job):
    """Inspect one user-selected file, without saving transcripts or decoded frames."""
    _check(job)
    job['stage']='Checking the local media file'
    try:
        probe=localtools._sandbox('ffprobe',files={'source':path},timeout=7,max_output=65536,
             args=(*_INPUT,'-show_entries','stream=index,codec_type,duration:stream_disposition=attached_pic:format=duration',
                   '-of','json',*_DESCRIPTOR))
        info=json.loads(probe)
        streams={}
        for stream in info['streams']:
            if not isinstance(stream,dict) or type(stream.get('index')) is not int or not 0<=stream['index']<256:continue
            if stream.get('codec_type')=='video' and stream.get('disposition',{}).get('attached_pic'):continue
            streams.setdefault(stream.get('codec_type'),stream)
        duration=_duration(info.get('format',{}).get('duration'))
    except InterruptedError:raise
    except _UNAVAILABLE:
        return Preview('',[],'The media could not be decoded safely. No speech or video frames were read.')
    images=[]
    notes=[]
    text=''
    if 'video' in streams:
        video=streams['video']
        length=_duration(video.get('duration')) or duration
        if frames>0:
            job['stage']='Sampling video frames locally'
            times=([length*.25,length*.75] if frames>=2 else [length*.5]) if length else [0]
            sampled=[]
            for at in times:
                _check(job)
                try:frame=_frame(path,video['index'],at)
                except InterruptedError:raise
                except _UNAVAILABLE:continue
                images.append(frame)
                sampled.append(f'{at:.2f} s')
            if sampled:
                notes.append('Only still frames near '+', '.join(sampled)+' were supplied, in time order. Motion was not analyzed continuously.')
            else:notes.append('No video frames could be decoded.')
        else:notes.append('No video frames were supplied because the model has no available image slots.')
    if 'audio' in streams:
        _check(job)
        if budget<1:
            notes.append('No speech transcript fit in the remaining context.')
        else:
            job['stage']='Transcribing speech locally'
            try:
                wav,seconds=_audio(path,streams['audio']['index'])
                _check(job)
                complete=f.transcribe(wav)
                text=complete[:budget]
                coverage=f'Whisper transcribed up to the first {seconds:.1f} seconds of speech audio.'
                if len(text)<len(complete):coverage+=' Only the beginning of the transcript fit in context.'
                notes.append(coverage)
            except InterruptedError:raise
            except _UNAVAILABLE as exc:
                if isinstance(exc,ValueError) and str(exc)==f._NO_SPEECH:
                    notes.append('No clear speech was detected in the first three minutes.')
                elif not (f.VOICE/'whisper-cli').is_file() or not (f.VOICE/'ggml-base.bin').is_file():
                    notes.append('Speech was not transcribed because local Whisper is unavailable.')
                else:notes.append('No usable speech transcript could be extracted from the first three minutes.')
    elif 'video' in streams:notes.append('No audio track was found.')
    _check(job)
    return Preview(text,images,' '.join(notes) or 'No supported audio or video track was found.')

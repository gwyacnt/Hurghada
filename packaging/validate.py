"""Opt-in local workstation checks. Never contacts a model provider or search site."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import zipfile


def require(condition,message):
    if not condition:
        raise RuntimeError(message)


def turn(s,cid,text,**options):
    request=dict(id=cid,text=text,web='off',agents='off',tools=False,autoModel=False,**options)
    start=time.monotonic()
    ticket=s.api('send',request)
    require(not ticket.get('queued'),'Unexpected concurrent request. Check the task queue.')
    while time.monotonic()-start < 3600:
        item=s.api('job',dict(id=ticket['job']))
        if item.get('done'):
            require(not item.get('error'),item.get('error'))
            print('Turn completed in',round(time.monotonic()-start,1),'seconds',flush=True)
            return item
        time.sleep(1)
    s.api('stop',dict(id=ticket['job']))
    raise TimeoutError('Local validation exceeded one hour for a single task.')


def artifact(s,cid,prefix):
    row=s.api('detail',dict(id=cid))['messages'][-1]
    matches=[p for p in row['attachments'] if p.get('mime','').startswith(prefix)]
    require(len(matches)==1,'Expected a single '+prefix+' artifact.')
    r=s.s.get(s.URL+'/file',params=dict(id=matches[0]['id']),timeout=90,allow_redirects=False)
    require(r.status_code==200,'Cannot download generated artifact.')
    return r.content


def transcription(root,s):
    sample=root/'cache/whisper.cpp/samples/jfk.wav'
    if sample.is_file():
        audio=sample.read_bytes()
        words,minimum=('country',),1
    else:
        # Match the shipped installed-Whisper regression fixture. No microphone,
        # speaker or network is touched. Use a seekable WAV with final lengths.
        words,minimum=('simple','test','speech','blue','green'),3
        speech=subprocess.check_output(['/usr/bin/espeak-ng','--stdout','-v','en','-s','135',
            'This is a simple test of local speech recognition. The sky is blue and the grass is green.'],timeout=12)
        with tempfile.TemporaryDirectory(dir=root/'data') as temp:
            path=Path(temp)/'sample.wav'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-i','pipe:0','-ar','16000','-ac','1',
                            '-c:a','pcm_s16le',path],input=speech,timeout=12,check=True)
            audio=path.read_bytes()
    text=s.api('dictate',data=audio)['text'].casefold()
    require(sum(word in text for word in words)>=minimum,'Whisper sample failed. Check the dictation language.')


def check_video_editor(root):
    """Run the pinned CPU graphs against a nonuniform synthetic test pattern."""
    subprocess.run([root/'portrait-venv/bin/python','-BI','-c',"""
import sys
from pathlib import Path
sys.path.append(sys.argv[1])
import person_matte, video_edit_worker
import numpy as np
models=Path(sys.argv[1])/'studio-models'
pattern=np.arange(128*128*3,dtype=np.uint8).reshape((128,128,3))
person_matte.faces(pattern,models)
if person_matte.segment(pattern,models).shape!=(128,128):
    raise RuntimeError('Unexpected person mask size')
""",root],check=True,timeout=60)
    print('PASS  Video editor, face detection and person masks',flush=True)


def run(root):
    sys.path.insert(0,str(root))
    import smoke as s
    from PIL import Image
    require(s.BASE==root and __debug__,'Use the installed desktop without Python optimization.')
    s.session()
    require(not s.api('status')['busy'] and not any(t['state'] in ('queued','running') for t in s.api('tasks')),
            'Let other local tasks finish first.')
    if not s.f.online():
        require(s.f.service('start'),'Unable to start inference.')
    st=s.wait_model()
    print('Local model',st['name'],flush=True)
    check_video_editor(root)
    cid='fixture-'+secrets.token_hex(8)
    code='ZAW-'+secrets.token_hex(4).upper()
    data=dict(id=cid,title='Desktop integration fixture '+cid,current_node='second',mapping={
        'first':dict(parent=None,message=dict(author=dict(role='user'),content=dict(parts=['My test code is '+code]),create_time=1699500000)),
        'second':dict(parent='first',message=dict(author=dict(role='assistant'),content=dict(parts=['Code noted.']),create_time=1699500010))})
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        archive.writestr('conversations.json',json.dumps([data]))
    try:
        require(s.api('import',data=stream.getvalue(),name='fixture.zip')['imported']==1,'Import failed.')
        reply=turn(s,cid,'Return only my exact test code.',textOnly=True)
        require(code in reply['text'].upper(),'Context recall failed.')
        print('PASS  Local chat and recall',flush=True)
        wav=s.api('speech',dict(text='This is an offline read aloud check.'))
        require(wav.startswith(b'RIFF') and len(wav)>1024,'Invalid local speech audio.')
        require(st.get('voice'),'Install the default dictation model first.')
        transcription(root,s)
        print('PASS  Speech synthesis and recorded-sample transcription',flush=True)
        turn(s,cid,'A watercolor lighthouse on a rocky coast at sunrise',picture=True,promptMode='original')
        with Image.open(io.BytesIO(artifact(s,cid,'image/'))) as image:
            image.load()
            require(min(image.size)>128 and image.convert('L').getextrema()[0]!=image.convert('L').getextrema()[1],
                    'Image is empty or too small.')
        print('PASS  Decodable image with variation',flush=True)
        s.wait_model()
        turn(s,cid,'A small sailboat crosses a rippling lake at sunrise. Gentle water sounds.',
             video=True,videoEngine='ltx',videoSeconds=5,videoSound='generated',promptMode='original')
        with tempfile.TemporaryDirectory(dir=root/'data') as temp:
            path=Path(temp)/'result.mp4'
            path.write_bytes(artifact(s,cid,'video/'))
            info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
                'stream=codec_type:format=duration','-of','json',path],timeout=45))
            require({'audio','video'} <= {p['codec_type'] for p in info['streams']} and
                    4.5<=float(info['format']['duration'])<=5.5,'Missing audio, video or incorrect duration.')
            subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',path,'-f','null','-'],timeout=90,check=True)
        s.wait_model()
        print('PASS  Five-second video, audio stream, decoding and model recovery',flush=True)
    finally:
        s.cleanup(cid)
        with closing(s.importer.connect()) as c:
            require(not c.execute('SELECT 1 FROM chats WHERE id=?',(cid,)).fetchone(),'Inspect remaining synthetic fixture.')
            require(not c.execute('PRAGMA foreign_key_check').fetchone(),'Foreign key check failed.')


if __name__=='__main__':
    os.umask(0o077)
    run(Path(sys.argv[1]).resolve())

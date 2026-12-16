"""Media selections belong to a profile. No user-supplied paths or model identifiers reach the CLI."""
import json
import os
import shutil

import features as f
import media_prompt
import media_render
from studio_assets import ASSETS

MODES = ('normal', 'unrestricted')
IMAGE_NAMES = {'klein4': 'FLUX.2 Klein 4B', 'klein9': 'FLUX.2 Klein 9B · Uncensored encoder'}
VIDEO_NAMES = {'ltx': 'LTX-2.3 Distilled 1.1', 'ltx-open': 'LTX-2.3 Uncensored v1.4', 'fastwan': 'FastWan 2.2 5B'}
DURATIONS = (5,10,15,20)
SOUNDS = ('generated','silent')
FIELDS = ('image','video','seconds','sound')
KEY = 'mediaProfiles'
DEFAULTS = {
    'normal': dict(image='klein4', video='ltx', seconds=10, sound='generated'),
    'unrestricted': dict(image='klein9', video='ltx-open', seconds=10, sound='generated')
}


def folder():
    return f.ROOT / 'studio-models'


def files(model):
    return tuple(folder()/row[0] for row in ASSETS[model])


def installed(model):
    if model=='fastwan':
        import video
        return video.ready()
    if model=='klein4':
        return f.image_ready(edit=False)
    if not media_render.installed(folder(),ASSETS[model]):return False
    if model=='klein9':
        # The two Klein transformers use the same image decoder.
        name, size, *_ = media_render.EDIT_ASSETS[1]
        try:return (media_render.IMAGES/name).stat().st_size==size
        except OSError:return False
    return bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))


def supplied(model):
    # A broken link must stay visible. A model drive going offline must never
    # redirect a request to another profile's engine.
    return any(os.path.lexists(p) for p in files(model))


def defaults():
    result={mode:dict(d,promptMode='original') for mode,d in DEFAULTS.items()}
    for mode,d in result.items():
        if d['image']=='klein9' and not supplied('klein9'):d['image']='klein4'
        if not supplied(d['video']):
            d.update(video='fastwan',seconds=5,sound='silent')
    return result


def validate(value, prior='original'):
    if not isinstance(value,dict) or set(value)-{'promptMode'}!=set(FIELDS):
        raise ValueError('Choose an image and video model, length and sound setting.')
    image,video,seconds,sound=(value[k] for k in FIELDS)
    if type(image) is not str or image not in IMAGE_NAMES or type(video) is not str or video not in VIDEO_NAMES:
        raise ValueError('Unknown media model.')
    if type(seconds) is not int or seconds not in DURATIONS or sound not in SOUNDS:
        raise ValueError('Choose an available duration and sound setting.')
    if video=='fastwan' and (seconds!=5 or sound!='silent'):
        raise ValueError('FastWan only creates five-second silent clips. Select an LTX model for longer clips or sound.')
    return dict(value,promptMode=media_prompt.mode(value.get('promptMode',prior)))


def read(c):
    settings=defaults()
    row=c.execute('SELECT value FROM preferences WHERE id=?',(KEY,)).fetchone()
    if row:
        saved=json.loads(row[0])
        for mode in MODES:
            if mode in saved:settings[mode]=validate(saved[mode])
    return settings


def state(c):
    return {**read(c),
            'images':[dict(id=k,name=f.image_model_name() if k=='klein4' else v,ready=installed(k),
                            edit=f.image_ready(edit=True) if k=='klein4' else installed(k)) for k,v in IMAGE_NAMES.items()],
            'videos':[dict(id=k,name=v,ready=installed(k),seconds=[5] if k=='fastwan' else list(DURATIONS),
                            sounds=['silent'] if k=='fastwan' else list(SOUNDS)) for k,v in VIDEO_NAMES.items()]}


def apply(c,values):
    before=read(c)
    updated={}
    for mode in MODES:
        item=validate(values.get(mode),before[mode]['promptMode'])
        for field in ('image','video'):
            choice=item[field]
            if choice!=before[mode][field] and not installed(choice):
                raise ValueError('The selected media model is unavailable. Check your model drive or rerun setup.')
        updated[mode]=item
    with c:
        c.execute('INSERT OR REPLACE INTO preferences(id,value) VALUES(?,?)',(KEY,json.dumps(updated)))
    return state(c)


def status(c,original,profiles):
    inventory=state(c)
    selected=inventory[profiles['active']]
    image=next(item for item in inventory['images'] if item['id']==selected['image'])
    video=next(item for item in inventory['videos'] if item['id']==selected['video'])
    return dict(original,profiles=profiles,media=inventory,picture=image['ready'],editImage=image['edit'],
                pictureModel=image['name'],editImageModel=image['name'],video=video['ready'])


def guidance(c,mode):
    """Describe available composer actions to a chat turn that did not render."""
    choices=read(c)[mode]
    actions=[]
    if installed(choices['image']):
        actions.append('Create image')
    video=choices['video']
    if installed(video):
        label='5 s, silent' if video=='fastwan' else '5–20 s, generated audio or silent'
        actions.append('Create video ('+label+')')
    if not actions:return ''
    return ('\nLocal AI supports '+', '.join(actions)+
            '. For an existing picture, attach one image or refer to the latest image in this chat '
            'and describe the desired change or motion in a message. For new media without a reference, '
            'the + menu also offers the available creation tools. No media was rendered on this text turn. '
            'Do not claim a file was created or these app features are absent.')



def resolve(c,d,original):
    choices=read(c)[d['_modelProfile']]
    # A review must be approved again even if profile preferences have changed.
    selected=choices['promptMode']
    if d.get('retry'):
        if original.get('promptMode')=='review' or selected=='review':selected='review'
        else:selected=original.get('promptMode','original')
    else:
        selected=d.get('promptMode',selected)
    d['promptMode']=media_prompt.mode(selected)
    # A retry reproduces the saved action. A legacy v0.2 action had a fixed
    # renderer, so it remains reproducible after updating the application.
    if d.get('video'):
        if d.get('retry'):
            model=original.get('videoEngine','fastwan')
            seconds=original.get('videoSeconds',5)
            sound=original.get('videoSound','silent')
        else:
            model=d.get('videoEngine',choices['video'])
            seconds=d.get('videoSeconds',5 if model=='fastwan' else choices['seconds'])
            sound=d.get('videoSound','silent' if model=='fastwan' else choices['sound'])
        validate(dict(choices,video=model,seconds=seconds,sound=sound))
        if not installed(model):raise ValueError('The selected local video generator is not ready. Check the drive or rerun setup.')
        d.update(videoEngine=model,videoSeconds=seconds,videoSound=sound)
    elif d.get('picture'):
        model=original.get('imageEngine','klein4') if d.get('retry') else d.get('imageEngine',choices['image'])
        validate(dict(choices,image=model))
        available=f.image_ready(edit=bool(d.get('_mediaSource'))) if model=='klein4' else installed(model)
        if not available:raise ValueError('The selected image model is not ready. Check the drive or rerun setup.')
        d['imageEngine']=model

"""Media selections belong to a profile. No user-supplied paths or model identifiers reach the CLI."""
import json
import os
import shutil

import features as f
import media_prompt
import media_render
from studio_assets import ASSETS as BASE_ASSETS, SOURCE_ASSETS

ASSETS = {**BASE_ASSETS, **SOURCE_ASSETS}

MODES = ('normal', 'unrestricted')
IMAGE_NAMES = {'klein4': 'FLUX.2 Klein 4B', 'klein9': 'FLUX.2 Klein 9B · Uncensored encoder',
               'omni8': 'Qwen Image 2.1 Omni Turbo · 8 steps'}
VIDEO_NAMES = {'ltx': 'LTX-2.3 Distilled 1.1', 'ltx-open': 'LTX-2.3 Uncensored v1.4', 'fastwan': 'FastWan 2.2 5B',
               'wan14': 'Wan 2.2 A14B · I2V'}
SILENT_ONLY = ('fastwan', 'wan14')
MAX_IMAGES = 4
DURATIONS = (5,10,15,20)
SOUNDS = ('generated','silent')
FIELDS = ('image','video','seconds','sound')
OPTIONAL = {'promptMode','sourceImage','sourceVideo'}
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
    if model=='omni8':
        # This optional image engine has its own decoder and encoders. It
        # requires the complete pinned set and sd-cli, with no video tools.
        records=ASSETS.get(model,())
        return len(records)==5 and media_render.installed(folder(),records)
    if not media_render.installed(folder(),ASSETS[model]):return False
    if model=='wan14':
        import video
        if not media_render.installed(video.DIRECTORY, (video.ASSETS[2],)):return False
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


def validate(value, prior='original', *, source=False):
    if not isinstance(value,dict) or set(value)-OPTIONAL!=set(FIELDS):
        raise ValueError('Choose an image and video model, length and sound setting.')
    image,video,seconds,sound=(value[k] for k in FIELDS)
    if type(image) is not str or image not in IMAGE_NAMES or type(video) is not str or video not in VIDEO_NAMES:
        raise ValueError('Unknown media model.')
    for key, names in (('sourceImage',IMAGE_NAMES), ('sourceVideo',VIDEO_NAMES)):
        option=value.get(key,'')
        if type(option) is not str or (option and option not in names):
            raise ValueError('Unknown model for the source image.')
    if not source and (image in SOURCE_ASSETS or video in SOURCE_ASSETS):
        raise ValueError('This model requires a source image. Attach one image and try again.')
    if type(seconds) is not int or seconds not in DURATIONS or sound not in SOUNDS:
        raise ValueError('Choose an available duration and sound setting.')
    if video in SILENT_ONLY and (seconds!=5 or sound!='silent'):
        raise ValueError(VIDEO_NAMES[video]+' only creates five-second silent clips. Select an LTX model for longer clips or sound.')
    return dict(value,promptMode=media_prompt.mode(value.get('promptMode',prior)))


def read(c):
    settings=defaults()
    row=c.execute('SELECT value FROM preferences WHERE id=?',(KEY,)).fetchone()
    if row:
        saved=json.loads(row[0])
        for mode in MODES:
            if mode not in saved:continue
            item=saved[mode]
            if isinstance(item,dict):
                # Ignore retired optional editor settings on disk only. New
                # requests still go through strict validation in apply().
                item={k:v for k,v in item.items() if k in FIELDS or k in OPTIONAL}
                editor=item.get('sourceImage')
                if isinstance(editor,str) and editor and editor not in IMAGE_NAMES:
                    item.pop('sourceImage')
            settings[mode]=validate(item)
    return settings


def image_name(model,editing=False):
    if model=='klein4':
        return f.IMAGE_EDIT_NAME if editing else f.image_model_name()
    return IMAGE_NAMES[model]


def state(c):
    images=[]
    for key in IMAGE_NAMES:
        ready=installed(key)
        images.append(dict(id=key,name=image_name(key),ready=ready,maxImages=MAX_IMAGES,
                           sourceOnly=key in SOURCE_ASSETS,edit=f.image_ready(edit=True) if key=='klein4' else ready))
    return {**read(c),
            'images':images,
            'videos':[dict(id=k,name=v,ready=installed(k),sourceOnly=k in SOURCE_ASSETS,seconds=[5] if k in SILENT_ONLY else list(DURATIONS),
                            sounds=['silent'] if k in SILENT_ONLY else list(SOUNDS)) for k,v in VIDEO_NAMES.items()]}


def apply(c,values):
    before=read(c)
    updated={}
    for mode in MODES:
        item=values.get(mode)
        # Older clients omit these fields. Preserve their existing choices.
        if isinstance(item,dict):
            item={**{key:before[mode][key] for key in ('sourceImage','sourceVideo') if key in before[mode]},**item}
        item=validate(item,before[mode]['promptMode'])
        for field in ('image','video','sourceImage','sourceVideo'):
            choice=item.get(field)
            if choice and choice!=before[mode].get(field):
                ready=f.image_ready(edit=True) if field=='sourceImage' and choice=='klein4' else installed(choice)
                if not ready:
                    raise ValueError('The selected media model is unavailable. Check your model drive or rerun setup.')
        updated[mode]=item
    with c:
        c.execute('INSERT OR REPLACE INTO preferences(id,value) VALUES(?,?)',(KEY,json.dumps(updated)))
    return state(c)


def status(c,original,profiles):
    inventory=state(c)
    selected=inventory[profiles['active']]
    image=next(item for item in inventory['images'] if item['id']==selected['image'])
    editor=next(item for item in inventory['images'] if item['id']==(selected.get('sourceImage') or image['id']))
    video=next(item for item in inventory['videos'] if item['id']==selected['video'])
    return dict(original,profiles=profiles,media=inventory,picture=image['ready'],editImage=editor['edit'],
                pictureModel=image['name'],editImageModel=editor['name'],video=video['ready'])


def guidance(c,mode):
    """Describe available composer actions to a chat turn that did not render."""
    choices=read(c)[mode]
    actions=[]
    if installed(choices['image']):
        actions.append('Create image')
    video=choices['video']
    if installed(video):
        label='5 s, silent' if video in SILENT_ONLY else '5–20 s, generated audio or silent'
        actions.append('Create video ('+label+')')
    source_notes=[]
    editor=choices.get('sourceImage') or choices['image']
    if _image_ready(editor,True):
        actions.append('Edit image')
        source_notes.append('For edits with '+image_name(editor,True)+', attach up to four images in order. Use one image for a selected region.')
    if ((folder()/'modnet.onnx').is_file() and (folder()/'yoloface_8n.onnx').is_file()
            and installed('ltx-open' if mode=='unrestricted' else 'ltx')):
        actions.append('Edit an existing video')
        source_notes.append('To add a person to the last video, attach one portrait in regular chat and ask '
                            'for them to join. You can also attach one H.264 MP4 (single shot, up to 20 seconds, '
                            'constant frame rate, optional AAC). The app processes all source frames and copies the original audio.')
    if not actions:return ''
    animator=choices.get('sourceVideo')
    if animator and installed(animator):
        limits='5 seconds without sound' if animator in SILENT_ONLY else '5–20 seconds with optional generated audio'
        source_notes.append('The selected image-to-video model is '+VIDEO_NAMES[animator]+' ('+limits+').')
    return ('\nZawty supports '+', '.join(actions)+
            '. Use one image for image-to-video. You may refer to the latest image in this chat '
            'and describe the desired change or motion in a message. For new media without a reference, '
            'the + menu also offers the available creation tools. No media was rendered on this text turn. '
            'Do not claim a file was created or these app features are absent.'+
            ''.join(' '+note for note in source_notes))


def _image_ready(model,source):
    return f.image_ready(edit=source) if model=='klein4' else installed(model)


def resolve(c,d,original):
    choices=read(c)[d['_modelProfile']]
    default_image=choices['image']
    # The server resolves the file before choosing an engine. A client flag
    # or previous message alone is never enough to enter an image-only route.
    source=bool(d.get('_mediaSource'))
    multi=bool(d.get('_mediaRefs'))
    if multi and (not source or not d.get('picture') or len(d['_mediaRefs'])>=MAX_IMAGES):
        raise ValueError('Choose two to four images for a combined edit.')
    if source and d.get('video'):
        choices['video']=choices.get('sourceVideo') or choices['video']
    elif source and d.get('picture'):
        choices['image']=choices.get('sourceImage') or default_image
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
            seconds=d.get('videoSeconds',5 if model in SILENT_ONLY else choices['seconds'])
            sound=d.get('videoSound','silent' if model in SILENT_ONLY else choices['sound'])
        validate(dict(choices,video=model,seconds=seconds,sound=sound),source=source)
        if not installed(model):raise ValueError('The selected local video generator is not ready. Check the drive or rerun setup.')
        d.update(videoEngine=model,videoSeconds=seconds,videoSound=sound)
    elif d.get('picture'):
        model=original.get('imageEngine','klein4') if d.get('retry') else d.get('imageEngine',choices['image'])
        # Only a saved, retired engine may be replaced. A temporarily missing
        # model remains selected, and client-supplied unknown IDs stay invalid.
        if d.get('retry') and type(model) is str and model and model not in IMAGE_NAMES:
            candidates=dict.fromkeys((choices['image'],default_image,'klein4'))
            model=next((key for key in candidates if _image_ready(key,source)),choices['image'])
        validate(dict(choices,image=model),source=source)
        if not _image_ready(model,source):
            raise ValueError('The selected image model is not ready. Check the drive or rerun setup.')
        d['imageEngine']=model

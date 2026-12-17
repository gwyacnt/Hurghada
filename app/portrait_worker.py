"""One private CPU process per two-photo edit. Only the resulting PNG leaves this process."""
from pathlib import Path
import hashlib
import sys
import cv2
import numpy as np
from PIL import Image, ImageOps
import onnxruntime as ort

# -I excludes the source directory. Use only our own asset manifest.
ROOT = Path(__file__).resolve().parent
sys.path.append(str(ROOT))
from portrait_assets import ASSETS

cv2.setNumThreads(2)
# Canonical eye, nose and mouth landmarks in the 112px ArcFace coordinate system.
TEMPLATE = np.array([[38.2946,51.6963],[73.5318,51.5014],[56.0252,71.7366],
                     [41.5493,92.3655],[70.7299,92.2041]], np.float32)


def model(stem):
    name = stem + '.onnx'
    data = (ROOT / 'studio-models' / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != ASSETS[name][0]:
        raise InvalidPortrait('The portrait weights failed verification. Please rerun setup.')
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    options.add_session_config_entry('session.intra_op.allow_spinning','0')
    options.log_severity_level = 3
    return ort.InferenceSession(data, options, providers=['CPUExecutionProvider'])


class InvalidPortrait(Exception):
    pass


def read(path):
    with Image.open(path,formats=('PNG','JPEG','WEBP','GIF')) as im:
        if im.width * im.height > 40000000:
            raise InvalidPortrait('Please resize the photograph to 40 megapixels or less.')
        return np.asarray(ImageOps.exif_transpose(im).convert('RGB'))


def detect(detector, rgb):
    height,width=rgb.shape[:2]
    scale=640/max(width,height)
    resized=cv2.resize(rgb,(max(1,round(width*scale)),max(1,round(height*scale))),
                       interpolation=cv2.INTER_AREA if scale<1 else cv2.INTER_LINEAR)
    canvas=np.zeros((1,3,640,640),np.float32)
    canvas[0,:,:resized.shape[0],:resized.shape[1]]=resized[:,:,::-1].transpose(2,0,1)/255.
    rows=detector.run(None,{'input':canvas})[0][0].T
    good=rows[(rows[:,4]>.52)&(rows[:,2:4].min(axis=1)>18)]
    if not len(good):
        raise InvalidPortrait('I couldn’t locate a clear face in each photo. Try a larger, unobstructed view.')
    boxes=good[:,:4].copy()
    boxes[:,:2]-=boxes[:,2:]*.5
    indices=cv2.dnn.NMSBoxes(boxes.tolist(),good[:,4].tolist(),.52,.4)
    if len(indices)!=1:
        raise InvalidPortrait('There are several faces. Please crop each photo to the person you want to use.')
    points=good[int(indices[0]),5:].reshape(5,3)[:,:2]/scale
    if np.linalg.norm(points[1]-points[0])<15 or not np.isfinite(points).all():
        raise InvalidPortrait('I need a clearer photo to distinguish the facial features.')
    return points


def align(image,points,size=112):
    template=TEMPLATE if size==112 else (TEMPLATE+(8,0))*(size/128)
    matrix,_=cv2.estimateAffinePartial2D(points,np.float32(template),method=cv2.LMEDS)
    if matrix is None or not np.isfinite(matrix).all():
        raise InvalidPortrait('I could not align the face. Try a clearer view.')
    return cv2.warpAffine(image,matrix,(size,size),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE),matrix


def tensor(image):
    return np.ascontiguousarray(image.transpose(2,0,1)[None],dtype=np.float32)/127.5-1


def vector(encoder,crop):
    features=encoder.run(None,{'input':tensor(crop)})[0]
    norm=np.linalg.norm(features)
    if not np.isfinite(norm) or norm<1e-6:
        raise InvalidPortrait('I need a clearer photo to distinguish the facial features.')
    return features/norm


def transfer(editor,source,crop):
    changed,mask=editor.run(None,{'source':source,'target':tensor(crop)})
    values=(changed[0].transpose(1,2,0)+1)*127.5
    if not np.isfinite(values).all() or not np.isfinite(mask).all():
        raise InvalidPortrait('The portrait model did not produce a usable result.')
    return values.clip(0,255),mask[0,0].clip(0,1)


def composite(base,patch,mask,matrix):
    # Limit processing to the projected crop. All pixels outside the feathered mask
    # are copied from the full-size destination without a resampling step.
    height,width=base.shape[:2]
    n=len(patch)
    inverse=cv2.invertAffineTransform(matrix)
    corners=cv2.transform(np.float32([[[0,0],[0,n],[n,0],[n,n]]]),inverse)[0]
    x,y=np.maximum(0,np.floor(corners.min(axis=0)).astype(int))
    u,v=np.minimum([width,height],np.ceil(corners.max(axis=0)).astype(int))
    inverse[:,2]-=(x,y)
    alpha=cv2.GaussianBlur(mask,(0,0),n*.012)
    alpha=cv2.warpAffine(alpha,inverse,(u-x,v-y)).clip(0,1)[:,:,None]
    area=cv2.warpAffine(patch,inverse,(u-x,v-y),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)
    result=base.copy()
    result[y:v,x:u]=np.rint(alpha*area+(1-alpha)*base[y:v,x:u]).clip(0,255).astype(np.uint8)
    return result


def expression(source, scene):
    """Retarget lower-face motion only. Keep the scene camera, head pose and gaze."""
    def rgb01(image):
        return {'input':(tensor(image)+1)*.5}

    motion=model('live_portrait_motion_extractor')
    angles=motion.run(None,rgb01(scene))
    pitch,yaw,roll,scale,shift,original,points=angles
    donor=motion.run(None,rgb01(source))[5]
    del motion
    rx,ry,rz=np.deg2rad(np.array([pitch,yaw,roll]).flatten())
    a,b,c=np.cos([rx,ry,rz])
    i,j,k=np.sin([rx,ry,rz])
    rotation=(np.float32([[c,-k,0],[k,c,0],[0,0,1]]) @
              np.float32([[b,0,j],[0,1,0],[-j,0,b]]) @
              np.float32([[1,0,0],[0,a,-i],[0,i,a]]))
    pose=points @ rotation.T
    edited=original.copy()
    lower=[3,7,14,17,18,19,20]
    edited[:,lower]=donor[:,lower]
    volume=model('live_portrait_feature_extractor').run(None,rgb01(scene))[0]
    frame=model('live_portrait_generator').run(None,{
        'feature_volume':volume,'source':scale*(pose+edited)+shift,'target':scale*(pose+original)+shift,
    })[0][0].transpose(1,2,0)
    if not np.isfinite(frame).all():
        raise InvalidPortrait('I could not align the expression. Try a clearer reference.')
    return cv2.resize(frame.clip(0,1)*255,(256,256),interpolation=cv2.INTER_AREA)


def lip_color(parser,reference,patch):
    # Compare local lip-to-skin contrasts in Lab, preserving the lighting on
    # the destination and the spatial texture of the newly generated patch.
    def contrast(image):
        scaled=cv2.resize(image,(512,512))/np.float32(255)
        z=(scaled-np.float32([.485,.456,.406]))/np.float32([.229,.224,.225])
        scores=parser.run(['output'],{'input':z.transpose(2,0,1)[None]})[0][0]
        labels=np.argmax(scores,axis=0)
        # BiSeNet face parsing classes 12 and 13 exclude the inner mouth.
        lip=(labels==12)|(labels==13)
        skin=labels==1
        if not (500<lip.sum()<25000 and skin.sum()>10000):
            return None
        colors=cv2.cvtColor(scaled.clip(0,1),cv2.COLOR_RGB2LAB)
        tone=np.median(colors[lip],axis=0)
        return tone-np.median(colors[skin],axis=0),lip,tone
    one,two=contrast(reference),contrast(patch)
    if not one or not two:
        return patch
    # Weight luminance by the local lighting and hue by the reference.
    relative=one[0]-two[0]
    absolute=one[2]-two[2]
    w=np.float32([.2,.65,.65])
    offset=((1-w)*relative+w*absolute).clip(-35,35)
    mask=cv2.resize(two[1].astype(np.float32),(256,256),interpolation=cv2.INTER_AREA)
    mask=cv2.GaussianBlur(mask,(0,0),1.25)
    lab=cv2.cvtColor(patch.clip(0,255)/255,cv2.COLOR_RGB2LAB)
    corrected=cv2.cvtColor(lab+offset,cv2.COLOR_LAB2RGB)*255
    return patch+(corrected-patch)*mask[:,:,None]


def render(destination, reference, output, mode):
    detector=model('yoloface_8n')
    encoder=model('arcface_w600k_r50')
    base=read(destination)
    source=read(reference)
    here,there=detect(detector,base),detect(detector,source)
    scene,matrix=align(base,here,256)
    donor=vector(encoder,align(source,there)[0])
    original=vector(encoder,align(base,here)[0])
    if mode=='source':
        print('expression',flush=True)
        ref=align(source,there,256)[0]
        scene=expression(ref,scene)
    print('transfer',flush=True)
    # Moderate extrapolation reduces retention of destination features.
    conditioning=donor+.175*(donor-original)
    patch,mask=transfer(model('hyperswap_1b_256'),conditioning,scene)
    if mode=='source':
        print('color',flush=True)
        patch=lip_color(model('bisenet_resnet_34'),ref,patch)
    # Remove low-confidence spill, and compensate gently for 256px resampling.
    mask=((mask-.12)/.88).clip(0,1)
    patch=cv2.addWeighted(patch,1.28,cv2.GaussianBlur(patch,(0,0),1.6),-.28,0)
    result=composite(base,patch,mask,matrix)
    print('verify',flush=True)
    after=vector(encoder,align(result,detect(detector,result))[0])
    likeness=float((after @ donor.T).item())
    retention=float((after @ original.T).item())
    if (not np.any(base!=result) or likeness<.2 or likeness<retention):
        raise InvalidPortrait('The result did not match the reference closely enough. Try a clearer face or a more similar camera angle.')
    # The only retained artifact is the edit. Preserve any destination transparency.
    image=Image.fromarray(result)
    with Image.open(destination) as im:
        if 'A' in im.getbands() or 'transparency' in im.info:
            image.putalpha(ImageOps.exif_transpose(im).convert('RGBA').getchannel('A'))
    with open(output,'xb') as stream:
        image.save(stream,format='PNG')


if __name__=='__main__':
    try:
        render(*sys.argv[1:])
    except InvalidPortrait as exc:
        print('error '+str(exc),flush=True)
        sys.exit(2)

"""Offline photo QR artwork with constrained, two-pass error diffusion.

Independent pen-plotter adaptation of the method explained at:
https://www.andrewt.net/dithered-qr-codes/wtf/
OpenCV supplies QR encoding/decoding. No network requests or AI models.
"""
import math

import cv2
import numpy as np


DEMO_TEXT = 'Portrait Studio photo art demo'
VERSION = 6
SUBPIXELS = 3
QUIET_MODULES = 4


def qr_structure(payload=DEMO_TEXT):
    if not isinstance(payload,str) or not payload.strip() or len(payload.encode('utf-8'))>48:
        raise ValueError('Use 1 to 48 UTF-8 bytes for this photo QR prototype.')
    params=cv2.QRCodeEncoder_Params()
    params.version=VERSION
    params.correction_level=cv2.QRCodeEncoder_CORRECT_LEVEL_H
    try:
        encoded=cv2.QRCodeEncoder_create(params).encode(payload)
    except cv2.error as error:
        raise ValueError('This text does not fit the photo QR prototype.') from error
    size=17+4*VERSION
    border=(encoded.shape[0]-size)//2
    if encoded.shape!=(size+2*border,size+2*border) or border<0:
        raise ValueError('Unexpected QR encoder dimensions.')
    black=encoded[border:border+size,border:border+size]<128
    functions=np.zeros((size,size),dtype=bool)
    functions[:9,:9]=True
    functions[:9,-8:]=True
    functions[-8:,:9]=True
    functions[6,:]=True
    functions[:,6]=True
    # Version 6 has one alignment pattern outside the three finder corners.
    centre=size-7
    functions[centre-2:centre+3,centre-2:centre+3]=True
    return black,functions


def photo_luminance(bgr,size):
    if bgr is None or bgr.ndim!=3 or bgr.shape[2]!=3 or min(bgr.shape[:2])<2:
        raise ValueError('Choose a valid photo for QR artwork.')
    gray=cv2.cvtColor(bgr,cv2.COLOR_BGR2GRAY).astype(float)/255
    lo,hi=np.percentile(gray,[2,98])
    if hi-lo>.05:
        gray=np.clip((gray-lo)/(hi-lo),0,1)
    gray=.10+.80*np.power(gray,.8)
    scale=size/max(gray.shape)
    width,height=max(1,round(gray.shape[1]*scale)),max(1,round(gray.shape[0]*scale))
    image=np.ones((size,size),dtype=float)
    x,y=(size-width)//2,(size-height)//2
    image[y:y+height,x:x+width]=cv2.resize(gray,(width,height),interpolation=cv2.INTER_AREA)
    return image


def diffuse_with_constraints(gray,forced,required_black):
    """First redistribute forced-bit error; then dither without changing QR bits."""
    values=np.asarray(gray,dtype=float).copy()
    if (values.ndim!=2 or forced.shape!=values.shape or required_black.shape!=values.shape
            or not np.isfinite(values).all()):
        raise ValueError('Invalid constrained-dither input.')
    height,width=values.shape
    for y,x in np.argwhere(forced):
        target=0. if required_black[y,x] else 1.
        error=values[y,x]-target
        values[y,x]=target
        neighbours=[(yy,xx) for yy in range(max(0,y-1),min(height,y+2))
                    for xx in range(max(0,x-1),min(width,x+2)) if not forced[yy,xx]]
        for yy,xx in neighbours:
            values[yy,xx]+=error/len(neighbours)
    black=np.zeros(values.shape,dtype=bool)
    for y in range(height):
        direction=1 if y%2==0 else -1
        for x in (range(width) if direction==1 else range(width-1,-1,-1)):
            old=values[y,x]
            new=(0. if required_black[y,x] else 1.) if forced[y,x] else float(old>=.5)
            black[y,x]=new==0
            error=old-new
            for dx,dy,weight in ((direction,0,7/16),(-direction,1,3/16),(0,1,5/16),(direction,1,1/16)):
                xx,yy=x+dx,y+dy
                if 0<=xx<width and yy<height:
                    values[yy,xx]+=error*weight
    return black


def photo_qr_bitmap(bgr,payload=DEMO_TEXT):
    modules,functions=qr_structure(payload)
    size=len(modules)*SUBPIXELS
    required=np.repeat(np.repeat(modules,SUBPIXELS,axis=0),SUBPIXELS,axis=1)
    forced=np.repeat(np.repeat(functions,SUBPIXELS,axis=0),SUBPIXELS,axis=1)
    forced[1::SUBPIXELS,1::SUBPIXELS]=True
    black=diffuse_with_constraints(photo_luminance(bgr,size),forced,required)
    border=QUIET_MODULES*SUBPIXELS
    return np.pad(black,border,constant_values=False),dict(
        qr_payload=payload,qr_payload_is_demo=payload==DEMO_TEXT,
        qr_version=VERSION,qr_error_correction='H',qr_modules=len(modules),
        qr_subpixels=SUBPIXELS,quiet_zone_modules=QUIET_MODULES,
        algorithm='QR-constrained two-pass error diffusion',api_cost_usd=0)


def filled_cell_strokes(black,layout):
    """Hatch dark cells with one fixed pen; retain the full quiet-zone footprint."""
    height,width=black.shape
    span=min((layout['width_mm']-2*layout['margin_mm'])*layout['coverage'],
             (layout['height_mm']-2*layout['margin_mm'])*layout['coverage'])
    cell=span/max(width,height)
    pen=layout['pen_width_mm']
    if cell<pen*1.25:
        raise ValueError('Photo QR cells are too small for this pen. Increase the paper coverage.')
    left=(layout['width_mm']-width*cell)/2
    top=(layout['height_mm']-height*cell)/2
    count=max(2,math.ceil((cell-pen)/(pen*.8))+1)
    offsets=np.linspace(pen/2,cell-pen/2,count)
    strokes=[]
    for row,line in enumerate(black):
        changes=np.diff(np.r_[False,line,False].astype(np.int8))
        runs=list(zip(np.flatnonzero(changes==1),np.flatnonzero(changes==-1)))
        for track,offset in enumerate(offsets):
            reverse=(row*len(offsets)+track)%2==1
            for first,last in (runs[::-1] if reverse else runs):
                a=[left+first*cell+pen/2,top+row*cell+offset]
                b=[left+last*cell-pen/2,top+row*cell+offset]
                strokes.append(np.array([b,a] if reverse else [a,b]))
    return strokes,dict(qr_footprint_mm=round(span,3),qr_cell_mm=round(cell,5),
                        quiet_zone_mm=round(QUIET_MODULES*SUBPIXELS*cell,3),
                        qr_fill_tracks_per_row=count)


def decode_art(image,payload):
    if image is None:
        return False
    if image.ndim==2 and image.dtype==bool:
        image=np.uint8(~image)*255
        image=cv2.resize(image,None,fx=8,fy=8,interpolation=cv2.INTER_NEAREST)
    try:
        return cv2.QRCodeDetector().detectAndDecode(image)[0]==payload
    except cv2.error:
        return False

"""Non-activating, layered Windows map window; no game hooks or keyboard logging."""
import base64
import ctypes as C
from ctypes import wintypes as W
import io
import json
import queue
import sys
import os
import threading
import time
import urllib.request
import urllib.parse
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps
sys.path.insert(0,str(Path(__file__).resolve().parent))
from hotkeys import DEFAULTS, HotkeyBindings

WIDTH, HEIGHT = 520, 420
DISPLAY_SCALE = 2.1
WINDOW_WIDTH, WINDOW_HEIGHT = round(WIDTH * DISPLAY_SCALE), round(HEIGHT * DISPLAY_SCALE)
BAR = 36
CHOICE_BAR = 34
FONT_PATH = 'C:/Windows/Fonts/msyh.ttc'
SETTINGS = Path(__file__).resolve().parent/'overlay-settings.json'


def exclude_from_capture(hwnd):
    # Earlier builds turn this flag into a black rectangle instead of exclusion.
    if sys.getwindowsversion().build<19041:return False
    user=C.WinDLL('user32',use_last_error=True)
    user.SetWindowDisplayAffinity.argtypes=[W.HWND,W.DWORD]
    user.SetWindowDisplayAffinity.restype=W.BOOL
    ok=bool(user.SetWindowDisplayAffinity(hwnd,0x11))
    if not ok:print(f'Overlay capture exclusion unavailable: WinError {C.get_last_error()}',flush=True)
    return ok


def resize_rect(rect, delta, edges, maximum=2080, aspect=HEIGHT/WIDTH):
    x,y,w,h=rect; dx,dy=delta
    changes=[]
    if 'l' in edges: changes.append(-dx/w)
    if 'r' in edges: changes.append(dx/w)
    if 't' in edges: changes.append(-dy/h)
    if 'b' in edges: changes.append(dy/h)
    change=max(changes,key=abs) if changes else 0
    width=round(max(min(364,maximum),min(maximum,w*(1+change))))
    height=round(width*aspect)
    return (x+w-width if 'l' in edges else x,y+h-height if 't' in edges else y,width,height)


def hit_edges(x,y,w,h):
    return ('l' if x<12 else 'r' if x>=w-12 else '')+('t' if y<8 else 'b' if y>=h-12 else '')


def crop_bounds(source):
    source = source.convert('RGBA')
    # The browser frame includes both transparent padding and opaque black atlas margins.
    r, g, b, alpha = source.split()
    visible = ImageChops.multiply(ImageChops.lighter(ImageChops.lighter(r, g), b), alpha)
    bounds = visible.point(lambda v: 255 if v > 38 else 0).getbbox()
    if bounds:
        left, top, right, bottom = bounds
        return (max(0,left-2),max(0,top-2),min(source.width,right+2),min(source.height,bottom+2))
    return (0,0,source.width,source.height)


def crop_map(source):
    return source.convert('RGBA').crop(crop_bounds(source))


def fit_map(source, size):
    return ImageOps.contain(crop_map(source), size, Image.Resampling.LANCZOS)


@lru_cache(maxsize=2)
def prepared_layers(raw):
    with Image.open(io.BytesIO(base64.b64decode(raw))) as source:
        original=source.size;bounds=crop_bounds(source);source=source.convert('RGBA').crop(bounds)
    return source,bounds,original


@lru_cache(maxsize=3)
def prepared_map(raw, width=WIDTH, height=None):
    source=prepared_layers(raw)[0]
    height=height if height is not None else max(1,round(width*source.height/source.width))
    return source.resize((width,height),Image.Resampling.LANCZOS)


@lru_cache(maxsize=3)
def translucent_map(raw,width,height,opacity):
    source=prepared_map(raw,width,height).copy()
    source.putalpha(source.getchannel('A').point(lambda a:a*opacity//255))
    return source


def paint_navigation(source,state):
    nav=state.get('navigation')
    if not nav:return
    _,(left,top,right,bottom),(ow,oh)=prepared_layers(state['image'])
    sx,sy=source.width/(right-left),source.height/(bottom-top)
    def project(p):return ((p[0]*ow-left)*sx,(p[1]*oh-top)*sy)
    ink=sx*max(1,max(ow,oh)/700)
    layer=Image.new('RGBA',source.size);draw=ImageDraw.Draw(layer);previous=None
    path=[project(p) for p in nav.get('path',[])]
    if len(path)>1:draw.line(path,fill=(168,50,56,153) if nav['held'] else (214,56,64,255),width=max(2,round(3*ink)))
    for p in nav.get('trail',[]):
        if p is None:previous=None;continue
        p=project(p)
        if previous:draw.line([previous,p],fill=(36,89,189,221),width=max(3,round(5*ink)))
        previous=p
    font=ImageFont.truetype(FONT_PATH,max(8,round(11*ink)))
    for i,p in enumerate(nav.get('stops',[]),1):
        x,y=project(p);x+=12*ink;y-=12*ink;r=max(6,8*ink)
        draw.ellipse((x-r,y-r,x+r,y+r),fill=(186,37,47,255))
        draw.text((x,y),str(i),font=font,fill='white',anchor='mm')

    for p in nav.get('unreachable',[]):
        x,y=project(p);r=max(10,17*ink)
        draw.ellipse((x-r,y-r,x+r,y+r),outline=(255,205,72,255),width=max(2,round(3*ink)))
        x+=15*ink;y-=15*ink;r=max(6,9*ink)
        draw.ellipse((x-r,y-r,x+r,y+r),fill=(255,205,72,255))
        draw.text((x,y),'?',font=font,fill=(48,35,0,255),anchor='mm')

    source.alpha_composite(layer)


def paint_player(source,state):
    player=state.get('player')
    if not player:return
    _,(left,top,right,bottom),(ow,oh)=prepared_layers(state['image'])
    sx,sy=source.width/(right-left),source.height/(bottom-top)
    def project(p):return ((p[0]*ow-left)*sx,(p[1]*oh-top)*sy)
    ink=sx*max(1,max(ow,oh)/700)
    poly=player.get('polygon',[])
    if len(poly)>=3:
        layer=Image.new('RGBA',source.size);outline=ImageDraw.Draw(layer)
        poly=[project(p) for p in poly]
        outline.polygon(poly,fill=(88,234,210,19));outline.line(poly+[poly[0]],fill=(88,234,210,255),width=max(1,round(2*ink)))
        source.alpha_composite(layer)
    d=ImageDraw.Draw(source)
    x,y=project([player['x'],player['y']]);r=max(3,9*ink)
    if not(-r<=x<=source.width+r and -r<=y<=source.height+r):return
    color='#e6b75b' if player['held'] else '#ff7188'
    d.ellipse((x-r,y-r,x+r,y+r),fill=color,outline='white',width=max(1,round(2*ink)))
    font=ImageFont.truetype(FONT_PATH,max(8,round(12*ink)))
    d.text((x+14*ink,y-6*ink),player['label'],font=font,fill='white',stroke_width=max(1,round(2*ink)),stroke_fill='#111b29')


def candidate_list(state):
    raw=state.get('candidates')
    return raw if isinstance(raw,list) else []


def candidate_index(state,candidates):
    index=state.get('candidate_index',0)
    return index if type(index) is int and 0<=index<len(candidates) else 0


def choice_height(state):
    return CHOICE_BAR if len(candidate_list(state))>1 else 0


def layout_height(state):
    extra=choice_height(state)
    if not state.get('image'):return HEIGHT+extra
    source=prepared_layers(state['image'])[0]
    return BAR+extra+max(1,round(WIDTH*source.height/source.width))


def window_size(width, height, screen_width, screen_height):
    # Keep the complete map visible when a taller map replaces a wider one.
    maximum = max(1, min(2080, screen_width, int(max(1, screen_height-60)*WIDTH/height)))
    width = max(min(364, maximum), min(maximum, width))
    return width, round(width*height/WIDTH), maximum


def render(state, opacity=190, locked=False, hotkeys=True, width=WIDTH, height=None):
    en=state.get('language')=='en'
    scale=width/WIDTH
    height=height or round(layout_height(state)*scale)
    bar=round(BAR*scale)
    cb=round(choice_height(state)*scale)
    top=bar+cb
    image=Image.new('RGBA',(width,height),(9,18,25,0 if state.get('image') else opacity))
    draw=ImageDraw.Draw(image)
    font=ImageFont.truetype(FONT_PATH,max(1,round(14*scale)))
    small=ImageFont.truetype(FONT_PATH,max(1,round(12*scale)))
    draw.rectangle((0,0,width,bar),fill=(17,32,39,235))
    title=state.get('title','Waiting for dungeon' if en else '等待识别地宫')
    if state.get('image') and state.get('updated') and time.time()-state['updated']>4:
        title='Paused · Last position' if en else '画面暂停 · 上次位置'
    while draw.textlength(title,font=font)>(WIDTH-175)*scale and title:title=title[:-1]
    draw.text((12*scale,9*scale),title,font=font,fill='#e4f4ef')
    for x,text in [(WIDTH-148,'−'),(WIDTH-117,'+'),(WIDTH-87,'Lock' if en else '穿透'),(WIDTH-29,'×')]:
        draw.text((x*scale,8*scale),text,font=font,fill='#86e4c4')
    if cb:
        candidates=candidate_list(state);idx=candidate_index(state,candidates)
        choosing=bool(state.get('choosing'))
        draw.rectangle((0,bar,width,top),fill=(24,60,72,240) if choosing else (13,27,35,228))
        draw.line((0,bar,width,bar),fill=(58,116,126,220),width=max(1,round(scale)))
        cy=bar+cb//2
        size=max(3,round(7*scale));tip=16*scale
        draw.polygon([(tip,cy),(tip+size*1.4,cy-size),(tip+size*1.4,cy+size)],fill='#86e4c4')
        draw.polygon([(width-tip,cy),(width-tip-size*1.4,cy-size),(width-tip-size*1.4,cy+size)],fill='#86e4c4')
        name=candidates[idx].get('name','') if isinstance(candidates[idx],dict) else ''
        label=f'{idx+1}/{len(candidates)} · {name}'
        if choosing:label=('Choose map: ' if en else '请选择地图：')+label
        maxwidth=max(1,width-76*scale)
        while len(label)>4 and draw.textlength(label,font=small)>maxwidth:label=label[:-1]
        draw.text((width/2,cy),label,font=small,fill='#e4f4ef',anchor='mm')
    raw=state.get('image')
    if raw:
        # Resize the original map directly to physical pixels, once per size.
        source=translucent_map(raw,width,max(1,height-top),opacity).copy()
        # Dynamic graphics are rendered at the same physical resolution.
        paint_navigation(source,state)
        paint_player(source,state)
        # Apply the same opacity to dynamic marks as to the cached base.
        source.putalpha(source.getchannel('A').point(lambda a:min(a,opacity)))
        image.paste(source,(0,top))
    else:
        draw.text((90*scale,top+round((height-top)*.36)),('Open the full game map to begin' if en else '打开游戏大地图，识别后自动显示'),font=font,fill='#d1e1e3')
        draw.text((98*scale,top+round((height-top)*.45)),('Keep the helper and capture running' if en else '请保持助手页面和画面读取开启'),font=small,fill='#9db1ba')
    if not locked:
        # Nonzero alpha keeps the resize border hittable over transparent voids.
        edge=Image.new('L',image.size);ImageDraw.Draw(edge).rectangle((0,0,width-1,height-1),outline=1,width=max(1,round(12*scale)))
        image.putalpha(ImageChops.lighter(image.getchannel('A'),edge))
        for offset in (7,12,17):draw.line(((WIDTH-offset)*scale,height-4*scale,(WIDTH-4)*scale,height-offset*scale),fill='#86e4c4',width=max(1,round(scale)))
    return image


def render_cover(state, opacity=190, width=1920, height=1080):
    """Full game-map cover: no title bar, map fitted to the captured client area."""
    en=state.get('language')=='en'
    background=min(255,max(0,opacity+45))
    image=Image.new('RGBA',(width,height),(9,18,25,background))
    raw=state.get('image')
    if raw:
        cropped=prepared_layers(raw)[0]
        cw,ch=cropped.size
        factor=min(width/cw,height/ch)
        fw,fh=max(1,round(cw*factor)),max(1,round(ch*factor))
        source=translucent_map(raw,fw,fh,255).copy()
        paint_navigation(source,state)
        paint_player(source,state)
        image.alpha_composite(source,((width-fw)//2,(height-fh)//2))
    else:
        draw=ImageDraw.Draw(image)
        font=ImageFont.truetype(FONT_PATH,max(12,round(min(width,height)/70)))
        draw.text((width//2,height//2),('Syncing map…' if en else '正在同步地图…'),font=font,fill='#d1e1e3',anchor='mm')
    return image


def main(smoke=False):
    user = C.WinDLL('user32', use_last_error=True)
    gdi = C.WinDLL('gdi32', use_last_error=True)
    kernel = C.WinDLL('kernel32', use_last_error=True)
    LRESULT = C.c_ssize_t
    WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

    class WC(C.Structure):
        _fields_ = [('style', W.UINT), ('proc', WNDPROC), ('clsExtra', C.c_int), ('wndExtra', C.c_int),
                    ('instance', W.HINSTANCE), ('icon', W.HANDLE), ('cursor', W.HANDLE),
                    ('background', W.HBRUSH), ('menu', W.LPCWSTR), ('name', W.LPCWSTR)]

    class BIHEADER(C.Structure):
        _fields_ = [('size', W.DWORD), ('width', W.LONG), ('height', W.LONG), ('planes', W.WORD),
                    ('bits', W.WORD), ('compression', W.DWORD), ('sizeImage', W.DWORD),
                    ('xppm', W.LONG), ('yppm', W.LONG), ('used', W.DWORD), ('important', W.DWORD)]

    class BLEND(C.Structure):
        _fields_ = [('op', C.c_ubyte), ('flags', C.c_ubyte), ('alpha', C.c_ubyte), ('format', C.c_ubyte)]

    def api(dll, name, restype, args):
        fn = getattr(dll, name); fn.restype = restype; fn.argtypes = args; return fn

    api(kernel, 'GetModuleHandleW', W.HMODULE, [W.LPCWSTR])
    api(user, 'RegisterClassW', W.ATOM, [C.POINTER(WC)])
    api(user, 'CreateWindowExW', W.HWND, [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID])
    api(user, 'DefWindowProcW', LRESULT, [W.HWND, W.UINT, W.WPARAM, W.LPARAM])
    api(user, 'GetWindowLongPtrW', C.c_ssize_t, [W.HWND, C.c_int])
    api(user, 'SetWindowLongPtrW', C.c_ssize_t, [W.HWND, C.c_int, C.c_ssize_t])
    api(user, 'SetWindowPos', W.BOOL, [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT])
    api(user, 'GetDC', W.HDC, [W.HWND])
    api(user, 'ReleaseDC', C.c_int, [W.HWND, W.HDC])
    api(user, 'UpdateLayeredWindow', W.BOOL, [W.HWND, W.HDC, C.POINTER(W.POINT), C.POINTER(W.SIZE), W.HDC, C.POINTER(W.POINT), W.DWORD, C.POINTER(BLEND), W.DWORD])
    api(user, 'GetWindowRect', W.BOOL, [W.HWND, C.POINTER(W.RECT)])
    api(user, 'GetCursorPos', W.BOOL, [C.POINTER(W.POINT)])
    api(user, 'LoadCursorW', W.HANDLE, [W.HINSTANCE, W.LPVOID])
    api(user, 'SetCursor', W.HANDLE, [W.HANDLE])
    api(user, 'SetCapture', W.HWND, [W.HWND])
    api(user, 'GetCapture', W.HWND, [])
    api(user, 'GetAsyncKeyState', C.c_short, [C.c_int])
    api(user, 'ReleaseCapture', W.BOOL, [])
    api(user, 'DestroyWindow', W.BOOL, [W.HWND])
    api(user, 'ShowWindow', W.BOOL, [W.HWND, C.c_int])
    api(user, 'PostMessageW', W.BOOL, [W.HWND, W.UINT, W.WPARAM, W.LPARAM])
    api(user, 'RegisterHotKey', W.BOOL, [W.HWND, C.c_int, W.UINT, W.UINT])
    api(user, 'UnregisterHotKey', W.BOOL, [W.HWND, C.c_int])
    api(user, 'SetTimer', C.c_size_t, [W.HWND, C.c_size_t, W.UINT, W.LPVOID])
    api(user, 'GetMessageW', W.BOOL, [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT])
    api(user, 'TranslateMessage', W.BOOL, [C.POINTER(W.MSG)])
    api(user, 'DispatchMessageW', LRESULT, [C.POINTER(W.MSG)])
    api(gdi, 'CreateCompatibleDC', W.HDC, [W.HDC])
    api(gdi, 'CreateDIBSection', W.HBITMAP, [W.HDC, C.POINTER(BIHEADER), W.UINT, C.POINTER(W.LPVOID), W.HANDLE, W.DWORD])
    api(gdi, 'SelectObject', W.HANDLE, [W.HDC, W.HANDLE])
    api(gdi, 'DeleteObject', W.BOOL, [W.HANDLE])
    api(gdi, 'DeleteDC', W.BOOL, [W.HDC])
    try: user.SetProcessDPIAware()
    except OSError: pass
    updates = queue.Queue(maxsize=1)
    finished = threading.Event()
    state = {'title': '等待识别地宫', 'image': None}
    opacity, locked, hidden, hotkeys = 190, False, not smoke, False
    mode, cover, map_view = 'float', None, False
    window_visible = False
    cover_geometry = None
    float_position = None
    screen_width, screen_height = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    visibility = queue.Queue(maxsize=2)
    selections = queue.Queue(maxsize=4)
    window_width,window_height=WINDOW_WIDTH,WINDOW_HEIGHT
    logical_height=HEIGHT
    maximum_width=max(364,min(2080,user.GetSystemMetrics(0),round((user.GetSystemMetrics(1)-60)*WIDTH/HEIGHT)))
    saved={}
    if not smoke:
        try:
            saved=json.loads(SETTINGS.read_text(encoding='utf-8'))
            if not isinstance(saved,dict): saved={}
        except (OSError,ValueError): pass
    def setting(key,default):
        value=saved.get(key,default)
        return value if isinstance(value,int) and not isinstance(value,bool) else default
    window_width=max(364,min(maximum_width,setting('width',WINDOW_WIDTH)))
    window_height=round(window_width*HEIGHT/WIDTH)
    opacity=max(80,min(245,setting('opacity',190)))
    drag = None
    hwnd = None
    bindings=None;applied_revision=-1;reports=queue.Queue(maxsize=1)
    pending_visibility=None

    def report_visibility():
        try: visibility.put_nowait(bool(hidden))
        except queue.Full: pass

    def choosing_now():
        return mode=='float' and bool(state.get('choosing'))

    def sync_click_through():
        style=user.GetWindowLongPtrW(hwnd,-20)
        want=(locked and not choosing_now()) or mode=='cover'
        new=style|0x20 if want else style&~0x20
        if new!=style:user.SetWindowLongPtrW(hwnd,-20,new)

    def cover_rect():
        if isinstance(cover,dict):
            return (cover['x'],cover['y'],max(150,min(8000,cover['width'])),max(120,min(8000,cover['height'])))
        return (0,0,max(1,screen_width),max(1,screen_height))

    def apply_hotkeys():
        nonlocal applied_revision,hotkeys,locked,hidden,window_visible
        config=state.get('hotkeys')
        if not config or config.get('revision')==applied_revision:return
        outcome=bindings.apply(config['bindings']);applied_revision=config['revision']
        hotkeys='toggle_lock' in bindings.active
        if locked and not hotkeys:
            end_drag();locked=False;sync_click_through()
        if mode!='cover' and 'toggle_hidden' not in bindings.active and hidden:
            hidden=False;user.ShowWindow(hwnd,4);window_visible=True
            user.SetWindowPos(hwnd,W.HWND(-1),0,0,0,0,0x13);report_visibility()
        if not smoke:
            try:reports.get_nowait()
            except queue.Empty:pass
            reports.put_nowait(dict(outcome,revision=applied_revision))

    def save_settings():
        if smoke or not hwnd:return
        if mode=='cover':
            if float_position is None:return
            x,y=float_position
        else:
            rect=W.RECT();user.GetWindowRect(hwnd,C.byref(rect));x,y=rect.left,rect.top
        try:
            temporary=SETTINGS.with_suffix('.tmp')
            temporary.write_text(json.dumps({'x':x,'y':y,'width':window_width,'opacity':opacity}),encoding='utf-8')
            temporary.replace(SETTINGS)
        except OSError:pass

    last_paint=None
    def paint():
        nonlocal last_paint
        if mode=='cover':
            if not window_visible or not cover_geometry:return
            width,height=cover_geometry[2],cover_geometry[3]
            stamp=(state.get('map_key'),state.get('title'),state.get('language'),opacity,locked,hotkeys,applied_revision,
                   mode,map_view,cover_geometry,
                   json.dumps(state.get('player'),sort_keys=True,separators=(',',':')),
                   json.dumps(state.get('navigation'),sort_keys=True,separators=(',',':')) if state.get('navigation') else '')
            if stamp==last_paint:return
            im=render_cover(state,opacity,width,height)
        else:
            width,height=window_width,window_height
            candidates_json=json.dumps(state.get('candidates'),sort_keys=True,separators=(',',':')) if state.get('candidates') else ''
            stamp=(state.get('version'),state.get('map_key'),state.get('title'),state.get('language'),
                   bool(state.get('updated') and time.time()-state['updated']>4),
                   opacity,locked,hotkeys,applied_revision,width,height,mode,map_view,cover_geometry,
                   candidates_json,state.get('candidate_index'),bool(state.get('choosing')))
            if stamp==last_paint:return
            im=render(state,opacity,locked,hotkeys,width=width,height=height)
        # Layered windows require premultiplied BGRA pixels.
        pixels = im.convert('RGBa').tobytes('raw', 'BGRa')
        dc = user.GetDC(None)
        mem = gdi.CreateCompatibleDC(dc)
        header = BIHEADER(C.sizeof(BIHEADER), width, -height, 1, 32, 0, len(pixels), 0, 0, 0, 0)
        bits = W.LPVOID()
        bmp = gdi.CreateDIBSection(dc, C.byref(header), 0, C.byref(bits), None, 0)
        if not bmp:
            gdi.DeleteDC(mem); user.ReleaseDC(None, dc)
            raise C.WinError(C.get_last_error())
        old = gdi.SelectObject(mem, bmp)
        try:
            C.memmove(bits, pixels, len(pixels))
            rect = W.RECT(); user.GetWindowRect(hwnd, C.byref(rect))
            ok = user.UpdateLayeredWindow(hwnd, dc, C.byref(W.POINT(rect.left, rect.top)), C.byref(W.SIZE(width, height)), mem, C.byref(W.POINT(0, 0)), 0, C.byref(BLEND(0, 0, 255, 1)), 2)
            if not ok: raise C.WinError(C.get_last_error())
            last_paint=stamp
        finally:
            gdi.SelectObject(mem, old); gdi.DeleteObject(bmp); gdi.DeleteDC(mem); user.ReleaseDC(None, dc)

    def end_drag(release=True):
        nonlocal drag
        was_dragging=drag is not None
        drag=None  # ReleaseCapture can synchronously send WM_CAPTURECHANGED.
        if release and user.GetCapture()==hwnd:user.ReleaseCapture()
        if was_dragging:
            user.SetTimer(hwnd,1,250,None)
            save_settings()

    def toggle_hidden():
        nonlocal hidden, window_visible
        if mode=='cover': return
        end_drag()
        hidden = not hidden
        if (not hidden) or choosing_now():
            user.ShowWindow(hwnd, 4)
            user.SetWindowPos(hwnd, W.HWND(-1), 0, 0, 0, 0, 0x13)
            window_visible=True
            paint()
        else:
            user.ShowWindow(hwnd, 0)
            window_visible=False
        report_visibility()

    def begin_drag(kind,point,rect):
        nonlocal drag
        drag=(kind,point.x,point.y,(rect.left,rect.top,window_width,window_height))
        user.SetCapture(hwnd)
        if user.GetCapture()!=hwnd:
            end_drag(release=False)
            return
        # Background/non-activating windows can miss move messages outside their
        # visible area. Poll only during an explicit mouse drag, never at idle.
        user.SetTimer(hwnd,1,33,None)

    def check_drag():
        # A background non-activating overlay can miss mouse-up outside its bounds.
        # Query only the physical primary mouse button, including swapped buttons.
        if drag is not None:
            button=0x02 if user.GetSystemMetrics(23) else 0x01
            if user.GetCapture()!=hwnd or not (user.GetAsyncKeyState(button)&0x8000):end_drag()

    def move_drag():
        nonlocal window_width,window_height
        if drag is None:return
        p,r=W.POINT(),W.RECT()
        if not user.GetCursorPos(C.byref(p)) or not user.GetWindowRect(hwnd,C.byref(r)):return
        edges,sx,sy,rect=drag
        if edges=='move':
            x,y=rect[0]+p.x-sx,rect[1]+p.y-sy
            if (x,y)!=(r.left,r.top):user.SetWindowPos(hwnd,W.HWND(-1),x,y,0,0,0x11)
        else:
            x,y,width,height=resize_rect(rect,(p.x-sx,p.y-sy),edges,maximum_width,logical_height/WIDTH)
            if (x,y,width,height)==(r.left,r.top,window_width,window_height):return
            window_width,window_height=width,height
            user.SetWindowPos(hwnd,W.HWND(-1),x,y,width,height,0x10)
            paint()

    def toggle_lock():
        nonlocal locked
        if not hotkeys: return
        end_drag()
        locked = not locked
        sync_click_through()
        paint()

    def sync_mode(new_state=None):
        nonlocal mode,cover,map_view,window_visible,cover_geometry,float_position
        nonlocal logical_height,maximum_width,window_width,window_height
        if new_state is not None:
            new_mode=new_state.get('mode') if new_state.get('mode') in ('float','cover') else 'float'
            if new_mode!=mode:
                if new_mode=='cover':
                    end_drag()
                    r=W.RECT()
                    if user.GetWindowRect(hwnd,C.byref(r)):float_position=(r.left,r.top)
                mode=new_mode
            new_cover=new_state.get('cover')
            cover=new_cover if isinstance(new_cover,dict) else None
            map_view=bool(new_state.get('map_view'))
        if mode=='cover':
            if map_view:
                rect=cover_rect()
                if rect!=cover_geometry or not window_visible:
                    cover_geometry=rect
                    user.SetWindowPos(hwnd,W.HWND(-1),rect[0],rect[1],rect[2],rect[3],0x10)
                sync_click_through()
                if not window_visible:
                    user.ShowWindow(hwnd,4);window_visible=True
                paint()
            else:
                if window_visible:user.ShowWindow(hwnd,0);window_visible=False
                sync_click_through()
            return
        next_height=layout_height(state)
        resized=next_height!=logical_height
        if resized:
            logical_height=next_height
            window_width,window_height,maximum_width=window_size(window_width,logical_height,user.GetSystemMetrics(0),user.GetSystemMetrics(1))
        if cover_geometry is not None or float_position is not None:
            cover_geometry=None
            if float_position is not None:
                x,y=float_position;float_position=None
            else:
                r=W.RECT();user.GetWindowRect(hwnd,C.byref(r));x,y=r.left,r.top
            user.SetWindowPos(hwnd,W.HWND(-1),x,y,window_width,window_height,0x10)
        elif resized:
            rect=W.RECT();user.GetWindowRect(hwnd,C.byref(rect))
            vx,vy,vw,vh=[user.GetSystemMetrics(i) for i in (76,77,78,79)]
            x=max(vx,min(vx+vw-window_width,rect.left))
            y=max(vy,min(vy+vh-window_height,rect.top))
            user.SetWindowPos(hwnd,W.HWND(-1),x,y,window_width,window_height,0x10)
        choosing=choosing_now()
        if hidden and not choosing:
            if window_visible:user.ShowWindow(hwnd,0);window_visible=False
        else:
            if not window_visible:
                user.ShowWindow(hwnd,4);window_visible=True
                user.SetWindowPos(hwnd,W.HWND(-1),0,0,0,0,0x13)
        sync_click_through()
        if (not hidden) or choosing:paint()

    @WNDPROC
    def proc(handle, msg, wp, lp):
        nonlocal opacity, drag, hidden, state, window_width, window_height, logical_height, maximum_width
        try:
            if msg == 0x21: return 3  # MA_NOACTIVATE: do not steal focus from the game.
            if msg == 0x201:
                if (locked and not choosing_now()) or mode=='cover':return 0
                px,py=lp&0xffff,(lp>>16)&0xffff
                x,y=px*WIDTH/window_width,py*logical_height/window_height
                candidates=candidate_list(state)
                if len(candidates)>1 and BAR<=y<BAR+CHOICE_BAR:
                    idx=candidate_index(state,candidates)
                    target=(idx-1)%len(candidates) if x<52 else (idx+1)%len(candidates) if x>WIDTH-52 else None
                    if target is not None:
                        try:selections.put_nowait(target)
                        except queue.Full:pass
                    return 0
                edges=hit_edges(px,py,window_width,window_height)
                p,r=W.POINT(),W.RECT()
                user.GetCursorPos(C.byref(p));user.GetWindowRect(handle,C.byref(r))
                if edges:
                    begin_drag(edges,p,r);return 0
                if y < BAR:
                    if x > WIDTH-42: user.DestroyWindow(handle)
                    elif x > WIDTH-100: toggle_lock()
                    elif x > WIDTH-132: opacity = min(245, opacity+20); paint();save_settings()
                    elif x > WIDTH-162: opacity = max(80, opacity-20); paint();save_settings()
                    else:
                        p, r = W.POINT(), W.RECT()
                        user.GetCursorPos(C.byref(p)); user.GetWindowRect(handle, C.byref(r))
                        begin_drag('move',p,r)
                return 0
            if msg == 0x200 and drag:
                if not (wp&1):end_drag();return 0
                check_drag()
                move_drag()
                return 0
            if msg == 0x20 and (not locked or choosing_now()) and mode!='cover':
                p,r=W.POINT(),W.RECT();user.GetCursorPos(C.byref(p));user.GetWindowRect(handle,C.byref(r))
                edges=hit_edges(p.x-r.left,p.y-r.top,window_width,window_height)
                cursor=32642 if edges in ('lt','rb') else 32643 if edges in ('rt','lb') else 32644 if edges in ('l','r') else 32645 if edges in ('t','b') else 32512
                user.SetCursor(user.LoadCursorW(None,C.c_void_p(cursor)));return 1
            if msg in (0x202, 0x215, 0x1F):  # Mouse-up, capture changed, cancel mode.
                end_drag(release=msg!=0x215)
                return 0
            if msg == 0x312:
                if wp == 1: toggle_lock()
                if wp == 2: toggle_hidden()
                if wp in (3,4):
                    opacity=max(80,min(245,opacity+(20 if wp==3 else -20)));paint();save_settings()
                return 0
            if msg == 0x8001:
                toggle_hidden()
                return 0
            if msg == 0x113:
                if smoke: user.DestroyWindow(handle); return 0
                check_drag()
                move_drag()
                if not drag:
                    got=False
                    try: state = updates.get_nowait();got=True
                    except queue.Empty: pass
                    apply_hotkeys()
                    sync_mode(state if got else None)
                return 0
            if msg == 2:
                end_drag()
                save_settings();finished.set(); user.PostQuitMessage(0); return 0
        except Exception:
            end_drag()
            import traceback; traceback.print_exc()
        return user.DefWindowProcW(handle, msg, wp, lp)

    instance = kernel.GetModuleHandleW(None)
    name = 'AniimoLocalMapOverlay'
    wc = WC(0, proc, 0, 0, instance, None, None, None, None, name)
    if not user.RegisterClassW(C.byref(wc)): raise C.WinError(C.get_last_error())
    vx,vy,vw,vh=[user.GetSystemMetrics(i) for i in (76,77,78,79)]
    x=max(vx,min(vx+vw-window_width,setting('x',user.GetSystemMetrics(0)-window_width-40)))
    y=max(vy,min(vy+vh-window_height,setting('y',80)))
    # Layered, topmost and non-activating; taskbar entry provides another recovery path.
    hwnd = user.CreateWindowExW(0x80000 | 0x8 | 0x40000 | 0x8000000, name, '伊莫地图悬浮窗', 0x80000000, x, y, window_width, window_height, None, None, instance, None)
    if not hwnd: raise C.WinError(C.get_last_error())
    exclude_from_capture(hwnd)
    bindings=HotkeyBindings(lambda ident,mods,key:user.RegisterHotKey(hwnd,ident,mods,key),lambda ident:user.UnregisterHotKey(hwnd,ident))
    if smoke:state['hotkeys']={'revision':0,'bindings':DEFAULTS};apply_hotkeys()
    user.SetWindowPos(hwnd, W.HWND(-1), 0, 0, 0, 0, 0x13)
    sync_mode()
    if smoke:
        style = user.GetWindowLongPtrW(hwnd, -20)
        assert style & 0x80000 and style & 0x8 and style & 0x8000000
        if hotkeys:
            toggle_lock(); assert user.GetWindowLongPtrW(hwnd, -20) & 0x20
            toggle_lock(); assert not user.GetWindowLongPtrW(hwnd, -20) & 0x20

    def poll():
        cached={};pending_report=None;pending_vis=None;pending_selection=None
        while not finished.is_set():
            try:pending_selection=selections.get_nowait()
            except queue.Empty:pass
            if pending_selection is not None:
                try:
                    request=urllib.request.Request('http://127.0.0.1:'+os.environ.get('ANIIMO_PORT','18731')+'/api/overlay/select',
                        data=json.dumps({'index':pending_selection}).encode(),headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(request,timeout=2):pass
                except Exception:pass
                pending_selection=None
            try:
                query=urllib.parse.urlencode({'image_key':cached.get('map_key','')})
                with urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('ANIIMO_PORT','18731')+'/api/overlay/frame?'+query, timeout=2) as reply:
                    value = json.load(reply)
                if value.pop('toggle',False): user.PostMessageW(hwnd, 0x8001, 0, 0)
                if value.pop('image_unchanged',False):value['image']=cached.get('image')
                cached=value
            except Exception:
                value = {'title': 'Helper disconnected' if state.get('language') == 'en' else '助手连接中断 · 请检查本地页面', 'language': state.get('language','zh-CN'), 'image': None}
            try: updates.get_nowait()
            except queue.Empty: pass
            updates.put_nowait(value)
            try:pending_report=reports.get_nowait()
            except queue.Empty:pass
            if pending_report is not None:
                try:
                    request=urllib.request.Request('http://127.0.0.1:'+os.environ.get('ANIIMO_PORT','18731')+'/api/overlay/hotkeys/report',
                        data=json.dumps(pending_report).encode(),headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(request,timeout=2):pass
                    pending_report=None
                except Exception:pass
            try:pending_vis=visibility.get_nowait()
            except queue.Empty:pass
            if pending_vis is not None:
                try:
                    request=urllib.request.Request('http://127.0.0.1:'+os.environ.get('ANIIMO_PORT','18731')+'/api/overlay/visibility',
                        data=json.dumps({'hidden':pending_vis}).encode(),headers={'Content-Type':'application/json'})
                    with urllib.request.urlopen(request,timeout=2):pass
                    pending_vis=None
                except Exception:pass
            finished.wait(.25)

    if not smoke: threading.Thread(target=poll, daemon=True).start()
    user.SetTimer(hwnd, 1, 1000 if smoke else 250, None)
    message = W.MSG()
    while True:
        code = user.GetMessageW(C.byref(message), None, 0, 0)
        if code <= 0: break
        user.TranslateMessage(C.byref(message)); user.DispatchMessageW(C.byref(message))
    end_drag()
    bindings.release()
    if smoke: print('PASS: native layered/topmost/non-activating window, paint, click-through style, close')


if __name__ == '__main__':
    main('--smoke-test' in sys.argv)

"""Bounded spreadsheet expressions, slide outlines and reversible image adjustments."""
from __future__ import annotations

import ast
import base64
import csv
import io
import json
import math
import operator
import re
import tempfile

import features
import localtools


_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_FUNCS = {'SUM': sum, 'AVERAGE': lambda a: sum(a)/len(a), 'MIN': min, 'MAX': max, 'COUNT': len}
_CELL = re.compile(r'([A-Z]{1,2})([1-9][0-9]{0,2}|1000)')


def _position(name):
    match = _CELL.fullmatch(name)
    if not match:
        raise ValueError()
    col = 0
    for letter in match[1]:
        col = col * 26 + ord(letter) - 64
    return int(match[2])-1, col-1


def sheet(text):
    """Interpret a small numeric grammar. Never invoke eval or pass formulas to Office."""
    try:
        rows = list(csv.reader(io.StringIO(text), strict=True))
    except csv.Error:
        raise ValueError('Check the CSV quoting.') from None
    h, w = len(rows), max(map(len, rows), default=0)
    if h > 1000 or w > 100 or h*w > 20000:
        raise ValueError('Use up to 1,000 rows, 100 columns and 20,000 cells.')
    cache, stack = {}, set()
    budget = 100000

    def cell(pos):
        nonlocal budget
        budget -= 1
        if budget < 0:
            raise OverflowError()
        if pos in cache:
            return cache[pos]
        i, j = pos
        if i >= h or j >= w or pos in stack or len(stack) >= 50:
            raise ValueError()
        raw = rows[i][j].strip() if j < len(rows[i]) else ''
        stack.add(pos)
        try:
            if raw.startswith('='):
                if len(raw) > 400:
                    raise ValueError()
                # Turn A1:B3 into a restricted range node in aggregate functions.
                expr = re.sub(r'\b([A-Z]{1,2}\d+)\s*:\s*([A-Z]{1,2}\d+)\b', r'RANGE(\1,\2)', raw[1:].strip().upper())
                if not re.fullmatch(r'[A-Z0-9 ().,+*/-]+',expr):
                    raise ValueError()
                value = visit(ast.parse(expr,mode='eval').body)
            else:
                value = float(raw or '0')
            if not math.isfinite(value):
                raise ValueError()
            cache[pos] = value
            return value
        finally:
            stack.remove(pos)

    def visit(node):
        if isinstance(node,ast.Name):
            return cell(_position(node.id))
        if isinstance(node,ast.Constant) and type(node.value) in (float,int):
            return float(node.value)
        if isinstance(node,ast.BinOp) and type(node.op) in _BINARY:
            return _BINARY[type(node.op)](visit(node.left),visit(node.right))
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            return visit(node.operand) * (-1 if isinstance(node.op,ast.USub) else 1)
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in _FUNCS and not node.keywords:
            vals = []
            for arg in node.args:
                if isinstance(arg,ast.Call) and isinstance(arg.func,ast.Name) and arg.func.id=='RANGE':
                    if len(arg.args)!=2 or not all(isinstance(a,ast.Name) for a in arg.args):
                        raise ValueError()
                    (a,b),(x,y) = (_position(n.id) for n in arg.args)
                    if a>x or b>y or x>=h or y>=w:
                        raise ValueError()
                    for i in range(a,x+1):
                        for j in range(b,y+1):
                            v = cell((i,j))
                            if j<len(rows[i]) and rows[i][j].strip():
                                vals.append(v)
                else:
                    vals.append(visit(arg))
            return _FUNCS[node.func.id](vals)
        raise ValueError()

    values = [list(row) for row in rows]
    for i, row in enumerate(rows):
        for j, entry in enumerate(row):
            if entry.lstrip().startswith('='):
                try:
                    values[i][j] = format(cell((i,j)),'.14g')
                except (ValueError, SyntaxError, ArithmeticError, RecursionError):
                    values[i][j] = '#ERROR'
    return rows,values


def office(item,fmt):
    text = item['content']
    if fmt=='xlsx':
        _, rows = sheet(text)
        if any('#ERROR' in row for row in rows):
            raise ValueError('Resolve spreadsheet errors before exporting.')
        output = io.StringIO()
        csv.writer(output).writerows(rows)
        text = output.getvalue()
    try:
        with tempfile.TemporaryDirectory() as temp:
            path = localtools.create_document(fmt,item['title'],text,temp)
            return path.read_bytes()
    except (RuntimeError, OSError):
        raise ValueError('The local document writer could not export this version.') from None


def slides(text):
    pages = []
    for line in text.splitlines():
        if line.startswith('# '):
            pages.append({'heading':line[2:].strip(),'lines':[]})
        elif line.strip():
            if not pages:
                pages.append({'heading':'Presentation','lines':[]})
            pages[-1]['lines'].append(line)
    if len(pages)>160:
        raise ValueError('Use at most 160 slides.')
    return pages


def images(c, cid):
    return [dict(id=r[0],name=r[1],mime=r[2],role=r[3],message=r[4],parent=r[5],available=True)
            for r in c.execute("""SELECT a.id,a.name,a.mime,m.role,m.id,m.parent_id FROM attachments a
            JOIN messages m ON m.id=a.message_id AND a.chat_id=m.chat_id
            WHERE a.chat_id=? AND a.mime IN ('image/png','image/jpeg','image/webp','image/gif')
            ORDER BY m.created DESC, m.rowid DESC, a.rowid DESC LIMIT 300""",(cid,))][::-1]


def image_recipe(c,cid,text):
    try:
        recipe=json.loads(text)
        if not isinstance(recipe,dict) or not isinstance(recipe.get('asset'),str):
            raise ValueError()
        fields={'brightness':(0,200,100),'contrast':(0,200,100),'saturation':(0,200,100),
                'turns':(0,3,0),'mirror':(0,1,0),'left':(0,95,0),'top':(0,95,0),'right':(0,95,0),'bottom':(0,95,0)}
        for key,(low,high,default) in fields.items():
            n=recipe.setdefault(key,default)
            if type(n) is not int or not low<=n<=high:
                raise ValueError()
        if recipe['left']+recipe['right']>=100 or recipe['top']+recipe['bottom']>=100:
            raise ValueError()
        annotations=recipe.get('annotations',[])
        if not isinstance(annotations,list) or len(annotations)>60:
            raise ValueError()
        for mark in annotations:
            if (not isinstance(mark,dict) or mark.get('tool') not in ('ink','box','cover')
                    or not isinstance(mark.get('points'),list) or not 1<=len(mark['points'])<=128
                    or any(not isinstance(point,list) or len(point)!=2 or
                        any(type(v) is not int or not 0<=v<=10000 for v in point) for point in mark['points'])):
                raise ValueError()
        row=c.execute("""SELECT path FROM attachments WHERE chat_id=? AND id=?
                         AND mime IN ('image/png','image/jpeg','image/webp','image/gif')""",(cid,recipe['asset'])).fetchone()
        if not row or not row[0]:
            raise ValueError()
        return recipe,features.allowed_file(row[0])
    except (ValueError,OSError,TypeError,RecursionError):
        raise ValueError('Choose an available image in this chat and check the crop and annotations.') from None


def image(c,cid,text,small=False):
    """Store recipes only. Re-open the immutable chat attachment for every export."""
    from PIL import Image,ImageDraw,ImageEnhance,ImageOps
    recipe,path=image_recipe(c,cid,text)
    try:
        with Image.open(path,formats=['JPEG','PNG','WEBP','GIF']) as im:
            if im.width*im.height>24000000:
                raise ValueError()
            if small:
                im.draft('RGB',(960,960))
            img=ImageOps.exif_transpose(im).convert('RGBA')
        w,h=img.size
        img=img.crop((w*recipe['left']//100,h*recipe['top']//100,
                      math.ceil(w*(100-recipe['right'])/100),math.ceil(h*(100-recipe['bottom'])/100)))
        if small:
            img.thumbnail((960,960))
        if recipe['turns']:
            img=img.rotate(-90*recipe['turns'],expand=True)
        if recipe['mirror']:
            img=ImageOps.mirror(img)
        for key,enhance in [('brightness',ImageEnhance.Brightness),('contrast',ImageEnhance.Contrast),('saturation',ImageEnhance.Color)]:
            if recipe[key]!=100:
                img=enhance(img).enhance(recipe[key]/100)
        draw=ImageDraw.Draw(img)
        size=max(2,round(min(img.size)/150))
        for mark in recipe.get('annotations',[]):
            points=[(round((img.width-1)*x/10000),round((img.height-1)*y/10000)) for x,y in mark['points']]
            if mark['tool']=='ink':
                draw.line(points,fill='#ff5039',width=size,joint='curve')
            else:
                x,y=points[0]
                u,v=points[-1]
                box=(min(x,u),min(y,v),max(x,u),max(y,v))
                if mark['tool']=='cover':
                    draw.rectangle(box,fill='black')
                else:
                    draw.rectangle(box,outline='#ff5039',width=size)
        out=io.BytesIO()
        img.info.clear()
        img.save(out,'PNG')
        return base64.b64encode(out.getvalue()).decode() if small else out.getvalue()
    except (ValueError,OSError,TypeError,RecursionError,Image.DecompressionBombError):
        raise ValueError('Choose an available image in this chat up to 24 megapixels and check the crop.') from None

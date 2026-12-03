import os, json, glob
from PIL import Image, ImageDraw

ROOT = r'C:\SNH\design\koval'
FR = os.path.join(ROOT, 'shots', 'frames')
PAD = 8
LAB = 24


def strip(name, title, picks, crop=None, width=340):
    ims = []
    for f, off, note in picks:
        im = Image.open(f)
        if crop:
            im = im.crop(crop)
        h = round(im.height * width / im.width)
        im = im.resize((width, h), Image.LANCZOS)
        ims.append((off, note, im))
    H = max(i[2].height for i in ims) + LAB + PAD * 2
    W = len(ims) * (width + PAD) + PAD
    canvas = Image.new('RGB', (W, H), '#ececea')
    d = ImageDraw.Draw(canvas)
    for k, (off, note, im) in enumerate(ims):
        x = PAD + k * (width + PAD)
        canvas.paste(im, (x, LAB + PAD))
        d.rectangle([x, LAB + PAD, x + width - 1, LAB + PAD + im.height - 1], outline='#9a9a96')
        label = f'{title}  {off:+d} ms' if off is not None else f'{title}  {note}'
        if note and off is not None:
            label += f'  [{note}]'
        d.text((x + 2, 6), label, fill='#111110')
    out = os.path.join(ROOT, 'shots', f'strip-{name}.png')
    canvas.save(out)
    print(out, canvas.size)


def p(name, file, off, note=''):
    return (os.path.join(FR, name, file), off, note)

# entrance (flat frames from cap_entrance; page-relative times, start 160)
ent = []
for off, t in [(0, 230), (120, 278), (200, 359), (300, 462), (450, 606), (650, 807), (900, 938)]:
    ent.append((os.path.join(FR, f'entrance-{off:03d}-at-{t}.png'), t - 160, ''))
strip('entrance', 'Page-turn entrance', ent, width=340)

# scroll print re-run at the rules section (first wheel)
strip('scroll-print', 'Scroll-print re-run', [
    p('scroll-print', 'f-113-5047.png', -83, 'before'),
    p('scroll-print', 'f-114-5157.png', 27, ''),
    p('scroll-print', 'f-115-5162.png', 32, ''),
    p('scroll-print', 'f-116-5274.png', 144, ''),
    p('scroll-print', 'f-117-5282.png', 152, ''),
], crop=(60, 120, 960, 620), width=450)

# rail carrier: station switch -> morph -> settled
strip('rail-morph', 'Rail glyph morph', [
    p('rail-morph2', 'f-146-4454.png', 136, 'arrow'),
    p('rail-morph2', 'f-149-4480.png', 162, ''),
    p('rail-morph2', 'f-150-4492.png', 174, ''),
    p('rail-morph2', 'f-151-4503.png', 185, ''),
    p('rail-morph2', 'f-152-4517.png', 199, ''),
    p('rail-morph2', 'f-154-4537.png', 219, 'equals'),
], crop=(990, 70, 1180, 400), width=300)

# scrollbar hover + drag
strip('scrollbar', 'Custom scrollbar', [
    p('scrollbar', 'f-085-4004.png', 46, 'hover'),
    p('scrollbar', 'f-086-4035.png', 77, ''),
    p('scrollbar', 'f-087-4089.png', 131, ''),
    p('scrollbar', 'f-089-4553.png', 595, 'drag'),
    p('scrollbar', 'f-090-4561.png', 603, ''),
    p('scrollbar', 'f-093-4615.png', 657, ''),
], crop=(1030, 120, 1280, 480), width=250)

# rulebook hover re-print (the figure is reset, then printed back)
strip('rulebook-hover', 'Rulebook hover print', [
    p('rulebook-hover', 'f-109-4611.png', 172, 'reset'),
    p('rulebook-hover', 'f-110-4699.png', 260, ''),
    p('rulebook-hover', 'f-111-4788.png', 349, ''),
    p('rulebook-hover', 'f-112-4840.png', 401, ''),
    p('rulebook-hover', 'f-116-4908.png', 469, ''),
    p('rulebook-hover', 'f-124-4990.png', 551, ''),
], crop=(60, 180, 960, 620), width=450)

def pick(d, offsets, anchor):
    files = []
    for f in glob.glob(os.path.join(FR, d, 'f-*.png')):
        t = int(os.path.basename(f).split('-')[-1].split('.')[0])
        files.append((t, f))
    out = []
    for off in offsets:
        target = anchor + off
        best = min(files, key=lambda x: abs(x[0] - target))
        out.append((best[1], round(best[0] - anchor), ''))
    return out

# drawer (390 wide, full viewport)
strip('drawer', 'Drawer (390 wide)', pick('drawer', [0, 80, 160, 240, 320, 450, 650], 4700.7), width=300)

# footer tide
strip('footer-tide', 'Footer tide', pick('footer-tide', [0, 200, 400, 600, 800, 1000, 1300], 5281.1), width=340)

meta = json.load(open(os.path.join(FR, 'loupe2', 'meta.json')))
lp = []
W, H = 640, 420
for s in meta['shots']:
    im = Image.open(s['file']).convert('RGB')
    clipx = max(0, min(1280 - W, s['x'] - W / 2))
    clipy = max(0, min(720 - H, s['y'] - H / 2))
    d = ImageDraw.Draw(im)
    x0, y0 = s['x'] - 160 - clipx, s['y'] - 160 - clipy
    x1, y1 = x0 + 320, y0 + 320
    # dashed outline
    for xx in range(int(x0), int(x1), 12):
        d.line([(xx, y0), (min(xx + 6, x1), y0)], fill='#c81e1e', width=1)
        d.line([(xx, y1), (min(xx + 6, x1), y1)], fill='#c81e1e', width=1)
    for yy in range(int(y0), int(y1), 12):
        d.line([(x0, yy), (x0, min(yy + 6, y1))], fill='#c81e1e', width=1)
        d.line([(x1, yy), (x1, min(yy + 6, y1))], fill='#c81e1e', width=1)
    out = s['file'].replace('.png', '-outlined.png')
    im.save(out)
    lp.append((out, None, f"t={round(s['t'])}ms ({s['x']},{s['y']})"))
strip('loupe', 'Cursor loupe (red = 320px loupe)', lp, width=340)

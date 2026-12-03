import os, json, glob
from PIL import Image, ImageDraw
ROOT = r'C:\SNH\design\koval'
FR = os.path.join(ROOT, 'shots', 'frames', 'scrollbar')
meta = json.load(open(os.path.join(FR, 'meta.json')))
anchor = meta['trigger']
files = []
for f in glob.glob(os.path.join(FR, 'f-*.png')):
    t = int(os.path.basename(f).split('-')[-1].split('.')[0])
    files.append((t, f))
picks = []
seen = set()
for off, note in [(46, 'hover'), (77, ''), (131, ''), (595, 'drag'), (603, ''), (657, '')]:
    target = anchor + off
    best = min(files, key=lambda x: abs(x[0] - target))
    if best[1] in seen:
        continue
    seen.add(best[1])
    picks.append((best[1], round(best[0] - anchor), note))
W = 250; PAD = 8; LAB = 24
ims = []
for f, off, note in picks:
    im = Image.open(f).crop((1030, 120, 1280, 480))
    h = round(im.height * W / im.width)
    im = im.resize((W, h), Image.LANCZOS)
    ims.append((off, note, im))
H = max(i[2].height for i in ims) + LAB + PAD * 2
canvas = Image.new('RGB', (len(ims) * (W + PAD) + PAD, H), '#ececea')
d = ImageDraw.Draw(canvas)
for k, (off, note, im) in enumerate(ims):
    x = PAD + k * (W + PAD)
    canvas.paste(im, (x, LAB + PAD))
    d.rectangle([x, LAB + PAD, x + W - 1, LAB + PAD + im.height - 1], outline='#9a9a96')
    label = f'Custom scrollbar  {off:+d} ms' + (f'  [{note}]' if note else '')
    d.text((x + 2, 6), label, fill='#111110')
canvas.save(os.path.join(ROOT, 'shots', 'strip-scrollbar.png'))
print(canvas.size, picks)

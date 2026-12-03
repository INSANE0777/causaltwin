from PIL import Image
ref = Image.open(r'C:\SNH\design\koval\shots\ref-full-1280.png')
build = Image.open(r'C:\SNH\design\koval\shots\build-full-static-1280.png')
print('ref', ref.size, 'build', build.size)
h = max(ref.height, build.height)
w = 640
canvas = Image.new('RGB', (w * 2 + 12, h // 2), 'white')
canvas.paste(ref.resize((w, ref.height // 2), Image.LANCZOS), (0, 0))
canvas.paste(build.resize((w, build.height // 2), Image.LANCZOS), (w + 12, 0))
canvas.save(r'C:\SNH\design\koval\shots\compare-full-1280.png')
print('saved', canvas.size)

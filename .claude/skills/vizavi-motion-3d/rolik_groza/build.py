import re, base64, json, sys
scene = open('src/scene.js').read()
glue = open('src/glue.js').read()
scene = re.sub(r'^export (const|function|let)', r'\1', scene, flags=re.M)
scene = re.sub(r'^export \{[^}]*\};?\s*$', '', scene, flags=re.M)
mode = sys.argv[1] if len(sys.argv) > 1 else 'chat'
if mode == 'chat':
    imap = {"imports": {"three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js", "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"}}
    aud = [{"name": "Атмосфера", "src": "data:audio/mp4;base64," + base64.b64encode(open('zvuk/panel/ambience.m4a','rb').read()).decode()},
           {"name": "Эффекты", "src": "data:audio/mp4;base64," + base64.b64encode(open('zvuk/panel/effects.m4a','rb').read()).decode()}]
    out = 'гроза_над_полем.html'
else:
    imap = {"imports": {"three": "./three/three.module.js", "three/addons/": "./three/addons/"}}
    aud = [{"name": "Атмосфера", "src": "./zvuk/panel/ambience.wav"}, {"name": "Эффекты", "src": "./zvuk/panel/effects.wav"}]
    out = 'panel.html'
editor = open('../assets/vizavi-editor.js').read()
html = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Гроза над полем</title><style>html,body{{margin:0;background:#0d0f16}} #vz-frame{{width:auto !important;height:min(calc(100vh - 124px), calc((100vw - 380px) * 16 / 9)) !important;aspect-ratio:9/16 !important;}}</style>
<script type="importmap">{json.dumps(imap)}</script></head><body>
<script>window.__AUDIO__ = {json.dumps(aud, ensure_ascii=False)};</script>
<script type="module">
{scene}
{glue}
</script>
<script>
{editor}
</script>
</body></html>'''
open(out, 'w').write(html); print(out, len(html)//1024, 'KB')

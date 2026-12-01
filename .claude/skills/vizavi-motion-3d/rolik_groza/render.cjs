const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const [out, q, spec] = process.argv.slice(2);
  fs.mkdirSync(out, { recursive: true });
  let frames = [];
  if (spec.includes('-')) { const [a, b] = spec.split('-').map(Number); for (let i = a; i <= b; i++) frames.push(i); } else frames = spec.split(',').map(Number);
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 540, height: 960 } });
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') console.log('PAGE', m.type(), m.text().slice(0, 300)); });
  page.on('pageerror', (e) => console.log('PAGEERR', e.message));
  await page.goto('http://localhost:8123/render.html');
  await page.waitForFunction(() => window.sceneReady, null, { timeout: 120000 });
  await page.evaluate((q) => window.S.setQuality(q), Number(q));
  for (const f of frames) {
    const t0 = Date.now();
    const data = await page.evaluate((f) => { window.S.renderFrame(f); return window.S.canvas.toDataURL('image/png'); }, f);
    fs.writeFileSync(`${out}/f${String(f).padStart(4, '0')}.png`, Buffer.from(data.split(',')[1], 'base64'));
    console.log('frame', f, Date.now() - t0, 'ms');
  }
  await browser.close();
})();

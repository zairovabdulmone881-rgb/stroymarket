// ---------- подключение к панели правок ----------
document.body.appendChild(canvas);
const K = (name, key, min = 0, max = 2, step = 0.05) => ({ name, type: 'range', min, max, step, get: () => settings[key], set: (v) => { settings[key] = v; } });
window.vizaviScene = {
  title: 'Гроза над полем',
  fps: FPS, frames: FRAMES, width: W, height: H,
  canvas: renderer.domElement, three: THREE, scene, camera,
  renderFrame, setQuality, aimCamera, saveQuality: 24,
  sceneKnobs: [
    K('Яркость кадра', 'exposure', 0.5, 1.8), K('Размытие фона', 'dof', 0, 3), K('Толщина контуров', 'outline', 0, 2.5),
    K('Виньетка', 'vignette', 0, 2.5), K('Зерно', 'grain', 0, 3), K('Туман', 'fog', 0, 3), K('Сила ветра', 'wind', 0, 2),
  ],
  shots: [
    { name: 'Сцена 1: тёплое поле', from: 0, to: 77, knobs: [K('Солнце', 'sun', 0, 2), K('Сила ветра', 'wind', 0, 2)] },
    { name: 'Сцена 2: туча и дождь', from: 78, to: 164, knobs: [K('Дождь', 'rain', 0, 2), K('Туман', 'fog', 0, 3)] },
    { name: 'Сцена 3: удар молнии', from: 165, to: 224, knobs: [K('Вспышка молнии', 'flash', 0, 2), K('Размытие фона', 'dof', 0, 3)] },
    { name: 'Сцена 4: горящее дерево', from: 225, to: 299, knobs: [K('Огонь', 'fire', 0, 2), K('Дождь', 'rain', 0, 2)] },
  ],
  audio: window.__AUDIO__ || [
    { name: 'Атмосфера', src: './zvuk/panel/ambience.wav' },
    { name: 'Эффекты', src: './zvuk/panel/effects.wav' },
  ],
};
window.sceneReady = true;

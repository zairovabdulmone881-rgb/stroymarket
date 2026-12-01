# Тестовый 2.5D-ролик — test_25d.mp4 (10 с, 1080x1920, 30 fps, только звуковые эффекты)

```
python3 make_placeholder_bg.py ../bg      # только если в bg/ нет 01.png / 02.png (рисует временные фоны)
python3 build_layers.py ../bg layers      # Depth Anything V2 (CPU) → 4 слоя + инпейнтинг OpenCV
python3 render.py layers test_25d.mp4     # кадры + звук → mp4
python3 render.py layers chk --frames 30,130,211   # отдельные кадры для проверки
```
Зависимости: torch (cpu), transformers, opencv-python-headless, scipy, numpy, ffmpeg.
Для настоящих фонов поправить в начале render.py: STRIKE (верхушка дерева на 02.png), DISTANT, маршрут героя.

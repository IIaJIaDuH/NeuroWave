# DJ Franky

![Френки реагирует на демо-бас, подмигивает, смеётся и имитирует речь](franky-demo.webp)

## Запуск демо

Из корня NeuroWave в окружении Python 3.10+:

```sh
python -m pip install -e '.[ui]'
python -m neurowave.ui.franky.demo
```

Окно даёт проверить обе стороны подмигивания, мимику, движение век, имитацию речи и кивки. Демо подаёт синтетические импульсы с регулируемым BPM. Выберите событие плеера и нажмите «Подать событие», чтобы проверить [правила автоэмоций](../../../../docs/brand/FRANKY-REACTION-RULES.md). Кнопка «Покой» выключает импульсы и возвращает лицо к спокойной улыбке. «Меньше движения» отключает автоэмоции, автоматическое моргание, кивки и пульсацию света, сохраняя ручные команды мимики.

## Подключение к NeuroWave

Виджет `FrankyWidget` из `neurowave.ui.franky.widget` добавляется в обычный Qt-лейаут. [Пакет персонажа](../../../../src/neurowave/ui/franky) включает спрайты при установке, поэтому разработчику достаточно передать виджету состояние транспорта и кадры анализатора.

```python
from PySide6.QtCore import Qt
from neurowave.ui.franky.widget import FrankyWidget

franky = FrankyWidget(parent=panel)
layout.addWidget(franky)

# Сигналы адаптера транспорта и анализатора.
transport.playing_changed.connect(franky.set_playing, Qt.ConnectionType.QueuedConnection)
transport.generation_changed.connect(franky.set_generation, Qt.ConnectionType.QueuedConnection)
transport.reaction_event.connect(franky.react, Qt.ConnectionType.QueuedConnection)
analyzer.frame_ready.connect(franky.feed_analysis, Qt.ConnectionType.QueuedConnection)
franky.set_playing(transport.is_playing())
```

| Вход | Действие |
| --- | --- |
| `set_playing(bool)` | При паузе или остановке прежний бас сбрасывается, свет и положение головы возвращаются к покою. |
| `set_generation(int)` | Обновляет контекст при смене трека, перемотке или остановке. |
| `set_automatic_reactions(bool)` | Включает автоэмоции по выбору пользователя. |
| `react(ReactionEvent)` | Принимает событие с монотонным временем и поколением контекста. |
| `feed_analysis(AnalysisFrame)` | Принимает уровни 0…1 и подтверждённые удары с монотонным временем и поколением. Рекомендуемая подача 20–60 раз/с. |
| `feed_audio(bass, energy, beat=None)` | Прямой вход для головы и подсветки. Сигнал Qt может быть `Signal(float, float)` или `Signal(float, float, bool)`. |
| `express(name, duration=None)` | Временная мимика. Новая команда заменяет текущую. Длительность в секундах. `neutral` снимает текущую мимику. |
| `speak(duration)` | Цикл положений рта на заданное число секунд. Для озвученной реплики передайте длительность из TTS. |
| `set_reduced_motion(bool)` | Переключает режим с уменьшенным движением. |

`beat=True` отмечает один удар. `beat=False` означает кадр без удара от анализатора с собственным детектором. При двух аргументах движок сам ищет перепад баса и подавляет повторную реакцию на протяжную ноту. Через 450 мс без новых кадров кивок и свет затухают. Скрытый виджет приостанавливает отрисовку и очищает последний кадр звука. В покое остаётся редкое моргание.

Доступные команды мимики:

```text
neutral  blink  wink-left  wink-right  smile  smirk  grin  laugh  annoyed  surprise
```

Стороны подмигивания указаны со стороны зрителя.

## Риг и исходная графика

[Карта рига](../../../../src/neurowave/ui/franky/art/franky-rig.json) задаёт сцену **1414×1334 px**, порядок отрисовки, координаты спрайтов и шейный шарнир **(707, 880)**. Туловище закреплено на сцене. Голова, волосы, глаза, рот, визор, оголовье и обе чашки следуют за шарниром. Передний край горловины закреплён на туловище и перекрывает нижнюю часть шеи при наклоне до 4° и смещении до 9 px. Световые слои визора и чашек следуют за головой, нагрудный эквалайзер остаётся на туловище. Нижняя часть туловища намеренно кадрируется сценой.

В [source](source) лежат девять оригинальных изображений и иллюстрация сборки. Исходники различались по позе и освещению. Риг сводит их в общую координатную систему с мягкой маской вокруг рта. На крупных планах при смене мимики возможен небольшой перепад тона кожи. Цельный портрет доступен в `source/master.png` для статичного показа. Реестр файлов и контрольные суммы лежат рядом с исходниками.

Для пересборки поставьте Pillow в локальное Python-окружение и выполните из корня репозитория:

```sh
sha256sum -c assets/brand/franky/rig/SHA256SUMS
python assets/brand/franky/rig/build.py \
  --source assets/brand/franky/rig/source \
  --output src/neurowave/ui/franky/art
```

Проверка в Qt без экрана:

```sh
QT_QPA_PLATFORM=offscreen python -m pytest tests/test_franky_motion.py tests/test_franky_reactions.py tests/test_franky_qt.py
```

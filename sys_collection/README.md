Система имитирует сбор телеметрии из четырёх независимых источников, проверяет значения, 
сохраняет корректные измерения в SQLite и поддерживает 20 трендов.

- 4 независимых источника по 1000 объектов.
- Каждый источник каждую секунду изменяет случайные 100–600 объектов.
- Каждую секунду собирается полный снимок из 4000 значений, включая неизменившиеся.
- Пятый компонент — `Processor` — проверяет типы данных и индивидуальные ограничения объектов.
- Некорректные значения не записываются в БД и попадают в журнал приложения с причиной отклонения.
- SQLite работает в режиме WAL и с `synchronous=FULL`.
- Собственный WAL предварительно фиксирует пакет измерений на диске. После сбоя незавершённые пакеты повторно применяются при запуске.
- Повторная запись защищена идентификатором операции и таблицей `applied_batches`.
- Для каждого из 20 трендовых объектов хранится не более 3600 последних точек.
- Старые измерения экспортируются в JSONL-архив и удаляются из рабочей таблицы SQLite после успешной записи архива.
- API предоставляет конфигурацию, объекты, источники, требования, изменения, тренды, статистику и проверку значений.


py -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

## tests
python -m compileall -q app tests main.py
python -m pytest -v

После запуска:

- API: `http://127.0.0.1:8000`
- Интерактивная документация: `http://127.0.0.1:8000/docs`
- Проверка состояния: `http://127.0.0.1:8000/health`


## logs
Get-Content .\logs\system.log -Encoding UTF8 -Tail 30
ин риал тайм:
Get-Content .\logs\system.log -Encoding UTF8 -Wait
Get-Content .\logs\archive_wal.jsonl -Tail 10
кастом вал:
Get-Content .\logs\measurements_wal.jsonl -Tail 10        

## нагрузка
python main.py --load-test --seconds 10 
## проверка архивирования
python -c "from pathlib import Path; from app.core import CollectionSystem; s=CollectionSystem(Path('.'), retention_seconds=5); print(s.archive_old_measurements())"

## Как устроен собственный WAL

1. Перед записью пакета в SQLite система добавляет в `logs/measurements_wal.jsonl` запись `BEGIN` со всеми валидными измерениями.
2. Запись сбрасывается на диск через `flush` и `fsync`.
3. После этого пакет сохраняется одной транзакцией SQLite.
4. После успешного commit в WAL добавляется `COMMIT`.
5. Если процесс завершился между шагами, при следующем запуске незавершённые `BEGIN` повторно применяются.
6. Таблица `applied_batches` не позволяет записать один пакет повторно, если SQLite успела применить транзакцию до сбоя.

У SQLite также включён собственный WAL-режим. Собственный WAL приложения и встроенный WAL SQLite решают разные задачи.

Полный снимок содержит 4000 измерений за цикл, то есть при одном цикле в секунду — до 14,4 млн измерений в час 
до учёта отклонённых значений. По умолчанию рабочая таблица хранит данные за последний час; 
более старые записи переносятся в JSONL-файлы каталога `archive`. 
Период хранения можно изменить аргументом `--retention-seconds` или переменной окружения `ARCHIVE_RETENTION_SECONDS`.

WAL защищает от обычного аварийного завершения процесса и позволяет повторить незавершённую транзакцию. 
Он не защищает от физической потери или повреждения самого диска.

## очистить проект 
Remove-Item .\logs -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item .\database\measurements.sqlite3* -Force -ErrorAction SilentlyContinue
Remove-Item .\archive\* -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item .\.venv -Recurse -Force -ErrorAction SilentlyContinue

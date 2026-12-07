# Лабораторна робота 5. Потокобезпечна структура даних, варіант 14

Пріоритетна черга задач місткістю 64 (структура С4) на двійковій купі, n = 3 потоки: потоки 1 і 3 записують (push, за ним pop), потік 2 читає (peek_max і size порівну). Доступ синхронізується глобальним замком або RWLock на `threading.Condition`.

Звіт лежить у файлі [REPORT.md](REPORT.md).

## Що потрібно

Python 3.11 або новіший.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Що де лежить

- `pq/heap.py` - пріоритетна черга на двійковій купі
- `pq/locks.py` - глобальний замок і RWLock з політиками writer, reader, phase
- `test_pq.py` - перевірка порядку купи і взаємного виключення в RWLock
- `bench.py` - стенд
- `analyze.py` - таблиці 1-6 і діаграми
- `results/lab5/` - результати прогонів, `docs/lab5/` - діаграми

## Прогони

```bash
python test_pq.py
python bench.py all
python analyze.py
```

`bench.py all` виконує по черзі:

```bash
python bench.py info
python bench.py check --duration 3
python bench.py x1 --sync global
python bench.py x1 --sync rw
python bench.py run --sync global
python bench.py run --sync rw
python bench.py run --sync rw --policy reader --runs 1
python bench.py run --sync rw --policy phase --runs 1
```

Кожен прогін триває 10 с після прогріву 1 с, прогони `x1` і `run` повторюються 3 рази.

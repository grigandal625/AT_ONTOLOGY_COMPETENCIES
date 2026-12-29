# AT_ONTOLOGY_COMPETENCIES

Компонент формирования модели целевых компетенций курса/дисциплины (F_k, процедура из `docs/general/theory/spec.md`).

Типы компетенций и иерархии разрешаются с учётом транзитивных импортов модели
онтологии.

## Возможности

- Просмотр доступных онтологий (открытые и, при наличии токена, личные) с фильтрацией по моделям онтологий.
- Просмотр дерева целевых компетенций онтологии и CRUD компетенций:
  - создание корневых и дочерних компетенций (код и описание);
  - изменение кода и описания;
  - удаление компетенции с подъёмом её дочерних компетенций к родителю удаляемой (или в корень);
  - иерархия строится связями настроенного типа `competence_hierarchy_relationship_type_name`.
- Проверка уникальности кода компетенции в пределах онтологии (без учёта регистра и пробелов по краям).
- Копирование выбранных компетенций (и их иерархии) из другой доступной онтологии с совместимой моделью.
- Настройки совместимости моделей онтологий (`OntologyModelSettings` из БД `structure` компонента `F_s`).
- HTTP API (`adrf` + `drf-spectacular`) и `at_queue`-компонент `ATOntologyCompetencies`.
- Обучающие воздействия в текущую версию не входят и находятся в разработке (UI-заглушки нет).

## Требования

- Python 3.12, Poetry
- RabbitMQ и запущенный `at_queue`
- `AT_USER_NG` (`AuthWorker`) для авторизации
- Общая онтологическая БД (`ontology`) и БД настроек совместимости `AT_ONTOLOGY_STRUCTURE` (`structure`)
- PostgreSQL для production (SQLite для локальной разработки)

## Переменные окружения

Полный список и значения по умолчанию — в `.env.sample`.

| Переменная | Назначение | Значение по умолчанию |
|---|---|---|
| `DB_ENGINE` | Движок служебной БД Django (`default`) | `sqlite` |
| `DB_NAME` | Имя/путь служебной БД (`default`) | `at_ontology_competencies.sqlite3` |
| `DB_USER`, `DB_PASS`, `DB_HOST`, `DB_PORT` | Доступ к PostgreSQL для `default` | `at_ontology_competencies`, `postgres`, `5432` |
| `ONTOLOGY_DB_ENGINE` | Движок общей онтологической БД (`ontology`) | `sqlite` |
| `ONTOLOGY_DB_NAME` | Имя/путь общей онтологической БД | `at_ontology.sqlite3` |
| `ONTOLOGY_DB_USER`, `ONTOLOGY_DB_PASS`, `ONTOLOGY_DB_HOST`, `ONTOLOGY_DB_PORT` | Доступ к PostgreSQL для `ontology` | `at_ontology`, `postgres`, `5432` |
| `STRUCTURE_DB_ENGINE` | Движок БД настроек `F_s` (`structure`) | `sqlite` |
| `STRUCTURE_DB_NAME` | Имя/путь БД настроек `OntologyModelSettings` | `at_ontology_structure.sqlite3` |
| `STRUCTURE_DB_USER`, `STRUCTURE_DB_PASS`, `STRUCTURE_DB_HOST`, `STRUCTURE_DB_PORT` | Доступ к PostgreSQL для `structure` | `at_ontology_structure`, `postgres`, `5432` |
| `AT_ONTOLOGY_COMPETENCIES_HOST`, `AT_ONTOLOGY_COMPETENCIES_PORT` | Адрес HTTP-сервера | `localhost`, `8000` |
| `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOW_ALL_ORIGINS`, `CORS_ALLOWED_ORIGINS` | Настройки Django/CORS | см. `.env.sample` |
| `AT_ONTOLOGY_COMPETENCIES_DEFAULT_MODELS` | Имена моделей онтологий через запятую для фильтрации по умолчанию (пусто — все совместимые) | пусто |
| `RABBITMQ_URL`, `RABBITMQ_HOST`, `RABBITMQ_PORT`, `RABBITMQ_LOGIN`, `RABBITMQ_PASSWORD`, `RABBITMQ_VHOST`, `RABBITMQ_SSL` | Подключение к RabbitMQ / `at_queue` | `localhost`, `5672`, `guest`/`guest`, `/` |

Приоритет источников настроек: CLI-аргументы `python -m at_ontology_competencies` > переменные окружения > `.env` > значения по умолчанию.

CLI-флаги: `--server-host`, `--server-port`, RabbitMQ `--url`, `--host`, `--port`, `--login`, `--password`, `--virtualhost`, `--ssl` (см. `core/arguments.py`).

## Стандартные модели и запуск

При старте `python -m at_ontology_competencies` выполняются:
1. миграции `default` (`migrate --database=default`), `ontology` (`--database=ontology`) и настроек `course_structure` в `structure`;
2. загрузка отсутствующих стандартных моделей онтологий (`normative-types`, `applied-course-discipline-types-v20_12_2026`) из пакета `at-ontology` (`at_ontology.model_definitions.load_standard_models_if_missing()`);
3. создание суперпользователя Django по `DJANGO_SUPERUSER_*` (`createsuperuser --no-input`); если переменные не заданы — fallback-создание временного суперпользователя `admin` / `1=qpALzm` в служебной БД `default`, если его нет;
4. запуск ASGI-сервера с lifespan-компонентом `at_queue` `ATOntologyCompetencies` (компонент кладётся в `scope["components"]`).

В production миграции общей `ontology`-БД и БД `structure` должны применяться контролируемо (например, однократно при развёртывании), чтобы несколько компонентов не запускали их одновременно. Схема настроек `course_structure` обычно создаётся компонентом `F_s`.

Модели также можно загрузить вручную командой `load_ontology_model` из `at-ontology`, указав путь к YAML-файлу из `at_ontology/model_definitions`.

## Запуск и проверка

```bash
poetry install
cp .env.sample .env
poetry run python -m at_ontology_competencies
poetry run python -m at_ontology_competencies call_command <command> [args]   # Django management-команда без запуска сервера
poetry run python manage.py test
poetry run python manage.py check
poetry build
```

Текущий набор тестов: **56 тестов** (сервис компетенций/иерархии/настроек/прав, API, уникальность кода, копирование, `at_queue`-компонент). `pre-commit run --all-files` выполняется пользователем (git-операции — на его стороне).

## API

Префикс `/api/` (все UUID передаются строками; ошибки стандартные DRF: 400/401/403/404/409/503).

### Чтение моделей и онтологий

- `GET /api/ontology-models/` — все модели онтологий с `id, name, label, description, compatible, errors`; `?compatible=true` — только совместимые.
- `GET /api/ontology-models/{id}/vertex-types/`, `GET /api/ontology-models/{id}/relationship-types/`, `GET /api/ontology-models/{id}/properties/?type_name=...` — варианты типов/свойств из БД (свойства с учётом наследования) для селектов настроек.
- `GET /api/ontologies/?models=<имя1>,<имя2>` — `{"public": [...], "personal": [...]}`; `personal` заполняется только при валидном токене; query `models` поддерживает запятые и повторяющиеся параметры; без параметра используются `AT_ONTOLOGY_COMPETENCIES_DEFAULT_MODELS`, а если пусто — все совместимые модели; неизвестное имя модели — 400.
- `GET /api/ontologies/{ontology_id}/` — детали онтологии.

### Компетенции

- `GET /api/ontologies/{ontology_id}/competencies/` — дерево компетенций:
  ```json
  {
    "ontology": {"id": "...", "name": "...", "label": "...", "description": "...", "user_id": null},
    "tree": [
      {
        "id": "...", "name": "competence_ab12cd34", "label": "ПК-2",
        "code": "ПК-2", "description": "Описание", "parent_id": null,
        "children": [...]
      }
    ]
  }
  ```
- `POST /api/ontologies/{ontology_id}/competencies/` — создать компетенцию.
  Тело: `{"code": "ПК-2", "description": "Описание", "parent_id": "uuid | null"}` (`parent_id` опционален; `null`/отсутствие — корневая). Ответ `201` — плоский объект компетенции.
- `GET /api/ontologies/{ontology_id}/competencies/{competence_id}/` — плоский объект компетенции (`id, name, label, code, description, parent_id`).
- `PATCH /api/ontologies/{ontology_id}/competencies/{competence_id}/` — частичное изменение `{"code"?: "...", "description"?: "..."}`. `PUT` не поддерживается.
- `DELETE /api/ontologies/{ontology_id}/competencies/{competence_id}/` — удалить компетенцию с подъёмом дочерних к её родителю (или в корень); ответ `204`.
- `POST /api/ontologies/{ontology_id}/competencies/copy/` — скопировать компетенции из другой онтологии (см. ниже).

### Настройки совместимости моделей

- `GET/POST /api/ontology-model-settings/`, `GET/PATCH/DELETE /api/ontology-model-settings/{id}/` — `OntologyModelSettings` из БД `structure` (чтение открыто; мутации только суперпользователю: без токена 401, не-суперпользователь 403).
- `GET /api/ontology-model-settings/defaults/` — значения по умолчанию для всех полей.
- `/api/schema/`, `/api/swagger/`, `/api/redoc/` — OpenAPI/Swagger/Redoc.

## Формат компетенции, проверки и уникальность кода

- Компетенция — вершина `Vertex` типа `competence_type_name` из `OntologyModelSettings` (по умолчанию `CourceDiscipline.vertex_types.Competence`), свойства `code`/`description` — значения `VertexPropertyAssignment` по настроенным определениям (`competence_code_field_name`/`competence_description_field_name`; имена ищутся по `derived_from`).
- При создании/изменении `code` и `description` должны быть непустыми строками после `strip()`; при `PATCH` пустой payload или пустое переданное поле — 400.
- `name` вершины генерируется как `competence_<8 hex>` (уникально в онтологии); `label` синхронизируется с `code`.
- **Уникальность кода:** в пределах онтологии код сравнивается после `strip()` регистронезависимо (`ПК-2` и `пк-2` — дубликат). Дубликат → `400 {"code": "Компетенция с таким кодом уже существует в онтологии"}`. При `PATCH` сама компетенция исключается из проверки. Legacy-дубликаты в БД не удаляются автоматически.
- При чтении поддерживаются legacy-значения: строка, словарь с ключом-именем свойства, отсутствие/невалидное значение → `""`. Дерево устойчиво к циклам и нескольким родителям (детерминированный выбор родителя, все вершины сохраняются).

## Копирование модели компетенций

`POST /api/ontologies/{ontology_id}/competencies/copy/`

```json
{
  "source_ontology_id": "uuid",
  "competence_ids": ["uuid", "uuid"]
}
```

Правила:
- Запись в целевую онтологию — по стандартным правилам доступа; чтение исходной — по стандартным правилам (личная исходная доступна только владельцу). Копирование из онтологии в саму себя запрещено (400).
- И исходная, и целевая онтологии должны иметь совместимую модель (иначе 409); настройки совместимости применяются к каждой онтологии отдельно (могут различаться модели/имена типов/свойств).
- Копируются только компетенции (`code`, `description`) и их иерархия; связи `CompetenceToElement` с элементами курса не копируются. Непустой `code` обязателен.
- Выбранные коды не должны дублироваться в целевой онтологии (даже с другим описанием) или среди выбранных — 400 с ошибкой поля `competence_ids`.
- Вместе с каждой выбранной компетенцией копируются все её предки по дереву источника: недостающие создаются, существующие в целевой онтологии (по нормализованному коду) переиспользуются без дублирования и без изменения описания.
- Связи настроенного типа иерархии создаются: существующий родитель → новая вершина; новая вершина → существующий родитель; новая вершина → существующая дочерняя вершина (если у неё ещё нет родителя; при наличии другого родителя связь не создаётся, второй родитель не добавляется). Дубли связей не создаются.
- При ошибке частично созданные вершины и связи откатываются.
- Ответ `201`:
  ```json
  {
    "copied_count": 2,
    "competencies": [
      {"id": "...", "name": "...", "label": "A", "code": "A", "description": "...", "parent_id": null},
      {"id": "...", "name": "...", "label": "B", "code": "B", "description": "...", "parent_id": "..."}
    ],
    "links": [
      {"parent_id": "...", "child_id": "..."}
    ]
  }
  ```
  `competencies` — только новые вершины (в порядке «родитель раньше потомка»); `links` — созданные связи иерархии (для локального обновления дерева на фронтенде, включая перенос существующих дочерних вершин).

## `at_queue`-компонент `ATOntologyCompetencies`

Методы компонента (async, при переданном `auth_token` проверяют его через `AuthWorker.verify_token`; права/ошибки как в HTTP API):
- `list_ontology_models(auth_token=None) -> list[dict]`
- `list_ontologies(model_names=None, auth_token=None) -> dict`
- `get_competence_structure(ontology_id, auth_token=None) -> list[dict]` (корни дерева)
- `get_competences(ontology_id, auth_token=None) -> list[dict]` (плоский список с `parent_id`)
- `get_competence(ontology_id, competence_id, auth_token=None) -> dict`
- `create_competence(ontology_id, data, auth_token=None) -> dict`
- `update_competence(ontology_id, competence_id, data, auth_token=None) -> dict`
- `delete_competence(ontology_id, competence_id, auth_token=None) -> None`
- `copy_competences(ontology_id, data, auth_token=None) -> dict`

## Авторизация и права

Заголовок `Authorization: Token <token>`; токен проверяется через `AuthWorker.verify_token` / `me` (`AT_USER_NG`) по `at_queue`.

- Открытые онтологии (`user_id IS NULL`) доступны для чтения и записи (CRUD компетенций, копирование в неё) без токена.
- Личные онтологии (`user_id IS NOT NULL`) видны и редактируются только владельцу с валидным токеном:
  - чтение анонимом/другим пользователем → 404;
  - запись анонимом → 401, другим пользователем → 404.
- Невалидный токен → 401; недоступность `AuthWorker` → 503.
- Настройки совместимости: чтение открыто, мутации только суперпользователю.

## Примечание

Обучающие воздействия в текущую версию не входят и находятся в разработке (UI-заглушки нет).

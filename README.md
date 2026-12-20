# ticketing-service

Сервис **Ticketing & Payments** системы Tusumba: настройка продажи, билеты, покупка и оплата, записи на бесплатные мероприятия, статистика продаж.

**Ответственный:** Егор Лаухин (задача #18892).

## Что делает

- настройка продажи билетов: цена и количество;
- билеты создаются заранее строками со статусом `available`, `reserved`, `sold`; покупка резервирует их в транзакции (`FOR UPDATE SKIP LOCKED`) на ограниченное время;
- создание платежа у платёжного провайдера, приём webhook с проверкой подписи и защитой от повторной обработки;
- записи на бесплатные мероприятия, в том числе анонимные и «только для друзей»;
- список участников, «кто из друзей идёт» (данные о друзьях берёт у Identity);
- статистика продаж мероприятия (`sales_stats`);
- фоновая задача возвращает просроченные резервы в продажу.

База данных `ticketing_db`: `ticket_sales_settings`, `tickets`, `payments`, `registrations`, `sales_stats`.

## API

Внешний: `GET` и `PUT /v1/events/{id}/ticket-settings`, `POST /v1/events/{id}/purchases`, `GET /v1/purchases/{id}`, `GET /v1/me/tickets`, `GET /v1/tickets/{id}`, `PUT` и `DELETE /v1/events/{id}/registration`, `GET /v1/me/registrations`, `GET /v1/events/{id}/participants`, `GET /v1/events/{id}/friends-going`, `GET /v1/events/{id}/stats/sales`. Webhook провайдера: `POST /webhooks/payments`.

Внутренний (с `X-Service-Token`): `GET /internal/events/stats` - участники и продажи по мероприятиям для статистики секции в events-service (#19707).

События в брокер: `TicketPurchased`, `RegistrationChanged`.

Зависит от: `events-service` (права пользователя на мероприятии), `identity-service` (друзья).

Закрывает требования: #18099, #18100, #18101, #18102 (часть про статистику продаж), #18114, #18115, #18116.

## Стек

Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL 16, RabbitMQ (FastStream). Платёжный провайдер выбирается командой (кандидат — ЮKassa).

## Что уже сделано

- таблица `registrations` в схеме PostgreSQL `ticketing` (миграция Alembic), одна запись на пару «мероприятие, пользователь» (#19051);
- `PUT /v1/events/{id}/registration` - «Пойду» или «Интересно» на бесплатное мероприятие, видимость `public`, `friends_only`, `anonymous`; повторный запрос меняет статус и видимость записи, а не создаёт вторую;
- `DELETE /v1/events/{id}/registration` - отмена записи; запись по купленному билету и запись на прошедшее мероприятие не отменяются;
- `GET /v1/me/registrations` - мои записи, новые первыми, пагинация `page` и `size`;
- признак `is_free`, дату и статус мероприятия сервис берёт у events-service (`GET /internal/events/{id}`); мероприятие прошло, если его дата раньше сегодняшней по Новосибирску или статус `held`, `not_held`;
- после создания, изменения или отмены записи в брокер через outbox уходит `RegistrationChanged`;
- `GET /v1/events/{id}/participants` - участники мероприятия в порядке записи, видят владелец и администратор, остальные получают 403; у анонимного участника `user_id` равен null (#19052). Роль проверяется через `PermissionsClient` из tusumba-common, ответ Events кешируется в Redis.
- `GET /v1/events/{id}/friends-going` получает подтверждённых друзей текущего пользователя из `GET /internal/users/{id}/friends` в Identity. Возвращает их записи «Пойду» и «Интересно» с видимостью `public` и `friends_only`, включая записи с источником `ticket`. Если подходящих друзей нет, список пуст. Ошибка Identity возвращается как `503 service_unavailable`.

Продажа и покупка билетов - в следующих задачах.

## Запуск

Сервис создан из [service-template](https://github.com/tusumba/service-template). Окружение целиком поднимается из репозитория `deploy`.

```bash
uv sync
cp .env.example .env
uv run python -m tusumba_common.testing dev-keys   # тестовая пара ключей, впишите public.pem в JWT_PUBLIC_KEY
docker compose up -d postgres rabbitmq
uv run alembic upgrade head
uv run --env-file .env uvicorn app.main:create_app --factory --reload
```

| Переменная | По умолчанию | Что это |
|---|---|---|
| `DATABASE_URL` | обязательна | `postgresql+asyncpg://user:password@host:5432/db` |
| `RABBITMQ_URL` | обязательна | адрес RabbitMQ |
| `EVENTS_URL` | `http://events:8000` | адрес events-service для `/internal` |
| `IDENTITY_URL` | `http://identity:8000` | адрес identity-service для `/internal` |
| `REDIS_URL` | пусто | кеш прав на мероприятие; без него права запрашиваются у Events каждый раз |
| `PAYMENT_SHOP_ID`, `PAYMENT_SECRET_KEY` | пусто | Доступ к магазину ЮKassa для создания платежей. Для ручной проверки используйте тестовый магазин. |
| `PAYMENT_RETURN_URL` | пусто | Адрес возврата в приложение после оплаты. В адрес можно включить `{purchase_id}`. |
| `RESERVATION_TTL_MINUTES` | 15 | Срок резерва в минутах. |
| `FRIENDS_STUB` | `{}` | заглушка друзей до Спринта 3: `{"<user_id>": ["<friend_id>"]}`, дружба взаимная |
| `JWT_PUBLIC_KEY` | обязательна | публичный ключ Identity в PEM (tusumba-common) |
| `SERVICE_TOKEN` | обязательна | сервисный токен для `X-Service-Token` (tusumba-common) |

## Проверки

### Вебхук тестового магазина ЮKassa (#19698)

1. В кабинете ЮKassa создайте или выберите тестовый магазин. Передайте его ID и секретный ключ
   сервису Ticketing через секреты окружения `YOOKASSA_TEST_SHOP_ID` и `YOOKASSA_TEST_SECRET_KEY`.
2. На шлюзе стенда направьте `POST /webhooks/payments` в Ticketing без JWT. Ограничьте маршрут
   [адресами ЮKassa](https://yookassa.ru/developers/using-api/webhooks#ip), проверяя IP на входном
   прокси. В настройках HTTP-уведомлений тестового магазина укажите
   `https://<домен-стенда>/webhooks/payments` и выберите `payment.waiting_for_capture`,
   `payment.succeeded` и `payment.canceled`.
3. [Проведите тестовый платёж](https://yookassa.ru/developers/payment-acceptance/testing-and-going-live/testing)
   в том же магазине. Проверьте HTTP 200 в журнале шлюза и строку
   «Принят тестовый вебхук ЮKassa» с тем же ID платежа в журнале Ticketing.

Обработчик сверяет платёж через API ЮKassa и принимает только объекты с `test: true`.
Приём уведомления на этом этапе только фиксируется в журнале.

### Автоматические проверки

Тестам нужен Docker: PostgreSQL и RabbitMQ поднимаются через testcontainers.

```bash
uv run ruff format .
uv run ruff check .
uv run mypy app tests migrations
uv run pytest
```

## Документация

- [OpenAPI v1](docs/openapi.yaml) - API раздела «Билеты и записи» архитектуры.
- [Модель данных](docs/data-model.md) - таблицы записей, билетов, резервов и платежей, коды ошибок.
- [Сценарий оплаты](docs/purchase-flow.md) - статусы покупки и платежа, успех, отказ, повторный webhook, просроченный резерв (Спринт 3).

Wiki проекта: https://ai.nsu.ru/projects/tusumba/wiki/Архитектура. Контракт API: OpenAPI v1 (#18892). Задачи ведутся в Redmine: https://ai.nsu.ru/projects/tusumba. Issues и Wiki GitHub выключены.


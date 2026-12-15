# Модель данных Ticketing & Payments

Задача: [#18892 - OpenAPI v1 и модель данных: Ticketing & Payments](https://ai.nsu.ru/issues/18892).
Источник: [архитектура Tusumba](https://ai.nsu.ru/projects/tusumba/wiki/Архитектура),
раздел «Ticketing & Payments (ticketing_db)».

Настройки продажи и билеты хранятся в `ticket_sales_settings` и `tickets`. Покупки хранятся в `reservations`, платежи — в `payments`. Статистика продаж запланирована на Спринт 3. Сценарий оплаты описан в [purchase-flow.md](purchase-flow.md).
Суммы хранятся в копейках (`integer`), валюта - `RUB`.

## registrations

Записи пользователей на мероприятия: бесплатные и созданные покупкой билета.

| Поле | Тип | Ключ |
|---|---|---|
| id | uuid | PK |
| event_id | uuid | |
| user_id | uuid | |
| status | enum (going, interested) | |
| visibility | enum (public, friends_only, anonymous) | |
| source | enum (free_signup, ticket) | |
| created_at | timestamptz | |

Уникальность: (`event_id`, `user_id`) - одна запись пользователя на мероприятие.

- `status`: `going` - «Пойду», `interested` - «Интересно».
- `source`: `free_signup` - бесплатная запись; `ticket` - запись создана при успешной оплате
  (`status = going`, `visibility = public`).
- Отмена бесплатной записи удаляет строку, запись с `source = ticket` отменить нельзя.

## ticket_sales_settings

Настройки продажи билетов платного мероприятия. Платное оно или нет, определяет `is_free`
у events-service, строка настроек может появиться позже самого мероприятия.

| Поле | Тип | Ключ |
|---|---|---|
| event_id | uuid | PK |
| price_amount | integer | |
| currency | text | |
| quantity | integer | |
| sales_open | boolean | |
| updated_at | timestamptz | |

## tickets

Билеты. Создаются заранее по `quantity` из настроек продажи.

| Поле | Тип | Ключ |
|---|---|---|
| id | uuid | PK |
| event_id | uuid | FK → ticket_sales_settings.event_id |
| status | varchar | CHECK: available, reserved, sold |
| reservation_id | uuid, null | Связь с reservations после реализации покупки |
| owner_id | uuid, null | |
| code | text, null | UNIQUE |
| price_amount | integer, null | |
| sold_at | timestamptz, null | |

Индекс: (`event_id`, `status`) - поиск свободных билетов.

- `available` - билет свободен, `reservation_id` и `owner_id` пустые;
- `reserved` - билет зарезервирован покупкой `reservation_id`;
- `sold` - билет оплачен, заполнены `owner_id`, `code` (для QR), `price_amount` (цена на момент покупки) и `sold_at`.

## reservations

Резервы билетов. Одна строка - одна покупка (`/v1/purchases/{id}`).

| Поле | Тип | Ключ |
|---|---|---|
| id | uuid | PK |
| event_id | uuid | |
| user_id | uuid | |
| quantity | integer | |
| total_amount | bigint | |
| status | enum (pending, paid, expired, failed) | |
| idempotency_key | uuid | |
| expires_at | timestamptz | |
| created_at | timestamptz | |

Уникальность: (`user_id`, `idempotency_key`) - защита от двойной покупки.
Индекс: (`status`, `expires_at`) - фоновая задача ищет просроченные резервы.

- `pending` - билеты зарезервированы, ждём оплату;
- `paid` - платёж подтверждён, билеты проданы;
- `failed` - платёж отменён или не создан у провайдера, билеты вернулись в продажу;
- `expired` - резерв истёк без оплаты, билеты вернулись в продажу.

`paid`, `failed`, `expired` - конечные статусы. `total_amount` фиксируется при резерве.

## payments

Платежи у платёжного провайдера.

| Поле | Тип | Ключ |
|---|---|---|
| id | uuid | PK |
| reservation_id | uuid | FK → reservations.id, UNIQUE |
| provider | text | |
| provider_payment_id | text, null | UNIQUE |
| amount | bigint | |
| currency | text | |
| status | enum (created, pending, authorized, succeeded, cancelled, failed) | |
| confirmation_url | text, null | |
| created_at | timestamptz | |
| updated_at | timestamptz | |

Один платёж на покупку: повторная попытка оплаты - новая покупка.

- `created` - строка создана вместе с резервом, у провайдера платежа ещё нет (`provider_payment_id` пустой);
- `pending` - платёж создан у провайдера, есть `confirmation_url`;
- `authorized` - покупатель оплатил, деньги заблокированы, ждут подтверждения (двухстадийная оплата);
- `succeeded` - платёж подтверждён, деньги списаны;
- `cancelled` - отменён покупателем, банком, провайдером или Ticketing (резерв истёк);
- `failed` - провайдер недоступен или отказал при создании платежа.

Статус меняется только вперёд. `provider_payment_id` уникален: повторный webhook находит тот же платёж
и не обрабатывает его второй раз.

## sales_stats

В API #19702 показатели вычисляются при чтении одним запросом по покупкам мероприятия
в статусе `paid`: сумма `quantity` даёт число билетов, сумма `total_amount` — выручку в копейках.
Таблица ниже описывает проект агрегата для обработчика платежей.

Статистика продаж мероприятия. Обновляется по успешным платежам, неоплаченные и отменённые покупки
в неё не попадают.

| Поле | Тип | Ключ |
|---|---|---|
| event_id | uuid | PK |
| tickets_sold | integer | |
| revenue_amount | integer | |
| currency | text | |
| updated_at | timestamptz | |

## Внешние связи

`registrations.event_id`, `ticket_sales_settings.event_id`, `tickets.event_id`, `reservations.event_id` и `sales_stats.event_id`
ссылаются на `events_db.events.id` по идентификатору, без внешнего ключа.
`registrations.user_id`, `tickets.owner_id` и `reservations.user_id` ссылаются на `identity_db.users.id`
по идентификатору, без внешнего ключа.

## Жизненный цикл покупки (Спринт 3)

Подробно, со сценариями успеха, отказа, повторного webhook и просроченного резерва -
в [purchase-flow.md](purchase-flow.md).

1. `POST /v1/events/{id}/purchases`: в одной транзакции выбираются `quantity` билетов со статусом `available`
   (`SELECT ... FOR UPDATE SKIP LOCKED`), они переходят в `reserved`, создаются `reservations` (`pending`,
   `expires_at` = сейчас + 15 минут) и `payments` (`created`). После транзакции платёж создаётся
   у провайдера (двухстадийная оплата), `payments.status` → `pending`.
2. Webhook под блокировкой покупки запрашивает статус платежа у провайдера. При покупке `pending`
   и платеже `authorized` начинает capture только при `now < expires_at`. Если платёж уже
   `succeeded`, завершает выдачу без повторного capture независимо от дедлайна. В одной транзакции
   `payments.status` → `succeeded`, `reservations.status` → `paid`, билеты → `sold`, создаётся `registrations`
   (`source = ticket`; если запись уже есть, вторая не создаётся), обновляется `sales_stats`,
   публикуется `TicketPurchased`. `authorized` при покупке не в `pending` - платёж отменяется у провайдера.
3. При подтверждённой отмене платежа покупка `pending` переходит в `failed` до дедлайна
   или в `expired` начиная с `expires_at`, платёж → `cancelled`, билеты → `available`.
4. С момента `expires_at` webhook и фоновая задача отменяют авторизацию. Если результат
   списания неизвестен, билеты остаются в резерве до сверки с провайдером (см. сценарий 4).

## API

| Запрос | Назначение | Доступ |
|---|---|---|
| PUT /v1/events/{id}/registration | Запись на бесплатное мероприятие («Пойду» или «Интересно»), смена статуса или видимости | Пользователь |
| DELETE /v1/events/{id}/registration | Отмена записи | Пользователь |
| GET /v1/me/registrations | Мои записи | Пользователь |
| GET /v1/me/tickets | Мои билеты | Пользователь |
| GET /v1/tickets/{id} | Билет | Владелец билета |
| GET /v1/events/{id}/participants | Список участников | Владелец, администратор мероприятия |
| GET /v1/events/{id}/sales-stats | Проданные билеты и выручка | Владелец, администратор платного мероприятия |
| GET /internal/events/stats | Участники, проданные билеты и выручка по нескольким мероприятиям | events-service (сервисный токен) |
| GET /v1/events/{id}/friends-going | Кто из друзей идёт | Пользователь |
| GET /v1/events/{id}/ticket-settings | Настройки продажи | Пользователь |
| PUT /v1/events/{id}/ticket-settings | Настройка продажи | Владелец, администратор мероприятия |
| POST /v1/events/{id}/purchases | Покупка билетов (черновик) | Пользователь |
| GET /v1/purchases/{id} | Статус покупки (черновик) | Покупатель |
| POST /webhooks/payments | Уведомление провайдера (черновик) | Платёжный провайдер, проверка подписи |

## Коды ошибок

Формат ошибки: `{"error": {"code": "...", "message": "..."}}`, для `validation_error` дополнительно `details`.

| HTTP | code | Когда |
|---|---|---|
| 401 | not_authenticated | Нет заголовка Authorization (tusumba-common) |
| 401 | token_expired | Срок действия access-токена истёк (tusumba-common) |
| 401 | invalid_token | Токен недействителен или не access (tusumba-common) |
| 403 | forbidden | Нет нужной роли в команде мероприятия |
| 404 | event_not_found | Мероприятие не найдено или недоступно; «Мероприятие недоступно.» |
| 404 | registration_not_found | Пользователь не записан на мероприятие |
| 404 | ticket_not_found | Билет не найден или принадлежит другому пользователю |
| 404 | ticket_settings_not_found | Продажа билетов не настроена |
| 409 | registration_from_ticket | Отмена записи, созданной покупкой билета |
| 404 | purchase_not_found | Покупка не найдена |
| 409 | event_is_paid | Запись на платное мероприятие, нужно купить билет |
| 409 | event_is_free | Покупка билета или настройка продажи на бесплатном мероприятии |
| 409 | event_finished | Мероприятие уже прошло, запись закрыта; «Запись на мероприятие закрыта.» (#18115) |
| 409 | event_has_registrations | Настройка продажи, когда уже есть записи с `source = free_signup` |
| 409 | quantity_below_sold | Билетов меньше, чем продано и зарезервировано |
| 409 | tickets_sold_out | Свободных билетов меньше, чем запрошено |
| 409 | idempotency_key_reused | Idempotency-Key уже использован для другой покупки |
| 409 | sales_closed | Продажа не настроена, не открыта или мероприятие прошло |
| 422 | validation_error | Тело или параметры запроса не прошли проверку |
| 400 | invalid_signature | Подпись webhook не прошла проверку |
| 502 | payment_provider_error | Платёжный провайдер недоступен |

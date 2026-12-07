# Розгортання Finansovik на Render

## Архітектура

На Render застосунок працює як **один Docker Web Service**. `Dockerfile.render` спочатку збирає React фронтенд, потім копіює готові файли до Python образу. `app/api.py` запускає один HTTP сервер на `0.0.0.0:$PORT` і обслуговує:

| Шлях | Призначення |
| --- | --- |
| `/` та `/assets/*` | Сторінка React і зібрані статичні файли |
| `/api/*` | API транзакцій та AI помічника |
| `/telegram/webhook` | Вхідні повідомлення Telegram бота |
| `/health` | Перевірка роботи HTTP сервера |

Бекенд звертається до зовнішньої бази **Neon** та до **Gemini API**. На Render бот отримує повідомлення через webhook: під час запуску сервер реєструє адресу `https://<адреса-сервісу>/telegram/webhook` у Telegram. Окремий контейнер для бота на Render не потрібен. Локальний `app/docker-compose.yml` працює інакше: запускає окремі frontend, API та bot сервіси, а бот використовує polling.

## Налаштування Web Service

Перед розгортанням зміни мають бути в гілці, доступній на GitHub. У Render створіть **New → Web Service** і вкажіть:

| Поле | Значення |
| --- | --- |
| Repository | Репозиторій цього проєкту |
| Branch | Гілка, у якій є `Dockerfile.render` |
| Language | `Docker` |
| Instance Type | `Free` |
| Root Directory | Порожнє поле (корінь репозиторію) |
| Dockerfile Path | `./Dockerfile.render` |
| Docker Build Context | Корінь репозиторію (`.`), якщо поле показане |
| Docker Command | Порожнє поле — команда вже задана у Dockerfile |
| Health Check Path | `/health` |

Render сам збирає образ із `Dockerfile.render` та виконує його `CMD`: `python api.py`. Застосунок бере порт зі змінної `PORT`; типовий порт Render — `10000`. Для Render не потрібно запускати `docker compose`.

## Змінні середовища

Додайте їх у **Render → ваш Web Service → Environment**. Значення беріть зі своїх сервісів, не копіюйте локальний `.env` у GitHub.

| Змінна | Для чого потрібна |
| --- | --- |
| `BOT_TOKEN` | Токен Telegram бота від BotFather |
| `DATABASE_URL` | Рядок підключення до бази Neon |
| `GEMINI_API_KEY` | Ключ Gemini API для аналізу та чату |
| `TELEGRAM_WEBHOOK_SECRET` | Секрет, яким сервер перевіряє запити Telegram |

`TELEGRAM_WEBHOOK_SECRET` має містити від 1 до 256 символів: латинські літери, цифри, `_` або `-`. Згенерувати придатне значення можна локально:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Render автоматично задає `RENDER_EXTERNAL_URL` (публічну HTTPS адресу сервісу) і `PORT`. `WEBHOOK_BASE_URL` — необов'язкове перевизначення адреси webhook; для звичайного розгортання на Render його не задавайте. `API_HOST=0.0.0.0` уже налаштовано в Dockerfile.

Після збереження змінних запустіть або дочекайтеся повторного розгортання. Якщо `TELEGRAM_WEBHOOK_SECRET` відсутній чи містить інші символи, сервер завершиться з помилкою під час старту.

## Команда запуску та перевірка

На Render команда запуску вже записана в `Dockerfile.render`:

```dockerfile
CMD ["python", "api.py"]
```

Для локальної перевірки саме Render образу з кореня проєкту:

```powershell
docker build -f Dockerfile.render -t finansovik-render .
docker run --rm -p 127.0.0.1:10000:10000 -e PORT=10000 --env-file app/.env finansovik-render
```

У такому локальному запуску сайт і API доступні на `http://127.0.0.1:10000`. Бот у Render образі вмикає webhook лише за наявності публічної HTTPS адреси та `TELEGRAM_WEBHOOK_SECRET`; для звичайної локальної роботи використовуйте `docker compose -f app/docker-compose.yml up --build` з кореня проєкту.

Після розгортання перевірте в браузері:

```text
https://<адреса-сервісу>.onrender.com/health
```

Очікувана відповідь: `{"status": "ok"}`. Ця перевірка підтверджує, що HTTP сервер відповідає; вона окремо не перевіряє з'єднання з Neon, Gemini або доставку повідомлень Telegram. Після неї відкрийте головну сторінку й надішліть тестове повідомлення боту. Коли webhook активний, Telegram не дозволяє паралельно отримувати повідомлення локальним polling ботом із тим самим `BOT_TOKEN`.

## Обмеження Render Free

- Після **15 хвилин без вхідного трафіку** Web Service засинає. Наступний запит будить його приблизно за хвилину; сайт і бот можуть відповідати із затримкою.
- Локальна файлова система контейнера тимчасова: зміни в ній зникають після перезапуску чи нового розгортання. Дані транзакцій мають зберігатися в Neon.
- Безкоштовний план не дає постійної роботи бота: Render може перезапускати сервіс, а Telegram повторює невдалі webhook запити лише обмежену кількість разів.
- На робочий простір доступно **750 годин роботи Free інстансів на календарний місяць**. Після вичерпання ліміту безкоштовні Web Service призупиняються до наступного місяця.

Документація: [Docker на Render](https://render.com/docs/docker), [змінні середовища](https://render.com/docs/environment-variables), [health checks](https://render.com/docs/health-checks), [обмеження Free](https://render.com/docs/free), [Telegram Bot API](https://core.telegram.org/bots/api).

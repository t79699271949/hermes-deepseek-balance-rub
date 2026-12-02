# Баланс DeepSeek в рублях для Hermes Agent

Показывает остаток на счёте DeepSeek **в рублях по курсу ЦБ РФ**, расход и прогноз
по вашей фактической статистике — в чате карточкой и чипом в статусбаре Hermes.

![карточка](docs/card.png)

## Что умеет

- **Баланс в ₽** — через официальный `GET https://api.deepseek.com/user/balance`.
  Каждый кошелёк (USD и CNY) пересчитывается отдельно, рубли суммируются.
- **Курс ЦБ РФ** с датой котировки и кешем на 6 часов.
- **Расход** — из журнала Hermes (`state.db`): стоимость сессий по дням.
- **Прогноз** по трём окнам — 3 дня, неделя, две недели: ₽ в день и «хватит на N дней».
- **Токены** — вход / выход / кеш-чтение по дням из журнала Hermes.
- **Карточка для чата** — `::preview{file="..."}`.
- **Чип в статусбаре** — сумма, подсказка с разбивкой, обновление по клику.
- **Watchdog для cron** — молчит, пока баланс выше порога.

## Чего не умеет (и почему)

- **Официальную статистику токенов DeepSeek.** API-ключ может читать только баланс:
  `/user/usage`, `/user/billing`, `/dashboard/billing/*` отдают 404. Официальные цифры
  (`/api/v0/usage/by_api_key/*`) требуют **platform-токен** из localStorage кабинета,
  а не API-ключ. Поэтому токены и расход считаются по журналу Hermes — это оценка,
  а не списания кабинета.
- **Траты вне Hermes.** Расход других приложений/сайтов, работающих на том же ключе,
  в прогноз не входят.

## Установка (Windows, профиль Hermes)

```powershell
# 1. Плагин (backend + чип)
$dst = Join-Path $env:HERMES_HOME "plugins\deepseek-balance-rub"
Copy-Item -Recurse plugin\* $dst

# 2. Desktop-половина (чип в статусбаре)
$ui = Join-Path $env:HERMES_HOME "desktop-plugins\deepseek-balance-rub"
New-Item -ItemType Directory -Force $ui | Out-Null
Copy-Item plugin\desktop\plugin.js $ui\plugin.js

# 3. Включить плагин
hermes plugins enable deepseek-balance-rub

# 4. Перезапустить приложение Hermes
```

Ключ берётся из `.env` профиля (`DEEPSEEK_API_KEY=...`). В браузер он не передаётся.

## Запуск из консоли

```bash
python balance_rub.py                 # отчёт
python balance_rub.py --json          # машинный вывод
python balance_rub.py --low 500       # код выхода 1, если ниже порога
python balance_rub.py --widget out.html   # HTML-карточка
```

Переменные: `HERMES_HOME` (профиль), `BALANCE_RUB_SCRIPT` (путь к скрипту из плагина).

## Watchdog для cron

`balance_watch.py` печатает отчёт только когда остаток ниже порога (по умолчанию 500 ₽) —
пустой вывод cron не доставляет.

```
schedule: every day at 10am
script: balance_watch.py
no_agent: true
```

## Безопасность

- Ключ читается только на хосте, в рендерер не попадает.
- Сеть: `api.deepseek.com` (баланс) и `cbr-xml-daily.ru` (курс ЦБ). Больше ничего.
- Секретов в репозитории нет и быть не должно — `.env` в `.gitignore`.

## Лицензия

MIT

# Каталог доменов и подсетей

> Прежняя панель splify2 скоро закроется. Проект переходит на [SteerUI](https://github.com/splify2/releases/tree/steerui-dist). Подробности перехода для текущих пользователей появятся здесь.

Плагин [lists-catalog](https://github.com/splify2/splify2/tree/main/plugins/lists-catalog) прежней панели читает [lists.json](lists.json). В нём перечислены сервисы и адреса файлов для правил маршрутизации.

[Чат в Telegram](https://t.me/ssplify) · [GitHub Issues](https://github.com/splify2/splify2-lists/issues) · [CloudTips](https://pay.cloudtips.ru/p/fb925110) · [Криптовалюта](#поддержать-проект)

## Подключение каталога

По умолчанию плагин уже использует этот каталог. Если вы меняли источник, вставьте адрес каталога в поле **Настройки → Общее → Источник списков**.

```text
https://github.com/splify2/splify2-lists/releases/latest/download/lists.json
```

В разделе **Настройки → Каталог** выберите сервис для правила. Чтобы узнать адрес текущего источника по SSH, выполните `ubus call splify2 lists_source '{}'`.

## Поддержка

Задайте вопрос в [Telegram](https://t.me/ssplify). В [GitHub Issues](https://github.com/splify2/splify2-lists/issues) укажите ID списка, поле `version` из каталога и проблемный домен или подсеть.

## Поддержать проект

[Поддержать через CloudTips](https://pay.cloudtips.ru/p/fb925110)

<details>
<summary>Донаты в криптовалюте</summary>

**Bitcoin (BTC)**

`bc1q0d2j8zgrfnr33j83y9hza3mk0py8xtpzg5wxxv`

<img src="docs/img/donate-btc.png" width="160" alt="QR для Bitcoin">

**TON и USDT в сети TON**

`UQA_zsyjS1uVC4r0aGfCiY6skZvMsqeeUb7K425eq42KYVai`

<img src="docs/img/donate-ton.png" width="160" alt="QR для TON и USDT в сети TON">

В кошельке выберите Toncoin (TON) или USDT. Отправляйте USDT только в сети TON. Сети Ethereum и Tron для этого адреса не подходят.

**ETH только в сети Ethereum**

`0xD6dc71Eba770A4527a94FBa9D369cf6f2B2CFB15`

<img src="docs/img/donate-eth.png" width="160" alt="QR для ETH в сети Ethereum">

</details>

## Свой каталог

В форке [сборка](build.py) берёт владельца и ветку из `GITHUB_REPOSITORY` и `GITHUB_REF_NAME`. Без этих переменных локальный запуск использует `splify2/splify2-lists` и `main`.

## Свой список

1. Создайте `lists/office.lst`. Запишите по одному домену, IPv4-адресу, диапазону или подсети в строке. Для номеров автономных систем используйте `.asn`. [Примеры файлов и заголовки](lists/README.md).
2. Для внешних наборов `.srs` добавьте источник в [sources.txt](sources.txt). Названия сервисов можно задать в [names.txt](names.txt).
3. В корне выполните команды ниже. Нужны Python 3.8 или новее и доступ к сети.

```sh
python3 build.py
git status --short
git diff -- lists.json lists/
```

[Workflow](.github/workflows/lists.yml) запускается ежедневно в 03:17 UTC, вручную и при изменении списков, источников, скрипта или самого workflow в `main`. Сборка сохраняет номер версии, если содержимое каталога не изменилось.

## Значки

[icons.json](icons.json) — единственное место, где лежат значки списков. Панель SteerUI скачивает его на роутер вместе с `lists.json`, поэтому новому списку значок добавляется здесь, без выпуска новой панели. Прежние панели и ядро этот файл не читают.

| Поле | Что содержит |
|---|---|
| `schema`, `version` | Версия формата (`1`) и отпечаток содержимого: по нему панель узнаёт, что её набор не устарел |
| `icons` | По ключу: `d` — один путь 24×24, `color` — цвет плашки, `w` — толщина линии для линейного знака, `evenodd` — правило заливки, `source` и `license` — откуда взят, `box` и `pick` — какая часть исходника нужна |
| `lists` | id списка → ключ значка |
| `without` | id списков, которые намеренно без значка, и причина. Панель показывает буквы |

Добавить значок: впишите в `icons` запись с `color`, `source` и `license`, в `lists` — id списка и ключ, затем

```sh
python3 icons.py refresh ключ   # скачать путь из source и привести к полю 24×24
python3 icons.py check          # проверить файл и покрытие каталога
```

Берите значок только из источника с ясной лицензией. Список без значка даёт предупреждение в Actions и публикацию не останавливает; при ошибке в `icons.json` каталог тоже публикуется, а в релизе остаются прежние значки.

## Внешние источники

Каждая строка `sources.txt` задаёт репозиторий, префикс ID, отображаемое имя и необязательный тип данных.

```text
Greeg0ry/b4geoip-forkop | b4geoip | b4geoip (игры и сервисы) | prefixes
```

Типы `prefixes`, `domains` и `both` задают подсети, домены или оба вида. В режиме `auto` сборка проверяет наличие `_ipcidr.mrs` и `_domain.mrs` в том же релизе. Если файлов `.mrs` нет, она включает оба вида. При ошибке запроса к GitHub сборка завершается без перезаписи каталога.

## Формат lists.json

| Поле | Что содержит |
|---|---|
| `categories`, `domain_lists` | Списки подсетей и доменов соответственно |
| `id`, `name_ru`, `description_ru` | Идентификатор для правил, название в панели и необязательное описание |
| `file` | Путь на роутере. Для своих списков он также задаёт путь относительно `base_url` |
| `format: "srs"`, `tag`, `url` | Тип внешнего набора, тег релиза и прямая ссылка на файл |
| `same_as_ip` | ID списков подсетей того же сервиса, что и у доменного списка |
| `default_on` | Включён ли список по умолчанию |
| `index` | Имя файла поискового индекса рядом с манифестом (`index.json`) |

Поисковый индекс лежит отдельным файлом [index.json](index.json) — старый splify2 его не читает и не замечает, а `lists.json` остаётся маленьким. Формат `index.json` — `schema: 2`:

| Поле | Что содержит |
|---|---|
| `version` | Та же версия, что у `lists.json` (панель сверяет её при загрузке) |
| `domains` | Уникальные домены с перевёрнутыми метками (`com.google.adservice`), отсортированные и фронт-кодированные: `<длина общего префикса в hex> <остаток>` |
| `entries` | По id списка: `[ссылки на домены, partial]`; ссылки — отсортированные номера в общем словаре, дельта-varint в base64; `partial: 1`, если в наборе есть ограничения портов/протоколов или шаблоны |

В индекс попадают только домены: поиск по IP-адресам не поддерживается. Списки без доменов (например, адресные наборы b4geoip) остаются в каталоге и находятся по названию сервиса; так же — список, который при сборке не скачался или не разобрался.

Так значения не дублируются между списками и не занимают место JSON-обвязкой. Если индекса в манифесте нет (поле `index` не указано), панель ищет только по названию сервиса; для маленького своего каталога можно перечислить `domains` прямо в записях `lists.json`. [Сборка](build.py) для форка делает `index.json` сама: `index: "index.json"` уже прописан в манифесте.

[Сборка](build.py) запрашивает у GitHub тег и имена файлов релиза. Для поиска ей нужно
прочитать содержимое списков: свои `.lst` лежат в `lists/`, чужие `.srs` скачиваются по
ссылке из записи и разбираются [build_index.py](build_index.py). На роутер эти файлы
по-прежнему не перекладываются — он скачивает `.srs` у издателя. В [релизе каталога](https://github.com/splify2/splify2-lists/releases/latest) три файла: `lists.json`, `index.json` и `icons.json`.

## Лицензия

[MIT](LICENSE) для материалов репозитория, кроме путей в `icons.json`: у каждого значка свой источник и своя лицензия, они записаны в полях `source` и `license`. Это [Simple Icons](https://simpleicons.org) (CC0-1.0), [Arcticons](https://github.com/Arcticons-Team/Arcticons) (CC BY-SA 4.0), [Lucide](https://lucide.dev) (ISC), [Tabler Icons](https://tabler.io/icons) и [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) (MIT), [Material Design Icons](https://pictogrammers.com/library/mdi/) (Apache-2.0), [Mana](https://github.com/andrewgioia/mana) (SIL OFL 1.1) и файлы Wikimedia Commons (лицензия у каждого своя; `PD-textlogo` — логотип из простых фигур и текста, не охраняется авторским правом). Пути приведены к полю 24×24, одному цвету и округлены, у части взят один слой или фрагмент. Товарные знаки принадлежат их владельцам и служат только для узнавания сервиса.

Условия внешних источников смотрите у [itdoginfo](https://github.com/itdoginfo/allow-domains) и [Greeg0ry](https://github.com/Greeg0ry/b4geoip-forkop).

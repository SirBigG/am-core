# AGENTS.md

Guidance for Codex and other coding agents working in this repository.

## Mandatory AgroMega Design System

Standing user requirement: every new or modified UI element and every UI feature
specification must use the shared AgroMega design system. This requirement applies
across contributors, chats and context compaction; reload these repository rules
instead of relying on conversational memory.

- Start with [current integration status](docs/engineering/design-system/ADOPTION.md)
  and the [complete design system](docs/engineering/design-system/README.md).
  The full twelve-document reference is also included at the end of this file.
- Reuse `ag-*` components and `--ag-*` tokens; do not introduce independent palettes,
  buttons, fields, typography, radii or duplicate component implementations.
- Keep article APIs compatible: `site-article-body`, `article-note`,
  `important-note`, `article-faq-item` and their documented related classes.
- For every UI feature/task, include a **Дизайн-система** section with repository
  links, concrete components/tokens, interaction states, responsive behavior,
  accessibility and acceptance checks. Use the
  [feature template](docs/business/templates/ui-feature.md). For tasks without UI,
  explicitly state that the UI is unchanged.
- If a pattern is missing, extend the shared component, documentation and catalogue
  in the same change. An explicit user-approved design-system revision takes priority.
- v1.4 source, rules and portable HTML/ZIP are restored in this repository.
  Follow ADOPTION.md for the current runtime integration and verified checks.
  Keep the DEBUG-only catalogue, build gates, and legacy migration aligned with
  the actual source and compiled assets.
- Before delivery, follow `quality.md`; report actual checks and limitations.
  Never expand the legacy color budget to silence a check.
- Keep the full appendix synchronized with `python3 tools/design-system/sync_agent_docs.py`;
  verify using `--check`. Source chapters are authoritative for edits; the appendix
  is generated. Pass the whole repository documentation or the provided ZIP to
  another contributor, not just chat excerpts.

## Project Context

This repo is the `am-core` Django backend for AgroMega. It is usually run locally from the parent `am-dev` folder, not from this folder alone.

Local Docker Compose config:

- Compose file: `../docker-compose.yml`
- Main service: `core`
- Forum service: `forum_instance`
- Database service: `db`
- Nginx service exposes local port `8000`
- The compose file mounts this repo as `./am-core:/am-core`
- The forum project lives outside this repo at `../forum_instance` and is mounted as `./forum_instance:/app`
- The legacy `am-front` service/submodule is retired. Do not add new work there.

Useful local commands from this `am-core` folder:

```bash
just ps
just start
just test
just test-target core.adverts
just test-api
just flake
just migrate
just static-install
just static-build
just collectstatic
just forum-test
```

## Static Asset Workflow

Custom Django-owned SCSS and JavaScript live in `frontend/src/` and build into Django app static files under `core/posts/static/posts/`.

Use the local Docker workflow:

```bash
just static-install
just static-build
just collectstatic
```

For active SCSS/JavaScript work:

```bash
just static-watch
```

Important static asset rules:

- Keep custom frontend source in `frontend/src/`.
- Keep compiled outputs at the existing Django static paths unless templates are intentionally changed.
- Use Dart Sass through the `sass` npm package; do not reintroduce `node-sass`.
- Use `frontend/package.json` and `frontend/package-lock.json` for frontend build dependencies.
- Third-party Django app static assets such as CKEditor, autocomplete-light, mptt, silk, and comment assets come from installed Python packages.
- PWA/root static files such as icons, manifest, and service worker live in `pwa/`.
- Forum static work stays in the sibling `../forum_instance` project unless explicitly coupled.

## Dependency Workflow

Main app dependencies are managed with uv through `pyproject.toml` and `uv.lock`.

Frontend build dependencies for Django-owned custom static assets are managed separately in `frontend/package.json` and `frontend/package-lock.json`.

For dependency details, read:

- `docs/engineering/dependencies/README.md`
- `docs/engineering/package-upgrades/`

Do not reintroduce checked-in main-app `requirements.in`, `requirements.txt`, or `constraints.txt` files unless the dependency workflow intentionally changes again.

Do not reintroduce the retired `am-front` submodule or Docker service unless the static ownership model intentionally changes again.

Keep forum dependency work isolated in the sibling project at `../forum_instance` unless the task explicitly asks for a coupled main/forum change.

## Documentation Layout

Use `docs/engineering/` for durable investigations, architecture notes, upgrade reports, implementation records, and decisions.

Use `docs/business/` for future product, domain, operations, content, and non-code business documentation.

This repository now treats `docs/` as the durable knowledge base for people and agents. Before meaningful implementation work, read:

- `docs/README.md` for the knowledge-base workflow.
- `docs/business/README.md` and relevant notes under `docs/business/domains/` for domain context.
- `docs/engineering/decisions/` for accepted or proposed decisions that affect the change.
- `var/agents-work/plans/README.md` for the local planning workflow when that gitignored workspace exists.

Planning is required before implementation when a change affects product behavior, domain rules, architecture, dependencies, data, security, or a workflow spanning multiple apps/services. Create a dated local plan under `var/agents-work/plans/` unless an equivalent plan already exists. Local plans are gitignored, non-authoritative, and must not be committed.

Small mechanical fixes do not need a full plan. Examples: typo fixes, formatting-only docs edits, small test expectation corrections, or comments that do not change behavior.

Put task requirements in the owning task tracker and implementation or verification summaries in the pull request. Promote lasting knowledge into the relevant durable business or engineering docs. Existing files under `docs/work/` are historical records, not the destination for new plans.

### Content Operations Workspace

Editorial research, article refreshes, bulk content generation, API publication campaigns, and other content-only operations are an exception to the tracked `docs/work/` workflow.

- Store content plans, research notes, evidence packets, before/after snapshots, API audit logs, rollback data, review bundles, and execution summaries under the gitignored `content_refresh_runs/` directory.
- Store one-off content scripts under the corresponding run directory instead of the repository root. Keep them locally after the run when they may help reproduce, audit, or analyze the work.
- Do not add content-only plans or result artifacts to tracked documentation.
- Reusable application code, management commands, tests, migrations, and template/API changes still belong in the tracked codebase and follow the local planning rules when applicable.
- Before content work, read the local `content_refresh_runs/README.md` when it exists. That file is intentionally local and may contain the current operational directory convention without secrets.
- Never store API tokens, passwords, cookies, or other credentials in `content_refresh_runs/`; load them from the approved environment file at runtime.

Update the durable knowledge base in the same change when implementation reveals new business rules, domain language, workflows, lifecycle states, constraints, or decisions.

When adding durable investigation output, prefer a dated document under a topic folder, for example:

- `docs/engineering/decisions/YYYY-MM-DD-topic.md`
- `docs/engineering/package-upgrades/YYYY-MM-DD-topic.md`
- `docs/engineering/security/YYYY-MM-DD-topic.md`
- `docs/business/domains/YYYY-MM-DD-topic.md`

Delete local plans and supporting analysis when work completes or is abandoned,
after promoting any lasting knowledge into durable docs or decisions.

## Working Rules


- Prefer Docker Compose for local verification because the app expects services from the parent `am-dev` environment.
- Avoid assuming host Python has project dependencies installed.
- Before package upgrades, check both main and forum requirements.
- Keep forum changes isolated unless the task explicitly asks for a coupled main/forum change.
- Do not remove user changes or generated local environment files.

<!-- AGROMEGA-DESIGN-SYSTEM:START -->
## Повний довідник дизайн-системи AgroMega

Автоматично включено з тематичних документів. Не редагувати вручну. Для оновлення: `python3 tools/design-system/sync_agent_docs.py`. Статус інтеграції в ADOPTION.md має пріоритет над історичними звітами міграції.

<!-- Source: docs/engineering/design-system/ADOPTION.md -->
### Дизайн-система: поточний стан у master

19.12.2026. Версія правил: **AgroMega Design System v1.4 від 26.11.2026**.

#### Що є у репозиторії

- [Повні правила](docs/engineering/design-system/README.md) і тематичні розділи поруч: кнопки/поля/секції/таблиці/типографіка, взаємодії, картки/зображення, сітка, формати даних, тексти, графіки, доступність, міграція й якість.
- [Автономний HTML-довідник](docs/engineering/design-system/exports/AgroMega-Design-System-v1.4.html) з робочими прикладами, без залежності від запущеного сайту.
- [Повний ZIP для передачі](docs/engineering/design-system/exports/AgroMega-Design-System-v1.4.zip): приклади, стилі, поведінка, ресурси, інструменти та історичний інтеграційний diff.
- `reference/source/`: читабельні SCSS-токени/компоненти, JS і шаблон каталогу з попередньої робочої копії. Це джерела для інтеграції, не автоматично підключені runtime-файли.
- `import-manifest.json`: контрольні суми перенесених файлів. `exports/manifest.json` належить замороженому листопадовому пакету, не поточному checkout.
- Повний текст Markdown-довідника включений у `AGENTS.md` за прямою вимогою продакт-менеджерки. Генеруйте його з тематичних джерел командою `python3 tools/design-system/sync_agent_docs.py`; перевірка — та сама команда з `--check`. Не редагуйте додаток вручну.

#### Стан інтеграції в поточній робочій версії

Зміна **PLN-05** на основі `3e5d891d` повернула runtime-джерела `frontend/src/scss/design-system.scss`, `_design-*.scss` та `frontend/src/js/design-system.js`. Збірка Webpack створює CSS, JS і окремий аудит axe-core; базові шаблони сайту й нового `core.planner` підключають спільні компоненти. `/design-system/` реєструється у DEBUG. Поля Django, кнопки, навігація, картки та повідомлення нового планера використовують `ag-*`, а геометрія й контекст карти збережені.

З адаптерів вилучено дубльовані базові кнопки. Історичний бюджет кольорів не збільшено. Поточна логіка і локалізована розмітка графіків категорій та Агромаркету збережені, включно з наявною історією цін. Спільний графік v1.4 у каталозі має окремі тести.

Під час локальної перевірки пройшли source gate, його тести, збірка, collectstatic та 123 тести Planner, графіків, категорій, Агромаркету й авторизації (121 успішний, два opt-in Firefox-тести пропущено). На 320, 390, 768 і 1280 px DEBUG-каталог пройшов автоматичний axe-аудит без порушень чи переповнення; попередження `needsReview` потребують ручного перегляду. Доробки карти PLN-06–09 перевірено у Chrome на окремих тестових даних, зокрема розміри робочої області, прокручування панелі, wheel і touch-жести в емуляції, high-DPI, місткість та спільну форму факту. Приймання на фізичному телефоні й незалежне рев’ю ще відкриті.

`reference/source/` і ZIP залишаються замороженим джерелом історичної v1.4. Для нових змін використовуйте фактичний runtime і [пакет задач](docs/business/products/planner/review-backlog-2026-12-17.md). Не переносіть стару реалізацію планера разом із дизайн-системою.

Після незалежного рев’ю CORE-39–44 виправлено порядок CSS і адаптери щоденника. Chrome підтвердив обчислені стилі щоденника й Агромаркету, стан кнопок і відступи карток на 390 та 1280 px. Розширена локальна регресія охопила 521 Django-тест (519 успішних, два opt-in Firefox-тести пропущені), а вісім JS-тестів пройшли. Додаткові браузерні сценарії підтвердили коротке landscape-вікно, відновлення карти після невалідного вибору ділянки, захист від креслення на старій карті й від редагування під час відправлення факту.

#### Постійний продуктовий контракт

Кожна нова або змінена UI-фіча використовує цю систему. Не створюйте окрему палітру, дублікати кнопок, полів, радіусів чи власну бібліотеку іконок. Якщо компонента немає, розширюйте спільну систему, приклад і документацію разом. Явне погоджене оновлення користувачем має пріоритет; випадкові стилі на новій сторінці не змінюють систему.

В описі **кожної фічі з інтерфейсом** має бути блок «Дизайн-система» з посиланнями, компонентами, токенами, станами, мобільною поведінкою й перевірками. Використовуйте [шаблон](docs/business/templates/ui-feature.md). Для задачі без UI явно вкажіть «UI не змінюється».

Передаючи іншому Codex, передавайте Git-зміни разом з `AGENTS.md` і всією папкою `docs/engineering/design-system/`; для перегляду без Git достатньо автономного HTML. Наявність тільки локального файла не означає, що напарник вже має доступ: потрібен спільний commit/push або передача ZIP.

<!-- Source: docs/engineering/design-system/README.md -->
> **Статус перенесення, 17.12.2026.** Це повний довідник погодженої дизайн-системи v1.4, відновлений із попередньої робочої копії. Правила оформлення чинні для нових UI-фіч. Згадки нижче про вже підключений CSS, `/design-system/`, `just design-check` та міграцію профілю/планера описують вихідну гілку станом на 26.11.2026; в актуальному master їхня інтеграція ще не виконана. Читабельні джерела збережено в `reference/source/`, повний самодостатній пакет — у `exports/`. Не стверджуйте, що інтеграція є, поки її не перевірено. Див. [актуальний стан і порядок використання](docs/engineering/design-system/ADOPTION.md).

### Дизайн-система AgroMega

Версія 1.4 від 26 листопада 2026 року.

Система спирається на погоджені сторінки культури, агромаркету й статті про альтернаріоз лохини. Вона визначає спільні значення, компоненти та правила для наступних змін сайту.


[Передача команді](docs/engineering/design-system/handoff.md) · [Автономний довідник](docs/engineering/design-system/exports/AgroMega-Design-System-v1.4.html) · [Пакет із кодом](docs/engineering/design-system/exports/AgroMega-Design-System-v1.4.zip)

#### Де шукати

| Призначення | Файл |
| --- | --- |
| Кольори, відступи, заокруглення, розміри | `frontend/src/scss/_design-tokens.scss` |
| Компоненти та адаптери наявних класів | `frontend/src/scss/_design-components.scss` |
| Вхід збірки | `frontend/src/scss/design-system.scss` |
| Живі HTML-приклади | `templates/design_system/index.html` |
| Навігація, іконки, контролі, діалоги й повідомлення | [interactions.md](docs/engineering/design-system/interactions.md) |
| Сітка та адаптивність | [layout.md](docs/engineering/design-system/layout.md) |
| Формати чисел, цін, дат і статусів | [data-formatting.md](docs/engineering/design-system/data-formatting.md) |
| Словник дій та мова інтерфейсу | [writing.md](docs/engineering/design-system/writing.md) |
| Картки, фотографії та логотипи | [cards-and-images.md](docs/engineering/design-system/cards-and-images.md) |
| План наступних етапів | [roadmap.md](docs/engineering/design-system/roadmap.md) |
| Графіки та дані | [charts.md](docs/engineering/design-system/charts.md) |
| Міграція й сумісність | [migration.md](docs/engineering/design-system/migration.md) |
| Контроль якості | [quality.md](docs/engineering/design-system/quality.md) |

Локальний каталог доступний за адресою `/design-system/` при `DEBUG=True`. Він використовує той самий CSS, що й сайт. На робочому сайті цей маршрут вимкнений.

CSS підключений у `templates/base.html` після стилів сторінки. Збірка створює `core/posts/static/posts/design-system.css`. Змінюйте SCSS-джерела й перебудовуйте CSS.

#### Робота двох розробників і Codex

1. Перед UI-змінами прочитайте цей документ, токени й приклади потрібного компонента.
2. Перевірте поточну гілку та стан робочої папки.
3. Для нового елемента використовуйте класи `ag-*` з цієї системи. Макет сторінки може мати власні класи.
4. Для кольорів, відступів і заокруглень беріть `var(--ag-…)`.
5. Якщо компонента бракує, додайте його до спільного SCSS, цього документа та каталогу прикладів в одному коміті.
6. Перевірте клавіатуру, мобільний екран, довгі українські підписи й стани форми.
7. Передайте зміни через Git. Обидва Codex мають працювати з актуальною версією файлів у репозиторії.

Новий колір або варіант компонента додавайте до спільної системи з поясненням його призначення в тому самому PR. Персональні копії правил у чатах швидко застарівають. Посилайтеся на ці файли.

#### Кольори

| Роль | CSS-змінна | Значення |
| --- | --- | --- |
| Основний зелений | `--ag-color-primary` | `#236535` |
| Зелений при наведенні | `--ag-color-primary-hover` | `#1b512a` |
| Зелений при натисканні | `--ag-color-primary-active` | `#163f22` |
| Темний текст і заголовки | `--ag-color-text` | `#212529` |
| Описи інтерфейсу, підписи, сірі заголовки | `--ag-color-muted` | `#52615a` |
| Біла поверхня і текст головної кнопки | `--ag-color-surface`, `--ag-color-white` | `#ffffff` |
| Фон сторінки й сірої секції | `--ag-color-page` | `#f7f7f7` |
| Виділена зелена секція й hero | `--ag-color-surface-green` | `#f1f6ee` |
| Наведення допоміжної кнопки, шапка таблиці даних | `--ag-color-surface-hover`, `--ag-color-table-head` | `#eef8ef` |
| Шапка таблиці статті | `--ag-color-table-article-head` | `#dcefd7` |
| Чергування рядків статті | `--ag-color-row-alt` | `#fbfdfb` |
| Межі секцій, карток, рядків | `--ag-color-border` | `#dce5db` |
| Межі кнопок і полів | `--ag-color-control-border` | `#cbdacb` |
| Фон недоступного елемента | `--ag-color-disabled-bg` | `#edf0ed` |
| Текст недоступного елемента | `--ag-color-disabled-text` | `#677269` |
| Наведення небезпечної дії | `--ag-color-danger-hover` | `#8f1b1b` |
| Натискання небезпечної дії | `--ag-color-danger-active` | `#731616` |
| Помилка, межа важливої примітки | `--ag-color-danger` | `#b22222` |
| Фон важливої примітки | `--ag-color-warning-bg` | `#f8e2d4` |
| Фон звичайної примітки | `--ag-color-note-bg` | `#f1f6ee` |

Білий текст використовується на суцільній зеленій кнопці. Основний текст на білих, сірих і світло-зелених поверхнях темний або сіро-зелений. Колір помилки супроводжується текстовим поясненням.

Це палітра компонентів. Фотографії й логотипи продавців описані в [cards-and-images.md](docs/engineering/design-system/cards-and-images.md). Кольори даних планера потребують окремих правил.

#### Типографіка

Спільний шрифт — **Open Sans**. Він уже зберігається серед локальних ресурсів проєкту. Вага 700 для дій і підписів, 800 для основних заголовків.

За стандартного кореневого розміру 16 px значення в rem дають такі розміри.

| Клас | Роль | Розмір |
| --- | --- | --- |
| `ag-display` | Назва культури в hero | 54–94 px, адаптивно |
| `ag-title` | Заголовок звичайної сторінки | 32–40 px, адаптивно |
| `ag-section-title` | Назва секції | 24–36 px, адаптивно |
| `ag-card-title` | Назва картки | 18 px |
| `ag-text` | Опис інтерфейсу | 16 px, інтервал 1.6, `#52615a` |
| `ag-lead` | Вступний опис | 18 px, інтервал 1.6 |
| `ag-caption` | Дата, допоміжний підпис | 12 px |
| `ag-eyebrow` | Коротка рубрика над заголовком | 12 px, великі літери |

Рівень HTML-заголовка задається структурою сторінки. Візуальний клас задає розмір. Наприклад, `<h2 class="ag-card-title">` підходить для невеликого заголовка секції, якщо це правильний семантичний рівень.

Для кольору використовуйте `ag-heading--green` або `ag-heading--muted`. Звичайний UI-заголовок темний. Назва культури може бути зеленою.

##### Текст статей

Контейнер `site-article-body` залишається основним класом редакторського контенту. Для нового незалежного фрагмента також доступний `ag-prose`.

- Основний текст має колір `#212529`, розмір `1.02rem` і міжрядковий інтервал 1.72.
- Відступ після абзацу становить 1.25rem.
- Підзаголовки зелені. Розміри H2–H6 становлять 1.65, 1.45, 1.17, 1.06 і 0.96rem.
- Для списків зберігається клас `article-list`.
- `article-note` оформлює пояснення на світло-зеленому тлі.
- `important-note` оформлює важливе застереження.
- `article-faq-item` групує запитання і відповідь.
- `article-sources` та `site-article-sources` зберігають поточну поведінку джерел.

Погоджений приклад статті — [альтернаріоз лохини](https://agromega.in.ua/lohyna/hvoroby-lohyny/alternariozpfin-4763.html).

Колір заголовків статті приведений до основного зеленого. Темний текст замінює близькі відтінки синьо-сірого. Ритм читання, структура FAQ, приміток і таблична сітка збережені.

#### Кнопки

Використовуйте `<button>` для дії й `<a href>` для переходу.

| Варіант | Клас | Застосування |
| --- | --- | --- |
| Головна зелена | `ag-btn ag-btn--primary` | Основна дія групи |
| Допоміжна світла з межею | `ag-btn ag-btn--secondary` | Альтернативна дія, фільтр, умови |
| Другорядна текстова | `ag-btn ag-btn--text` | Усі сорти, опис, перейти до матеріалів |

Висота головної й допоміжної кнопки від 44 px. Заокруглення 12 px. Шрифт 14 px і вага 700. Компактний модифікатор `ag-btn--small` дає висоту 36 px на комп’ютері й 44 px на мобільному.

| Стан | Поведінка |
| --- | --- |
| Звичайний | Головна зелена, допоміжна біла, текстова зелена |
| Hover | Головна темніша, допоміжна має світло-зелене тло, текстова підкреслюється |
| Active | Головна ще темніша, допоміжна має зелений контур |
| Focus-visible | Зелений контур 3 px з відступом 3 px |
| Disabled | Атрибут `disabled`, сіра палітра, курсор недоступності |
| Loading | `aria-busy="true"`, напис «Завантаження…», блокування повторного надсилання |
| Selected | `aria-pressed="true"` для кнопки-перемикача або `aria-current` для поточного посилання |

`aria-pressed` застосовується до перемикачів. Для звичайного submit він зайвий. Після завершення запиту стан busy потрібно зняти. Під час завантаження зберігайте видимий текст кнопки.

Недоступне посилання отримує `aria-disabled="true"`, `tabindex="-1"` і HTML без `href`. CSS самостійно не блокує переходи й бізнес-операції.

```html
<button type="submit" class="ag-btn ag-btn--primary">Знайти</button>
<a class="ag-btn ag-btn--secondary" href="/agromarket/">
  Де купити <span class="ag-arrow ag-arrow--diagonal" aria-hidden="true">→</span>
</a>
<a class="ag-btn ag-btn--text" href="/kartoplya/kartoplia-sorty/">
  Усі сорти <span class="ag-arrow ag-arrow--diagonal" aria-hidden="true">→</span>
</a>
```

Стрілка завжди походить від текстового символу `→`. Класи `ag-arrow--diagonal`, `ag-arrow--down`, `ag-arrow--up` повертають його. Декоративна стрілка має `aria-hidden="true"`. Текст посилання пояснює дію самостійно.

#### Поля й пошук

`ag-field` об’єднує видимий label, поле й підказку. Поля мають біле тло, межу 1 px, висоту від 44 px і заокруглення 12 px.

```html
<form class="ag-search" method="get">
  <div class="ag-field">
    <label class="ag-label" for="variety-search">Назва сорту</label>
    <input class="ag-input" id="variety-search" name="q"
           type="search" placeholder="Наприклад, Беллароза">
  </div>
  <button class="ag-btn ag-btn--primary" type="submit">Знайти</button>
</form>
```

Для select використовуйте `ag-select`. Стани наведення і фокусу спільні з іншими контролами. Для помилки додайте `aria-invalid="true"`, видимий текст із класом `ag-error` і зв’язок через `aria-describedby`. Підказка має клас `ag-help`.

Placeholder доповнює видимий підпис. `readonly` зберігає можливість виділити значення. `disabled` використовується, коли поле тимчасово недоступне.

#### Секції й відступи

| Елемент | Клас | Поверхня й геометрія |
| --- | --- | --- |
| Основна секція | `ag-section` | Біла, межа 1 px, радіус 16 px, відступ 28 px |
| Компактна секція | `ag-section ag-section--compact` | Відступ 20 px |
| Виділена секція | `ag-section ag-section--green` | Фон `#f1f6ee` |
| Сіра секція | `ag-section ag-section--gray` | Фон `#f7f7f7` |
| Hero | `ag-hero` | Світло-зелений фон, радіус 22 px |
| Картка | `ag-card` | Біла, межа 1 px, радіус 12.8 px, відступ 16 px |
| Група секцій | `ag-stack` | Відстань 24 px |
| Адаптивна сітка карток | `ag-grid` | Мінімальна ширина картки 240 px, проміжок 16 px |

На екранах до 650 px основна секція отримує відступ 18 px. Компоновка може ставати одноколонковою. Довгий текст переноситься всередині елементів.

Шкала відступів у токенах становить 4, 8, 12, 16, 24, 32 і 48 px. Для конкретних компонентів допустимі зафіксовані системні значення 20 і 28 px. Тіні додаються до плаваючих меню за їхніми окремими правилами.

#### Таблиці й списки пропозицій

##### Порівняння даних

`ag-table-wrap` забезпечує межу, заокруглення та горизонтальне прокручування. Усередині розміщується семантична `table.ag-table`.

- Шапка світло-зелена, текст шапки основного зеленого кольору.
- Між рядками горизонтальні межі.
- Клітинки мають відступ 10 × 14 px.
- Для цін використовуйте `ag-table--numeric` і `ag-cell--number`.
- Заголовки колонок мають `scope="col"`. Підпис таблиці можна додати через `caption`.
- Обгортка отримує `role="region"`, назву через `aria-label` або `aria-labelledby` і `tabindex="0"`.

##### Пропозиції агромаркету

Поточні `am-market__rows` і `am-market__row` залишаються адаптивним списком `article`. Їхні межі, кольори, заокруглення й кнопки пов’язані з токенами системи. Дані продавця, ціна й дія можуть перебудовуватися на мобільному.

##### Таблиця статті

`ag-table ag-table--article` або звичайна таблиця всередині `site-article-body` отримує повну сітку меж, зелену шапку `#dcefd7`, темний текст і чергування світлих рядків. Відступи 12 × 14 px, інтервал 1.55. Це редакторський варіант таблиці.

Авторський HTML з наявними класами залишається сумісним. При редагуванні старої таблиці приберіть фіксовані ширини й додайте обгортку прокручування, якщо колонок багато.

#### Сумісність і межі першого етапу

Адаптери спільного CSS вже підключають до системи такі наявні класи.

| Наявний клас | Компонент |
| --- | --- |
| `potato-hero__button` | Допоміжна кнопка |
| `potato-hero__button--primary` | Головна кнопка |
| `potato-link` | Другорядна дія |
| `am-market__button`, `am-market__button--primary` | Кнопки агромаркету |
| `am-market__link` | Другорядна дія |
| `btn btn-success`, `btn btn-outline-success` | Стандартні Bootstrap-кнопки сайту |
| `potato-search .form-control`, поля всередині `am-market` | Поля |
| `potato-panel`, `am-market__panel`, `potato-card` | Поверхні |
| `potato-table` | Таблиця даних |
| `site-article-body` і редакторські класи | Стаття |

Для нових елементів використовуйте API `ag-*`. Старі адаптери дають поступову міграцію без одночасної заміни всіх шаблонів.

Базові контролі профілю й планера використовують спільні компоненти. Підтримувані імена сумісності та спеціалізовані стилі описані в [migration.md](docs/engineering/design-system/migration.md). Взаємодії описані в [interactions.md](docs/engineering/design-system/interactions.md), графіки — у [charts.md](docs/engineering/design-system/charts.md).

#### Перевірка й випуск

1. Запустіть збірку через `just static-build`, потім `just collectstatic`.
2. Відкрийте локальний `/design-system/` на широкому й мобільному екрані.
3. Перевірте Tab, видимий фокус, hover, active, disabled і помилки полів.
4. Перегляньте реальні сторінки культури, агромаркету й статті.
5. Запустіть релевантні Django-тести та `git diff --check`.
6. Додайте SCSS, зібраний CSS, документацію та HTML-приклади до одного PR.
7. При випуску оновіть версію статичних ресурсів відповідно до правил проєкту.

Зміни, що ламають HTML API компонента, потребують міграції його викликів у тому самому PR.

<!-- Source: docs/engineering/design-system/interactions.md -->
### Навігація, контролі та зворотний зв’язок

Доповнення дизайн-системи v1.1 від 25 листопада 2026 року.

Живі приклади розміщені в каталозі `/design-system/`. Спільні стилі містяться у `frontend/src/scss/_design-interactions.scss`, поведінка — у `frontend/src/js/design-system.js`. Обидва ресурси підключає базовий шаблон.

#### Навігація

| Компонент | Клас | Семантика та стани |
| --- | --- | --- |
| Переходи між сторінками або секціями | `ag-nav` | `nav` із посиланнями. Поточне має `aria-current="page"` або `"location"` |
| Перемикання вмісту в одному блоці | `ag-tabs`, `ag-tab-panel` | `tablist`, кнопки `tab`, відповідні `tabpanel` |
| Хлібні крихти | `ag-breadcrumbs` | `ol` усередині `nav` із доступною назвою, останній пункт поточний |
| Пагінація | `ag-pagination` | `ul` усередині `nav`, поточна сторінка має `aria-current="page"` |
| Меню акаунта | `ag-account`, `ag-account__links` | `details` із `summary`, усередині звичайні навігаційні посилання |
| Нижня мобільна навігація | `ag-mobile-nav` | Чотири підписані переходи, іконки 20 px |
| Розгортання фільтрів | `ag-disclosure`, `ag-disclosure__body` | Нативне `details` із підписаним `summary` |

Поточний пункт має колір основного зеленого. Переходи й вкладки мають підкреслення активного пункту. Посилання залишаються доступними з клавіатури. Довга навігація прокручується всередині свого блоку на вузькому екрані.

Для недоступної сторінки пагінації використовуйте `span aria-disabled="true"`. Для недоступної вкладки використовуйте нативний `disabled`.

##### Вкладки

Контейнер усіх вкладок і панелей має атрибут `data-ag-tabs`. Кожна вкладка отримує унікальний `id` та `aria-controls`, що посилається на унікальний ID панелі. Панель посилається назад через `aria-labelledby`.

```html
<div data-ag-tabs>
  <div class="ag-tabs" role="tablist" aria-label="Інформація про сорт">
    <button type="button" role="tab" id="description-tab"
            aria-controls="description-panel" aria-selected="true">Опис</button>
    <button type="button" role="tab" id="offers-tab"
            aria-controls="offers-panel" aria-selected="false">Пропозиції</button>
  </div>
  <div class="ag-tab-panel" role="tabpanel" id="description-panel"
       aria-labelledby="description-tab" tabindex="0">Опис сорту</div>
  <div class="ag-tab-panel" role="tabpanel" id="offers-panel"
       aria-labelledby="offers-tab" tabindex="0">Пропозиції продавців</div>
</div>
```

JavaScript приховує неактивні панелі. До ініціалізації їхній вміст доступний у документі.

- Клік активує вкладку.
- Стрілки ліворуч і праворуч переходять між доступними вкладками й активують їх.
- Home та End вибирають першу й останню.
- Tab переводить фокус від активної вкладки до її вмісту.
- Недоступні вкладки пропускаються.

##### Меню акаунта

Використовуйте `details class="ag-account" data-ag-account`. Клік по summary відкриває меню. Escape закриває й повертає фокус на summary. Клік поза меню закриває його. Пункти перебираються через Tab.

Меню може містити огляд профілю, щоденники, планер, налаштування та форум. У каталозі є приклад із доступною назвою й іконкою акаунта.

`ag-account__divider` відокремлює групи пунктів. Збережіть видимі текстові підписи.

##### Мобільна навігація

Зразок має чотири дії та живе у звичайному потоці каталогу. При підключенні на реальній сторінці використовуйте одну нижню панель, врахуйте safe-area і додайте до вмісту відступ під її висоту. Поточний компонент сайту мігрується окремим кроком.

#### Іконки

Використовується наявний локальний **Fontello**. Опис набору й шрифт уже містяться в `frontend/src/scss/css/fontello.css` і `frontend/src/scss/fonts/`. Дизайн-система підключає цей набір самостійно.

| Роль | Клас Fontello |
| --- | --- |
| Головна | `icon-home` |
| Пошук | `icon-search` |
| Акаунт | `icon-user-circle` |
| Календар | `icon-calendar` |
| Матеріали | `icon-book` |
| Додати | `icon-plus` |
| Список | `icon-th-list` |
| Новини | `icon-newspaper` |
| Час | `icon-clock` |
| Вхід і вихід | `icon-login`, `icon-logout` |

Клас `ag-icon` задає розмір 20 px. `ag-icon--small` дає 16 px, `ag-icon--large` — 24 px. Колір успадковується через `currentColor`.

```html
<button class="ag-btn ag-btn--secondary ag-icon-btn" type="button"
        aria-label="Додати рослину">
  <i class="ag-icon icon-plus" aria-hidden="true"></i>
</button>
```

Іконка біля тексту декоративна й отримує `aria-hidden="true"`. Кнопка лише з іконкою має `aria-label` і область натискання від 44 × 44 px. Для закриття використовується текстовий знак × зі зрозумілою доступною назвою.

Стрілки використовують погоджений символ → та модифікатори повороту з основного документа. Нові потрібні піктограми додавайте в спільний набір із прикладом у каталозі.

#### Checkbox і radio

Група оформлюється як `fieldset.ag-choice-group` із `legend`. Один варіант — `label.ag-choice`, усередині нативний input і текст. Натискання на текст також змінює вибір.

```html
<fieldset class="ag-choice-group">
  <legend>Призначення</legend>
  <label class="ag-choice">
    <input type="checkbox" name="purpose" value="table">
    <span>Столове<small>За потреби додайте пояснення.</small></span>
  </label>
</fieldset>
```

Для radio задайте однакове `name` всім варіантам однієї групи. Для checkbox допускається кілька значень. Колір вибору основний зелений, розмір контрола 18 px, висота рядка від 44 px.

Підтримуються звичайний, checked, indeterminate, disabled, focus-visible та invalid стани. Нативний вигляд галочки й radio залежить від браузера.

Частково вибрану групу задає властивість `input.indeterminate = true`. Для початкового стану доступний атрибут `data-ag-indeterminate`. Подальшу синхронізацію групи виконує її бізнес-логіка.

Помилка оформлюється через `aria-invalid="true"`, `aria-describedby` і текст `ag-error`. Позначайте помилку після перевірки даних.

#### Textarea та файли

Textarea використовує `ag-input ag-textarea`, видимий label і ті самі стани, що й однорядкове поле. Мінімальна висота 8rem. Зміна розміру дозволена по вертикалі.

Завантаження файлів використовує нативний `input type="file" class="ag-file"`. Додайте `accept` і `multiple` відповідно до сценарію. Атрибут `data-ag-file` показує назви вибраних файлів у допоміжному елементі, на який посилається `aria-describedby`.

Вибір файла й передавання на сервер — окремі дії. У компоненті вибору показуються назви. Обмеження розміру, перевірка вмісту, прогрес передавання та серверні помилки визначаються формою.

#### Модальні вікна

Використовується нативний `dialog.ag-dialog`. Максимальна ширина 34rem, на мобільному лишаються зовнішні відступи. Довгий вміст прокручується всередині.

```html
<button class="ag-btn ag-btn--secondary" type="button"
        data-ag-open-dialog="edit-plan-dialog">Змінити назву</button>

<dialog class="ag-dialog" id="edit-plan-dialog" aria-labelledby="edit-plan-title">
  <div class="ag-dialog__header">
    <h2 class="ag-card-title" id="edit-plan-title">Назва плану</h2>
    <button class="ag-btn ag-btn--text ag-icon-btn" type="button"
            data-ag-close-dialog aria-label="Закрити вікно">×</button>
  </div>
  <div class="ag-dialog__body">
    <!-- Тут розміщується форма зі своїм серверним обробником. -->
  </div>
</dialog>
```

- Відкриття через `data-ag-open-dialog` або `AgroMegaUI.openDialog(dialog, trigger)`.
- Нативний dialog робить решту сторінки недоступною для взаємодії.
- Початковий фокус визначається `autofocus`. У формі це перше потрібне поле, у підтвердженні видалення — «Скасувати».
- Tab і Shift+Tab залишаються в діалозі.
- Escape, явна кнопка закриття та «Скасувати» закривають його.
- Клік по підкладці залишає діалог відкритим.
- Після закриття фокус повертається до кнопки, що його відкрила.
- Для короткого пояснення наслідків використовуйте `aria-describedby`.
- Валідація й незбережений стан форми належать сценарію конкретної сторінки.

У каталозі форми використовують `method="dialog"` для демонстрації. На робочих сторінках форма надсилається до свого обробника, а діалог закривається після підтвердженого успіху.

##### Видалення

Видалення має окреме підтвердження з назвою об’єкта й конкретним поясненням наслідків. Якщо видалення незворотне, це зазначається в тексті.

Дія використовує `ag-btn ag-btn--primary ag-btn--danger`. Це семантичний модифікатор головної кнопки. Палітру доповнено кольорами `--ag-color-danger-hover` #8f1b1b і `--ag-color-danger-active` #731616.

«Скасувати» має допоміжне оформлення та початковий фокус. Запит видалення надсилається тільки після явного підтвердження, з CSRF-захистом і серверною перевіркою доступу.

#### Повідомлення

Базовий клас — `ag-notice`. Повідомлення має короткий заголовок і конкретне пояснення.

| Варіант | Модифікатор | Приклад |
| --- | --- | --- |
| Успіх | `ag-notice--success` | «Назву плану збережено» |
| Інформація | `ag-notice--info` | «Оберіть регіон для точнішого порівняння» |
| Попередження | `ag-notice--warning` | «Ціна давно не оновлювалася» |
| Помилка | `ag-notice--error` | «Збереження не вдалося. Повторіть спробу» |

Форма показує помилку біля відповідного поля. Загальне повідомлення доповнює її, коли проблема стосується всієї операції.

Спливаюче повідомлення створюється через спільний API.

```javascript
window.AgroMegaUI.notify('Назву плану збережено.', {
  kind: 'success',
  title: 'Готово'
});
```

Можливі kind — `success`, `info`, `warning`, `error`. Повідомлення додається до області оголошення для допоміжних технологій. Помилка має роль alert. Текст записується через `textContent`.

Спливаючі повідомлення залишаються до ручного закриття. Вони не перехоплюють фокус. Закриття з клавіатури повертає фокус до початкового елемента, коли він ще існує.

Для простого виклику з HTML доступні `data-ag-notify="Текст"` і `data-ag-notice-kind="success"`. Для закриття inline-повідомлення можна додати кнопку `data-ag-dismiss`.

#### Порожні стани

`ag-empty` групує заголовок, пояснення й потрібну дію.

- Перший запуск пояснює, з чого почати, і дає основну дію.
- Порожня вибірка пояснює можливість змінити пошук або фільтри.
- Відсутність історії пояснює, коли з’являться записи.
- Помилка завантаження оформлюється повідомленням із можливістю повторити запит.

Фраза має відповідати реальному стану даних. Уникайте декоративних повідомлень без наступного кроку.

#### Завантаження

`ag-loading` містить текст процесу й декоративний `ag-spinner aria-hidden="true"`. Контейнер може отримати `role="status"`.

Для кнопки під час запиту встановіть `disabled` та `aria-busy="true"`. Після відповіді поверніть доступність і покажіть результат. Відновлення відбувається також після помилки.

Індикатор враховує `prefers-reduced-motion`. Колір успадковується від тексту.

#### Повторне використання в динамічному вмісті

Бібліотека автоматично ініціалізує наявні вкладки й початковий indeterminate-стан. Для нового фрагмента після HTMX або іншого динамічного вставлення викличте

```javascript
window.AgroMegaUI.initialize(fragment);
```

##### Редактор розміщення на карті

Використовуйте кнопки `ag-btn ag-btn--secondary ag-icon-btn` з доступною назвою для масштабу і панорамування. Режим креслення має `aria-pressed`, undo та скасування. Координати залишаються у підписаному `ag-input ag-textarea` як доступна точна альтернатива. Попередні площа й місткість подані окремими значеннями у `ag-section`, результат перевірки сервера — як `ag-notice--error`.

Приклад — `core/planner/templates/planner/placement_form.html` та `map_canvas.html`. `core/planner/geometry.py` визначає серверну перевірку геометрії й місткості, `frontend/src/js/planner.js` оновлює попередній підрахунок. Кольори контуру позначають дані карти; план і факт мають також різні підписи та лінії.

##### Спільна форма факту

На desktop відкривайте форму у `ag-dialog` за допомогою `AgroMegaUI.openDialog`, на телефоні — як повну сторінку. Шаблон `core/planner/templates/planner/fact_content.html` використовується в обох випадках. Помилка збереження лишає форму доступною, повторне збереження використовує той самий ключ запиту. Перед відкиданням змінених даних потрібне підтвердження; після закриття фокус повертається до дії відкриття.

Повторний виклик зберігає поточний вибір уже ініціалізованих компонентів. Відкриття діалогів, закриття повідомлень, меню та вибір файлів використовують делеговані події.

Ці компоненти готові для підключення в робочі сценарії. Заміна старих меню й форм виконується під час міграції відповідної сторінки.

#### Перевірка

Перевіряйте Tab, Shift+Tab, стрілки вкладок, Home, End, Escape, збереження фокусу, disabled-стани, довгі підписи й екран 390 px. Для форми з файлами окремо перевіряйте її серверні обмеження.

Живі приклади в каталозі демонструють UI-поведінку й мають демонстраційні повідомлення.

<!-- Source: docs/engineering/design-system/layout.md -->
### Сітка та адаптивність

Правила дизайн-системи v1.2. Розміри в px нижче відповідають стандартному кореневому розміру шрифту 16 px.

#### Ширина сторінки

| Призначення | Клас | Максимальна ширина |
| --- | --- | --- |
| Каталог, агромаркет, робоча сторінка | `ag-container` | 1320 px разом із внутрішніми бічними відступами |
| Текст для тривалого читання | `ag-reading` | 72ch у межах батьківського контейнера |
| Самостійна форма | `ag-form-width` | 640 px у межах батьківського контейнера |
| Діалог | `ag-dialog` | 544 px, із зовнішніми відступами на вузькому екрані |

Контейнер центрується. Його бічні відступи становлять 16 px до ширини екрана 768 px і 24 px від 768 px.

`ag-container` задається один раз на рівні сторінки. Секції всередині використовують її доступну ширину. У шаблонах, де вже є Bootstrap `container`, використовуйте наявний зовнішній контейнер, щоб не подвоїти поля.

Текстові матеріали можуть містити широку таблицю. Її прокручування обмежується обгорткою таблиці.

#### Діапазони адаптивності

| Ширина екрана | Основна поведінка |
| --- | --- |
| До 767 px | Одна основна колонка, бічні відступи 16 px, перенесення груп дій |
| 768–991 px | Дві колонки лише за достатнього місця для вмісту, бічні відступи 24 px |
| Від 992 px | Основний вміст і додаткова панель можуть стояти поряд |
| Від 1320 px | Сторінка центрується в межах своєї максимальної ширини |

Розміри шрифту користувача можуть змінюватися. Компоненти повинні переносити текст і розширюватися по висоті.

Базові контрольні ширини для перевірки — 390, 768 і 1280 px. Додатково перевіряйте 320 px, якщо є багато дій або довгі підписи.

Наявні сторінки використовують також локальні пороги 480 і 650 px. Під час міграції звіряйте їхню поведінку з цими правилами.

#### Стандартні композиції

##### Секції на всю ширину

`ag-stack` розміщує секції вертикально з проміжком 24 px. Секція має власні внутрішні відступи. Основна сторінка залишається однією колонкою.

##### Основний вміст і додаткова панель

`ag-layout` використовує пропорцію 1.76 до 1, як у погодженому агромаркеті. Відстань між колонками 24 px. До 992 px вони складаються в одну колонку.

На мобільному першим іде основний вміст. Додаткова панель розміщується після нього в HTML. Наприклад, список пропозицій передує графіку.

##### Дві рівні колонки

`ag-layout ag-layout--equal` дає дві рівні колонки від 768 px. Нижче вони складаються вертикально. Цей варіант підходить для вступу й форми або двох рівнозначних блоків.

##### Сітка карток

`ag-grid` автоматично визначає кількість колонок за доступною шириною. Мінімальна бажана ширина картки 240 px, проміжок 16 px. На вузькому екрані картка займає доступну ширину.

Кількість колонок визначає фактична ширина контейнера. У карток однієї групи спільні правила зображення, заголовка та дії.

```html
<div class="ag-container ag-ui">
  <div class="ag-layout">
    <main class="ag-stack">
      <section class="ag-section">Основний вміст</section>
      <section class="ag-section">Додаткова інформація</section>
    </main>
    <aside class="ag-section ag-section--compact">Панель огляду</aside>
  </div>
</div>
```

#### Вертикальний ритм

- Відстань між основними секціями 24 px.
- Проміжок між картками й пов’язаними полями 16 px.
- Між підписом і полем використовується системний відступ компонента.
- Між заголовком секції та її вмістом 16–24 px.
- Внутрішні відступи секцій і карток визначені в основному документі дизайн-системи.
- Контент не притискається до нижньої навігації або інших закріплених елементів.

Ці значення задаються токенами. Відступи однієї композиції не повинні накопичуватися через кілька вкладених контейнерів.

#### Перенесення тексту й дій

Заголовки, назви сортів і компаній переносяться без фіксованої висоти. Повна назва доступна в основному вмісті. Скорочення рядка допустиме лише в щільних допоміжних списках із доступом до повної назви.

Кнопки можуть переноситися в наступний рядок. У компактній групі зберігається однаковий проміжок. Основна дія форми має чіткий текст і достатню область натискання.

У модальному вікні на вузькому екрані дії стають вертикальними відповідно до компонента. Порядок читання і керування клавіатурою визначається HTML.

Для дітей grid і flex задавайте `min-width: 0`, коли їхній текст або таблиця можуть розширити колонку.

#### Таблиці, вкладки та медіа

- Таблиця даних може прокручуватися горизонтально всередині `ag-table-wrap`.
- Увесь документ зберігає ширину екрана.
- Вкладки прокручуються всередині навігації.
- Зображення й відео обмежені шириною свого контейнера.
- Інформація, доступна через наведення, має також відкриватися натисканням або фокусом.

#### Закріплені елементи

Нижня мобільна навігація враховує `env(safe-area-inset-bottom)`. Сторінка резервує під неї місце відповідно до реальної висоти панелі.

Закріплені таби й верхні панелі враховують висоту хедера. Перехід за якорем залишає заголовок видимим. Для наявних сторінок використовується `--reading-top`.

Модальне вікно відкривається у верхньому шарі браузера. Звичайні закріплені панелі залишаються під ним.

#### Робоча область карти

Карта планера має окрему композицію з компактною навігацією `ag-nav`, рядом дій `ag-btn`, полотном і панеллю деталей `ag-card`. Полотно займає доступний залишок висоти `100dvh`. На вузьких екранах навігація й довгі ряди контролів прокручуються локально, а панель деталей відкривається знизу та враховує safe-area. Усі дії доступні в межах панелі, включно з останнім полем і кнопкою. Панель має власний скрол.

Дерево зон і розміщень відкривається як `ag-disclosure`; панель вибраної зони містить згортані розділи розмірів, посадок, справ та історії. Повні назви доступні в списку та панелі. Полотно може скорочувати підписи й уникати їхнього накладання.

Приклад реалізації — `core/planner/templates/planner/map.html` і `frontend/src/scss/planner.scss`. Контроль висоти виконується на 320, 390, 768 і 1280 px, у тому числі після відкриття довгої панелі та зміни орієнтації.

#### Стан перевірки сторінки

Перед завершенням UI-роботи перевірте перенесення довгої української назви, набір із кількох кнопок, заповнену й порожню форму, таблицю та екранну клавіатуру. За масштабування тексту вміст має залишатися доступним.

<!-- Source: docs/engineering/design-system/cards-and-images.md -->
### Картки та зображення

Правила дизайн-системи v1.3. Спільна основа для карток сорту, компанії, оголошення й статті. Живі приклади — `/design-system/#cards`. Міграція робочих списків виконується окремо.

#### Спільна структура

`article.ag-card.ag-content-card` містить необов’язкове зображення, `ag-content-card__body` та `ag-content-card__actions`. Основа використовує чинні токени поверхні, межі, радіуса й відступу. Нові кольори для типів карток не вводяться.

- Біле тло, межа 1 px, радіус картки 0.8rem, внутрішній відступ 16 px, проміжки 16 px.
- Назва — `ag-card-title`, 18 px, вага 800, колір основного тексту. Семантичний рівень h2/h3 визначає сторінка.
- Опис — `ag-text`, дата й метадані — `ag-caption`. Ціна — `ag-content-card__price`, основний зелений, 18 px, вага 800.
- Ряд дій притискається донизу картки. У межах одного ряду сітки картки мають однакову висоту. Фіксованої висоти картки немає.
- Довгі назви показуються повністю, переносяться й збільшують висоту ряду. Не застосовуйте ellipsis чи line-clamp до назв.
- Короткий опис готуйте на рівні даних як окремий plain-text excerpt. Не вставляйте повний HTML статті в картку, не обрізайте HTML рядком і не визначайте довжину назви через CSS.
- Сітка `ag-grid` має мінімальну ширину картки 240 px і проміжок 16 px. На вузькому екрані картки займають доступну ширину, дії переносяться.

#### Варіанти вмісту

| Тип | Порядок інформації | Зображення | Дії |
| --- | --- | --- | --- |
| Сорт | Назва, короткі підтверджені характеристики | Необов’язкове фото 4:3. Без фото — компактна текстова картка | «Про сорт», «Пропозиції» |
| Компанія | Логотип, назва, регіон, короткий опис | Квадратна область до 128 px, логотип повністю | «Переглянути компанію» |
| Оголошення | Фото, назва, ціна, регіон і дата | 4:3. За відсутності фото — заглушка | «Переглянути оголошення» |
| Стаття | Фото, рубрика, назва, короткий опис, дата | 16:9. За відсутності фото — текстова картка без порожньої області | «Читати статтю» |

У робочому списку використовуйте один тип карток. Змішані типи в каталозі показані поряд лише для порівняння.

Варіанти визначають склад вмісту. Не додавайте окрему палітру або нові розміри кнопок для кожного типу. `ag-content-card--company` обмежує розмір логотипа. Інші варіанти збираються зі спільних класів.

Пропозиція агромаркету з продавцем, ціною й контактами залишається адаптивним рядком, описаним у README. Не замінюйте її вертикальною карткою без окремого погодження.

#### Кліки та стани

Картка є контейнером. Посилання й кнопки всередині мають власні дії. Не обгортайте всю картку посиланням, коли всередині є інші дії, не додавайте `onclick` контейнеру й не використовуйте stretched-link поверх кнопок.

Назва може бути посиланням `ag-content-card__title-link`. Картка зі звичайним заголовком і діями внизу також допустима. Видимий текст повторюваної дії доповнюйте доступним контекстом через `aria-label`, наприклад «Про сорт Беллароза».

При наведенні посилання назва стає зеленою й підкреслюється. Натиснута назва темніша. Клавіатурний фокус має спільний видимий контур, межа картки стає зеленою через `:focus-within`. Картка не підстрибує, не масштабується й не отримує тінь від hover. Стани кнопок беруться зі спільного API.

Недоступну дію пояснюйте текстом і використовуйте стандартний disabled-стан. Архівність, відсутність товару або неактуальність ціни не визначаються самим фото чи кольором картки.

#### Фото та логотипи

| Клас | Правило |
| --- | --- |
| `ag-media` | Фото 4:3, `object-fit: cover`, центр обрізання |
| `ag-media--wide` | Фото статті 16:9 |
| `ag-media--square` | Квадратна область |
| `ag-media--contain` | Повне зображення, `object-fit: contain`, відступ 16 px |
| `ag-media__fallback` | Текст заглушки на системному світло-зеленому тлі |

Не розтягуйте зображення з порушенням пропорцій. Логотипи, схеми й зображення з важливими написами показуйте через contain. Не перефарбовуйте логотипи, не накладайте зелений фільтр і не змінюйте їхній фон примусово. Прозорий логотип лежить на білій поверхні.

Для фотографій перевіряйте кадрування на мобільному. Якщо ключовий об’єкт не в центрі, задайте підтверджену редактором фокусну точку через `object-position` у власному модифікаторі або з даних. Довільне обрізання не повинно приховувати важливі ознаки рослини чи товару. На сторінці матеріалу діагностичні фотографії показуються повністю або з можливістю відкрити оригінал.

Фотографії й логотипи можуть містити кольори поза UI-палітрою. Це не підстава додавати їхні кольори до токенів кнопок і поверхонь.

#### Немає фото або завантаження не вдалося

Відсутність URL визначає сервер. Не рендерте `img src=""`. Для сорту й статті пропускайте медіаобласть. Для компанії показуйте квадратну заглушку «Без логотипа», для оголошення — «Без фото».

Якщо URL є, `img[data-ag-image]` усередині `ag-media` підключає спільну обробку помилки. Під зображенням розміщується `ag-media__fallback` з `aria-hidden="true"`. При помилці JS ховає зламаний img, зберігає геометрію області й дає доступну назву на основі alt. При успішному повторному завантаженні картинка повертається. Компонент обробляє також помилку, що сталася до запуску JS. Для фрагментів HTMX використовується спільний `AgroMegaUI.initialize(root)`.

Якщо фото не завантажилося, назва, ціна й дії залишаються доступними. Заглушка не є фотографією іншого сорту чи товару. Не підставляйте випадкове фото як справжнє. У каталозі дизайн-системи використане локальне фото поля лише як явно позначений зразок кадрування.

#### Доступність і доставка

- Інформативне фото має короткий конкретний alt. Не починайте з «зображення» чи «фото». Декоративне зображення з повністю повтореною інформацією має `alt=""`.
- Логотип біля видимої назви компанії може мати порожній alt. Якщо логотип є єдиним вмістом посилання, назва посилання обов’язкова.
- Додавайте до img реальні `width` і `height` джерела. Медіаконтейнер резервує місце через aspect-ratio.
- Для зображень нижче першого екрана використовуйте `loading="lazy" decoding="async"`. Головне видиме фото не завантажуйте ліниво. `fetchpriority="high"` доречний лише для головного зображення сторінки.
- Якщо сервер уже генерує варіанти, передавайте `srcset` і `sizes` відповідно до фактичної сітки. Не вигадуйте URL неіснуючих розмірів. Впровадження генерації мініатюр — окрема задача.
- Вибирайте достатній для фактичного розміру ресурс. Не завантажуйте оригінал великого фото заради маленької картки, якщо є готова мініатюра.
- Завантаження всього списку показує спільний loading-стан. Порожній список має спільний empty-state, а не сітку порожніх карток.

#### Приклад

```html
<article class="ag-card ag-content-card" aria-labelledby="variety-title-42">
  <div class="ag-media">
    <span class="ag-media__fallback" aria-hidden="true">Фото не завантажилося</span>
    <img data-ag-image src="/media/variety.jpg" alt="Червоні бульби сорту Беллароза"
         width="1200" height="900" loading="lazy" decoding="async">
  </div>
  <div class="ag-content-card__body">
    <h3 class="ag-card-title" id="variety-title-42">Беллароза</h3>
    <p class="ag-text">Ранній столовий сорт.</p>
  </div>
  <div class="ag-content-card__actions">
    <a class="ag-btn ag-btn--text" href="/variety/42/" aria-label="Про сорт Беллароза">Про сорт</a>
    <a class="ag-btn ag-btn--text" href="/market/42/" aria-label="Пропозиції сорту Беллароза">Пропозиції</a>
  </div>
</article>
```

URL у прикладі умовні. У Django-шаблоні використовуйте фактичні URL об’єкта й унікальні id. Фото додавайте лише коли URL заповнений.

#### Перевірка

Перевірте 320, 390, 768 і 1280 px, довгу назву, відсутнє фото, зламаний URL, різні пропорції логотипів, Tab і видимий фокус. Контент не виходить за картку, всі дії доступні, помилка фото не змінює висоту медіаобласті.

<!-- Source: docs/engineering/design-system/data-formatting.md -->
### Відображення даних

Правила дизайн-системи v1.2 для нових і оновлюваних компонентів. Приклади в каталозі демонстраційні.

#### Числа

Використовуйте українську локалізацію. Десятковий роздільник — кома, роздільник тисяч — нерозривний пробіл.

| Значення | Вигляд |
| --- | --- |
| Кількість | 1 250 |
| Грошова сума | 1 250,00 грн |
| Звичайний вимір | 2,5 м |
| Зміна у відсотках | −11,5 % |
| Діапазон | 25,00–55,00 грн |

У готовому інтерфейсі між числом і короткою одиницею або валютою використовується нерозривний пробіл. Цифри вирівнюються через `font-variant-numeric: tabular-nums`, коли користувач порівнює значення в таблиці.

Для діапазону використовується тире –. Для від’ємного значення використовується математичний мінус −. Знак зміни доповнює колір.

На клієнті можна використовувати `Intl.NumberFormat("uk-UA")`, на сервері — локалізоване форматування Django. Сервер зберігає грошові значення в Decimal. Округлення в інтерфейсі зберігає точність до двох знаків для ціни.

#### Ціна й валюта

| Ситуація | Підпис |
| --- | --- |
| Відома ціна | 35,00 грн |
| Відомий діапазон | 25,00–55,00 грн |
| Підтверджена одиниця | 35,00 грн/кг |
| Мінімальна ціна без відомого максимуму | Від 25,00 грн |
| Ціна не заповнена | Ціну не вказано |
| Продавець явно вказав домовленість | Договірна |
| Товар явно безкоштовний | Безкоштовно |

Для гривні в нових UI-компонентах використовуємо «грн» без крапки. Поточна модель повертає також «грн.». Її старі підписи приводяться до правила при міграції компонента.

У компактних багатовалютних таблицях валюти позначаємо однозначними кодами USD, EUR і GBP. Значення різних валют показуємо окремими групами. Сортування ціни виконується в межах однієї валюти.

Фасування й одиниця показуються поруч із ціною, коли вони відомі. При невідомій одиниці використовується підпис «Ціна пропозиції», а в поясненні — «Фасування уточнюйте у продавця».

Нуль у сирих даних потребує трактування доменом. Наприклад, у формі оголошення він може означати домовленість, а в ринковій вибірці така ціна може бути невалідною. UI бере готовий статус від логіки відповідного розділу.

#### Дати й час

| Призначення | Формат |
| --- | --- |
| Точна дата | 25.11.2026 |
| Дата в короткій осі графіка | 25.11 |
| Дата й час | 25.11.2026, 14:30 UTC |
| Контекстна дата задачі | Сьогодні · 25.11.2026 |
| Приклад HTML | `<time datetime="2026-11-25">25.11.2026</time>` |

Рік показується в таблицях, історії та підказках. На короткій осі графіка його можна винести в підпис періоду.

Часові мітки зберігаються в UTC. Показ часу відповідає часовому поясу активного інтерфейсу й має його підпис. Поточний `TIME_ZONE` проєкту — UTC. Зміна продуктового часового поясу оформлюється окремо.

Календарна дата посадки або запланованої справи залишається вибраною датою. Вона не перетворюється між часовими поясами як часовий момент.

«Сьогодні» й «Учора» визначаються в тому самому часовому поясі, що й решта дат інтерфейсу.

#### Оновлення та перевірка

| Підпис | Значення |
| --- | --- |
| Оновлено | Дата зміни відповідних даних |
| Перевірено | Дата успішної перевірки джерела |
| Останнє спостереження | Останній запис, який використаний у показнику |
| Потребує оновлення | Дані вийшли за термін актуальності свого розділу |

Ціна може залишитися однаковою після повторної перевірки. Дата зміни ціни й дата її перевірки мають різний зміст.

Термін актуальності визначає серверна логіка відповідного розділу. Компонент отримує готовий статус. Дні з невдалим збором даних залишаються пропусками в історії.

#### Відсутні дані й нуль

Порожнє значення пояснюється словами, коли воно впливає на вибір користувача. Для допоміжної клітинки таблиці допустиме тире — із поясненням у підписі таблиці.

- «Ціну не вказано» — невідома ціна.
- «Наявність уточнюйте» — невідомий стан наявності.
- «Дату не вказано» — відсутня дата.
- «Немає спостережень за цей період» — порожня історія.
- 0 — підтверджене числове значення.

Якщо відсутня характеристика, у повному описі можна показати «Ще не додано». У короткій картці поле можна пропустити, зберігши коректну структуру.

#### Статуси

Статус супроводжується текстом. Колір використовується як додаткова ознака.

| Контекст | Підписи |
| --- | --- |
| Пропозиція | У наявності, Під замовлення, Немає в наявності, Наявність уточнюйте |
| Справа | Заплановано, Прострочено, Виконано |
| Дані | Актуальні, Потребують оновлення, Ще не додано |

Показуйте статус лише за підтвердженими даними або правилами моделі. Відсутність відповіді парсера сама по собі не визначає наявність товару.

#### Одиниці й розміри

Використовуйте спільні скорочення — кг, г, л, мл, м, см, м², га. Десяткові значення можуть мати різну кількість знаків залежно від точності виміру.

- Розмір ділянки — 20 × 12 м.
- Площа — 240 м².
- Фасування — 10 кг.
- Відстань — 25–30 см.

Число й одиниця розміщуються поруч. У формі одиниця вказується в label, наприклад «Ширина, м».

#### Кількості й сортування

Для українських форм використовуйте локалізовані відмінки — 1 пропозиція, 2 пропозиції, 5 пропозицій, 21 пропозиція, 11 пропозицій.

Для компактних показників можна використовувати сталий підпис — «Пропозицій 20», «Продавців 7».

Напрямок сортування описується текстом — «Від найнижчої ціни», «Від найвищої ціни», «За назвою». Таблиця також може використовувати `aria-sort` на активному заголовку колонки.

<!-- Source: docs/engineering/design-system/writing.md -->
### Мова інтерфейсу

Правила дизайн-системи v1.2. Основна мова інтерфейсу — українська.

#### Тон і побудова фраз

Звертайтеся до користувача через дієслово — «Оберіть сорт», «Вкажіть назву», «Збережіть зміни». У поясненнях доречне «ваш», із малої літери.

Пишіть короткими реченнями. Називайте дію та її результат. Крапка завершує речення в описі. Короткі назви кнопок і полів залишаються без крапки.

Одна дія має однакову назву в однакових контекстах. Назви культури, сорту й компанії зберігають написання з даних.

#### Словник дій

| Сценарій | Текст |
| --- | --- |
| Пошук за введеним запитом | Знайти |
| Підтвердження фільтрів або сортування | Застосувати |
| Перехід до пропозицій за вибраною культурою | Показати пропозиції |
| Відкрити параметри вибірки | Фільтри |
| Повернути всі фільтри до початкового стану | Скинути фільтри |
| Очистити лише пошуковий запит | Очистити пошук |
| Зберегти редагування | Зберегти |
| Створити новий об’єкт | Створити план, Додати рослину, Додати оголошення |
| Вийти з редагування через явне скасування | Скасувати |
| Закрити інформаційне вікно | Закрити |
| Змінити наявний об’єкт | Редагувати |
| Прибрати з можливістю відновлення через архів | Архівувати |
| Відновити з архіву | Відновити |
| Остаточне видалення після підтвердження | Видалити |
| Повторити невдалу операцію | Повторити спробу |
| Відкрити всі записи на окремій сторінці | Усі сорти, Усі пропозиції, Усі компанії |
| Розгорнути додаткові записи на поточній сторінці | Побачити більше |
| Повернути розгорнутий блок до короткого вигляду | Згорнути |
| Відкрити пропозиції конкретного сорту | Порівняти |
| Перейти до повної статті про сорт | Повний опис сорту |

Якщо на сторінці є кілька схожих дій, додавайте об’єкт — «Видалити план», «Зберегти назву». Текст повинен залишатися зрозумілим без стрілки або іконки.

Доступна назва іконкової кнопки описує дію — «Додати рослину», «Закрити повідомлення».

#### Заголовки й описи

Заголовок називає вміст блоку — «Сорти», «Пропозиції продавців», «Характеристики сорту». Категорію можна винести в контекст сторінки, щоб уникнути повторення в кожній секції.

Опис пояснює, що користувач може зробити або як трактувати дані. Наприклад, «Оберіть сорт, щоб порівняти пропозиції продавців».

Розмір заголовка визначається візуальним класом, а рівень H1–H6 — структурою документа.

#### Підписи полів

Видимий label називає дані — «Назва ділянки», «Дата посадки», «Ширина, м».

Placeholder містить приклад — «Наприклад, Беллароза». Підказка пояснює формат або наслідки вибору.

У формах із необов’язковими полями позначайте їх текстом «необов’язково». Якщо більшість полів необов’язкові, обов’язкові позначаються словом «обов’язково». Використовуйте один спосіб у межах форми й відповідний атрибут `required`.

#### Помилки

Повідомлення пояснює, що виправити або яку дію виконати.

| Ситуація | Приклад |
| --- | --- |
| Порожня назва | Вкажіть назву ділянки. |
| Неправильна дата | Вкажіть дату у форматі ДД.ММ.РРРР. |
| Значення поза межами | Вкажіть ширину від 2 до 5 000 м. |
| Невдале збереження | Зміни не вдалося зберегти. Повторіть спробу. |
| Втрачений зв’язок | Перевірте з’єднання та повторіть спробу. |
| Завеликий файл | Оберіть файл до [дозволений розмір]. |

Конкретні межі й формати беруться з правил поля. Якщо браузер сам визначає формат нативного поля дати, повідомлення має відповідати цьому полю.

Помилки полів показуються поруч із полями. Загальна помилка форми містить зрозумілий підсумок. Збережіть введені дані для повторної спроби.

#### Успіх і завантаження

Успішне повідомлення називає завершену дію — «Назву плану збережено», «Рослину додано», «Фільтри застосовано».

Під час очікування використовуйте «Зберігаємо…», «Завантажуємо пропозиції…», «Оновлюємо дані…». Текст відповідає операції.

Результат показується після підтвердження операції. Невдала дія отримує пояснення й наступний крок.

#### Підтвердження та незбережені зміни

Підтвердження називає об’єкт і наслідки — «Видалити план “Мій город”?». Опис пояснює, які пов’язані дані зачіпаються та чи доступне відновлення.

Кнопка підтвердження конкретна — «Видалити план». Друга дія — «Скасувати».

Якщо вихід із форми втратить введені зміни, використовуйте заголовок «Залишити сторінку без збереження?», опис наслідків і дії «Продовжити редагування» та «Вийти без збереження». Впровадження перевірки незбереженого стану належить конкретній формі.

#### Порожні стани

Пояснюйте причину й можливий наступний крок.

| Стан | Заголовок | Пояснення або дія |
| --- | --- | --- |
| Перший запуск | Планів поки немає | Створіть ділянку, щоб розмістити грядки й рослини. Створити план |
| Пошук без результатів | Нічого не знайдено | Спробуйте іншу назву або змініть фільтри. |
| Порожня категорія | Пропозицій поки немає | Перегляньте іншу категорію або поверніться пізніше. |
| Порожня історія | Історія накопичується | Після наступних перевірок тут з’являться записи цін. |

#### Терміни AgroMega

- «Культура» — категорія рослини, наприклад картопля.
- «Сорт» — конкретний сорт із каталогу.
- «Пропозиція» — товар або умови продажу від продавця в агромаркеті.
- «Оголошення» — окремий запис у розділі оголошень.
- «Компанія» — профіль організації.
- «Продавець» — учасник, чия пропозиція показана.
- «Планер» — інструмент планування ділянки.
- «План» — конкретна ділянка або сезон у планері.
- «Справа» — майбутня запланована дія.
- «Запис щоденника» — зафіксована подія або виконана дія.

При перекладі інтерфейсу кожна мова отримує свій набір підписів із тими самими значеннями й сценаріями.

<!-- Source: docs/engineering/design-system/charts.md -->
### Графіки та дані

Дизайн-система v1.4. Живі приклади — `/design-system/#charts`.

#### Що показує графік цін

Спільний компонент відображає збережені денні мінімум і максимум заявлених цін. Це не середня ціна угоди й не медіана. Поточна модель не дає підстав позначати ці ряди медіаною.

Над графіком залишається поточний діапазон із підписами «Найнижча ціна» та «Найвища ціна», кількість пропозицій і дата останнього спостереження. Поточний діапазон і період історії — різні зрізи. Зміна складу продавців, фасування й одиниць продажу може впливати на них. Не додавайте `/кг` без підтвердженої нормалізації одиниці.

#### Візуальне кодування

- Суцільна лінія й круглі точки — мінімальна ціна.
- Пунктирна лінія й квадратні точки — максимальна ціна.
- Основний зелений `--ag-color-primary` використовується для обох рядів. Відмінність доступна без розпізнавання кольору.
- Смуга між рядами має той самий зелений із непрозорістю 10%. Вона позначає діапазон, а не похибку чи кількість угод.
- Осі мають `--ag-color-muted`, сітка — `--ag-color-border`, фон успадковується від секції.
- Вертикальна шкала починається з нуля, містить три підписані значення з валютою. Верхня межа округлюється вгору й завжди вміщує всі точки.
- Горизонтальна шкала відповідає календарним дням. Різні інтервали між перевірками не стискаються до рівновіддалених точок.
- Пропущені дні розривають лінії та заливку. Нуль, попередня ціна й інтерпольоване значення замість пропуску не підставляються.

Різні валюти завжди мають окремі графіки й таблиці. Немає прихованого перерахунку курсу. Для UAH показуємо «грн», для інших валют — їхній код.

#### Малі вибірки й доступність

Без історії показується пояснення накопичення даних. Один день показується в таблиці без тренду. Від двох днів доступний графік, але точки в непослідовні дні не з’єднуються. Один продавець не означає ринкову репрезентативність. Не додавайте оцінку «ринкова ціна» чи відсоток зміни без визначеної методики.

SVG має title і desc з унікальними id, зрозумілий опис серій і періоду. Нативні підказки точок допоміжні. Точні значення та кількість пропозицій доступні через «Дані та методика» в семантичній таблиці й із клавіатури. Hover не є єдиним способом отримати дані.

На мобільному поточний діапазон переноситься. Для читабельності підписів лише область графіка може прокручуватися горизонтально, сама сторінка залишається в межах екрана. Область має доступну назву й фокус. Графік статичний, без анімацій, автоматичного руху й залежності від JavaScript.

#### Код і підключення

- `core/posts/price_chart.py` — чиста функція підготовки координат і локалізованих підписів.
- `core/posts/templatetags/design_system.py` — `{% render_price_chart group "unique-prefix" %}`.
- `core/posts/templates/posts/includes/ui/price_chart.html` — спільна розмітка v1.4 у DEBUG-каталозі. Робочі сторінки категорій і Агромаркету зберігають чинні локалізовані графіки та дані.
- `frontend/src/scss/_design-charts.scss` — спільний вигляд.

Група містить `currency_code`, `min`, `max`, `offer_count`, `updated_at`, `start`, `end`, `history`. Кожен запис історії має календарний `day`, `min`, `max`, `offer_count`. Джерело має відфільтрувати неприпустимі значення й дати до побудови графіка. Передавайте унікальний префікс на кожне місце використання, код валюти додається автоматично. Функція не змінює вхідні дані.

Компонент не змінює частоту збору цін, правила актуальності чи вибірку продавців. Для їх зміни потрібна окрема продуктова задача.

#### Географічні дані атласу

- Спільний `_design-atlas.scss` використовує `--ag-color-atlas-crop-1`–`15` лише як категоріальні кольори лідерів, а п'ять кількісних класів — відтінки `--ag-color-primary`. Межі кількісних класів обчислюються один раз на весь опублікований інтервал.
- `--ag-color-atlas-missing` означає пропуск, `--ag-color-atlas-zero` — явний нуль. `--ag-color-warning-bg` з пунктирною рамкою позначає несумісний показник, `--ag-color-surface-green` — співлідерів. Часткові лідери мають пунктирний контур і X із Y у тексті. `--ag-color-atlas-editorial` та окремий контур резервуються для Росії за POL-A01, незалежно від значення. Цей стан окремо пояснюється в легенді й картці.
- На мобільному зміни фільтрів у панелі застосовуються разом через «Показати», «Скасувати» зберігає чинний контекст. Рік доступний також через незалежний бігунок. При закритті картки карта повертається до повної ширини; пошук повідомляє про відсутність результатів.
- Для несумісного показника не виводиться географічний знаменник. В інших режимах пояснення називає попередній набір територій і обмежене покриття USDA PSD. Маркери вибирають конкретну територію; перекриті маркери приховуються при поточному масштабі.
- Активна територія має видимий контур. Клавіатурний шлях — пошук і список країн, кнопки масштабу, точний рік та таблиця. Колір і наведення доповнюються текстом, а карта та картка читають один зріз. Тематичний символ рослини доповнює категоріальний колір; символи співлідерів замінюються кількістю, редакційний стан Росії не має символу.
- Річна історія використовує осі, сітку, лінію й точки спільного графіка; шкала від нуля, пропуски розривають лінію. Таблиця має ті самі значення й одиницю.
- Приклад станів — `/design-system/#atlas-states`.

<!-- Source: docs/engineering/design-system/quality.md -->
### Перевірка дизайн-системи

#### Обов’язкові перевірки

1. Source gate автоматично запускається перед npm build:static. `just design-check` або `npm run check:design` з frontend. Перевіряються кольори компонентів, визначення токенів, бюджет старих кольорів, посилання документації та власник potato-кнопок.
2. `just design-test` — тести формату цін, осей, розривів, малих вибірок, незмінності даних і шаблонів, а також інтеграція категорій та агромаркету.
3. `just static-build`, `just collectstatic` — збірка реальних статичних ресурсів.
4. У локальному `/design-system/` натисніть «Перевірити дизайн-систему» на ширинах 320, 390, 768 і 1280 px. Звіт містить axe-core WCAG A/AA та 2.1 AA, дубльовані id, переповнення сторінки й карток. Поле `needsReview` потребує ручної оцінки. `passed: true` не є сертифікацією повної доступності.
5. Перевірте Tab, Shift+Tab, Escape, вкладки зі стрілками, фокус після діалогу, розгортання фільтрів, disabled і помилки.
6. Збережіть знімки ключових секцій на цих ширинах, порівняйте з погодженим зразком. Перегляньте реальні сторінки категорії, ринку й авторизованого профілю. Порожні, довгі й помилкові стани перевіряються окремо.
7. `git diff --check`.

axe-core підключається лише в DEBUG-каталозі, а не в базовому шаблоні робочого сайту. Компоненти сайту не залежать від аудиту. Інструмент запускається лише кнопкою, не впливає на звичайну роботу користувача й не відсилає звіт на зовнішній сервер.

#### Порівняння знімків

`python tools/design-system/compare.py baseline.png current.png` порівнює знімки однакового розміру й повідомляє частку змінених пікселів. Потрібен Pillow з залежностей проєкту. За замовчуванням допускається 0.5% пікселів зі зміною каналів більше 20. Параметр `--threshold` змінює допустиму частку.

Робіть знімки в одному браузері, на однаковому viewport, після завантаження локальних шрифтів і зображень, у тому самому місці сторінки й стані фокусу. Для перевірки стилю використовуйте фіксовані приклади каталогу, а не живі ціни. Зміна браузера, шрифтів або стану фокусу може дати хибну різницю. Еталон оновлюється лише після візуального перегляду diff, а не щоб приховати падіння.

#### Нові компоненти та спадковий код

В усіх `_design-*.scss` кольори задаються тільки через `--ag-*`. Новий токен має роль і пояснення в документації. Якщо потрібно допустити старий колір, спочатку мігруйте його або обґрунтуйте явний виняток на рев’ю. Не перегенеровуйте legacy-colors.json автоматично при падінні перевірки. Після підтвердженої міграції його бюджет можна зменшити.

Збірка, source gate й Django-тести працюють без стороннього сервісу. Перевірка браузера й еталонних знімків — окремий локальний крок. У репозиторії наразі немає налаштованого CI pipeline. Ці команди готові для включення в нього, але автоматичний запуск у CI тут не заявляється.

Сам контроль перевіряється командою python3 -B -m unittest discover -s tools/design-system -p "test_*.py".

<!-- Source: docs/engineering/design-system/migration.md -->
### Міграція на спільні компоненти

#### Єдиний власник

Базові кнопки, їхні стани, поля, поверхні й редакторські таблиці належать `design-system.scss`. Локальні файли відповідають за композицію, поведінку конкретної сторінки та спеціалізовані елементи.

У v1.4 прибрані дубльовані визначення кнопок із `_potato-controls.scss`, `_market.scss`, `profile.css` і `planner.css`. Для поточних шаблонів і рядків, які створює JS, збережено імена `potato-hero__button`, `am-market__button`, `am-btn` і `planner-button`. Це підтримуваний API сумісності. Профільні імена та імена планера розширюють спільний компонент у `_design-legacy.scss`, тому не мають окремої палітри чи станів.

Поля стандартних форм профілю й полів планера підключені до `ag-input`. Прибрані локальні дублікати їхніх базових визначень і скидання видимого фокусу. Поверхні `am-card`, `am-panel`, `profile-page-panel` використовують спільні класи через Sass extend. Розміри основних полів і кнопок відповідають загальним правилам. Наявні специфічні контролі редактора, файлів, геометрії полотна й календаря зберігають власну поведінку.

Основні явні кольори оболонки профілю й планера замінені токенами тексту, основної дії, меж, поверхонь і помилок. Кольори користувацьких зон планера походять із даних. Вони не переписуються під UI-палітру й не змінюють збережені зони.

Графік v1.4 має спільну розмітку у DEBUG-каталозі. Поточні графіки категорій і Агромаркету зберігають свою локалізовану розмітку, координати та агрегацію реальних спостережень. Перехід цих сторінок на спільний графік потребує перевірки чинних контрактів даних.

#### Що залишається успадкованим

Сайт містить спеціалізовані стилі щоденників, календаря, полів редактора, файлів і полотна, які не є дублями базової кнопки. Їхні залишкові кольори зафіксовані в `tools/design-system/legacy-colors.json`. Це бюджет успадкованого коду, не додаткова дозволена палітра для нових компонентів. Перевірка дозволяє зменшення, але блокує збільшення кількості таких кольорів.

Не видаляйте імена класів, доки вони є у Django-шаблонах або рядках JS. Не видаляйте всі стилі профілю чи планера одним проходом. Перед наступною міграцією перевіряйте також HTMX-фрагменти, створені JS елементи, мобільні правила та приватні сторінки з авторизацією.

#### Порядок стилів

`base.html` підключає глобальну дизайн-систему після сторінкових ресурсів у head. CSS профілю поки вбудовується в body, тому базові визначення перенесених компонентів вилучені з нього. Нові дублікати в inline CSS заборонені. Не вирішуйте конфлікт додатковими `!important`.

Випуск включає SCSS, зібрані CSS, шаблони, документацію та перевірки разом. Повний перегляд усіх історичних сторінок сайту не слід підміняти перевіркою одного каталогу.

<!-- Source: docs/engineering/design-system/handoff.md -->
### Передача дизайн системи команді

Зафіксована версія 1.4 від 26 листопада 2026 року. Документ об’єднує вже погоджену систему й не додає нових видів компонентів.

#### Що передавати

Передайте файл `exports/AgroMega-Design-System-v1.4.zip`. Усередині `OPEN-FIRST.html` — автономний довідник із живими прикладами, а решта файлів містить вихідний код системи, правила у Markdown, інтеграційний diff і контрольні суми.

Якщо потрібен лише перегляд, достатньо `exports/AgroMega-Design-System-v1.4.html`. Він містить стилі, шрифти, зображення й поведінку прикладів, працює без сайту та інтернету. Його можна відкрити звичайним браузером. Для друку розділи автоматично розгортаються, живі приклади залишаються в HTML.

ZIP містить компоненти, а не повну копію сайту. HTML — знімок версії для читання, а код і документація в репозиторії — джерело наступних змін. Правила форм, доступності й підтримки залишаються в уже наявному обсязі, без нових окремих етапів.

#### Для розробника

1. Отримайте Git-коміт дизайн-системи та перевірте свою гілку й незакомічені зміни.
2. Прочитайте `docs/engineering/design-system/README.md`, потрібний тематичний розділ і `AGENTS.md`.
3. Відкрийте `/design-system/` у запущеному проєкті з DEBUG. Адреса `localhost:8001` є лише прикладом поточного локального середовища, на іншому комп’ютері порт може відрізнятися.
4. Використовуйте `ag-*` і `--ag-*`. Наявні імена сумісності потрібні старим шаблонам і JS. Не копіюйте CSS компонента в нову сторінку.
5. Новий варіант змінює спільний компонент, документацію й приклад в одному коміті.
6. Виконайте перевірки з `quality.md`. Передавайте результати через Git, а не через окремі копії стилів у чатах.

Якщо маєте лише ZIP, спочатку звірте `manifest.json`, базовий коміт і код свого проєкту. `integration.patch` показує зміни інтеграції у базових файлах, а нові файли зберігаються за шляхами репозиторію. Патч описує різницю від базового коміту експорту й не призначений для сліпого застосування поверх іншої версії. Переносіть зміни через рев’ю або отримайте відповідну гілку. Пакет не містить бази даних, налаштувань середовища, приватних користувацьких даних чи облікових даних.

#### Готове повідомлення іншому Codex

```text
Працюй із дизайн-системою AgroMega з репозиторію цього проєкту.
Спочатку прочитай AGENTS.md та docs/engineering/design-system/README.md.
Поточний знімок системи має версію 1.4 від 26.11.2026.
Перед UI-змінами прочитай тематичний розділ і приклад у templates/design_system/index.html.
Використовуй спільні ag-* класи та --ag-* токени. Не створюй окрему палітру чи дублікати кнопок і полів.
Джерела стилів і поведінки — frontend/src/scss/_design-*.scss та frontend/src/js/design-system.js.
Під час інтеграції збережи існуючу поведінку сторінки й незакомічені зміни.
Якщо потрібен новий варіант, онови спільний компонент, документацію й каталог разом.
Перед завершенням виконай перевірки з quality.md та повідом, що саме перевірив.
Якщо отримав лише ZIP, звір його з поточною версією репозиторію перед перенесенням.
```

#### Що зафіксовано

Кольори й токени, типографіка, три види кнопок і стани, поля й пошук, поверхні, таблиці, редакторські класи статей, навігація, іконки, контролі, діалоги, повідомлення, порожні стани, сітка, формати даних, мова інтерфейсу, картки, зображення, графік цін, правила сумісності й інструменти контролю якості.

Базові компоненти профілю та планера інтегровані зі спільною системою. Спеціалізовані історичні стилі залишаються в межах, описаних у `migration.md`. Автоматичний CI pipeline цим пакетом не налаштований.

#### Оновлення переданого файлу

Після погодженої зміни спочатку оновіть джерела й документацію, зберіть статичні ресурси та виконайте перевірки. Після цього запустіть `tools/design-system/export.py` у середовищі проєкту з доступним Django та налаштованим `settings.dev`. Скрипт рендерить поточний каталог, вбудовує локальні ресурси й створює HTML, ZIP і `manifest.json` у `docs/engineering/design-system/exports/`.

```bash
uv run --no-sync python tools/design-system/export.py
```

У Docker використовуйте цю саму команду в контейнері проєкту. Для окремого середовища генерації можна передати вже зрендерений каталог через `--catalogue /path/to/catalogue.html`. Параметр `--output` задає іншу папку результатів.

Номер версії й дату потрібно узгоджено оновити в README, HTML-оболонці, каталозі та константах експорту. Зберігайте джерела й експорт одного випуску в одному Git-коміті. Зміни контрольних сум допомагають відрізнити файли навіть за однакової назви версії.

<!-- Source: docs/engineering/design-system/roadmap.md -->
### Наступні етапи дизайн-системи

#### 1. Погодити базу

Переглянути локальний каталог і затвердити палітру, три види кнопок, типографіку, секції й таблиці. Порівняти з реальними сторінками культури, агромаркету й статті.

Результат — погоджена актуальна версія, від якої обидва розробники роблять наступні зміни.

#### 2. Перевести профіль і планер — базові компоненти перенесені у v1.4

Кнопки, стандартні поля й поверхні профілю та планера використовують спільні компоненти. Основні кольори оболонки замінені токенами. Кольори користувацьких зон і спеціалізовані стилі полотна збережені. Межі міграції описані в migration.md.

#### 3. Навігація та іконки — реалізовано у v1.1

Додані вкладки, хлібні крихти, пагінація, меню акаунта, зразок мобільної навігації й правила Fontello. Приклади є в каталозі, поведінка клавіатури реалізована.

Результат — однакові переходи, активні стани й клавіатурна поведінка.

#### 4. Контролі й зворотний зв’язок — реалізовано у v1.1

Додані checkbox, radio, textarea, вибір файлів, повідомлення, порожні стани, завантаження, підтвердження видалення, dialog і розгортання фільтрів. Правила й інтеграція описані в interactions.md. Наступний крок — міграція робочих сторінок.

Результат — узгоджені стани повного користувацького сценарію.

#### 5. Картки та зображення — реалізовано у v1.3

Додана спільна основа карток сорту, компанії, оголошення й статті, медіаобласті 4:3, 16:9 і 1:1, повний показ логотипів, заглушки й обробка помилок фото. Правила в cards-and-images.md, живі приклади в каталозі. Міграція робочих сторінок виконується окремо.

Результат — спільна структура списків і карток.

#### 6. Графіки та дані — реалізовано у v1.4

Спільний графік денних мінімумів і максимумів має підписані осі, розриви без інтерполяції, таблицю та стани малих вибірок. Використовується в агромаркеті, категоріях і каталозі. Методика в charts.md.

#### 7. Прибрати дублювання старих стилів — базові компоненти впорядковані у v1.4

Прибрані окремі визначення базових кнопок у картоплі, ринку, профілі й планері, стандартних полів профілю й планера та дубльована розмітка графіка. Підтримувані імена сумісності збережені для шаблонів і JS. Спеціалізовані історичні стилі мають контрольований бюджет, див. migration.md.

#### 8. Закріпити контроль якості — інструменти додані у v1.4

Додані source gate із тестами, axe-core у локальному каталозі, перевірка переповнення та інструмент порівняння знімків. Команди й ручні кроки визначені в quality.md. Автоматичний запуск у CI потребує окремого налаштування pipeline.

#### 9. Сітка, формати даних і мова — описано у v1.2

Зафіксовані ширина сторінки, основні композиції, мобільні правила, перенесення тексту, формати цін, дат і одиниць, підписи статусів та словник дій. До каталогу додані приклади.

Документи — layout.md, data-formatting.md і writing.md. Формати на старих робочих сторінках приводяться до цих правил під час їхньої міграції.

<!-- AGROMEGA-DESIGN-SYSTEM:END -->

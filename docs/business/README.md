# Business Docs

Use this folder for product, domain, operations, content, and business-facing documentation.

Keep technical implementation details in `docs/engineering/`.

## Current Topics

- [Спільна дизайн-система](../engineering/design-system/README.md),
  [стан інтеграції та передача команді](../engineering/design-system/ADOPTION.md),
  [обов’язковий шаблон UI-фічі](templates/ui-feature.md).
- [Задачі після рев’ю планера — 17.12.2026](products/planner/review-backlog-2026-12-17.md):
  пріоритети, залежності й критерії приймання; [докази рев’ю](../engineering/reviews/2026-12-16-planner-product-review.md).

- `domains/` - domain-driven notes for the business areas represented by the application.
- [Category pages and widgets](guides/category-pages-and-widgets.md) - an editor
  and agent guide to catalogs, Crop Hubs, Guide Hubs, configuration, visibility,
  marketplace metrics and recovery.

- [Продуктова специфікація планера AgroMega](products/planner/index.html) — погоджена концепція та межі першої версії; [словник сутностей і зв’язків](products/planner/entities.html) — крок 2; [життєвий цикл посадки](products/planner/lifecycle.html) — крок 3; [бізнес-сценарії та критерії приймання](products/planner/scenarios.html) — крок 4; [екрани та навігація](products/planner/screens.html) — крок 5; [доступ, винятки та міграція](products/planner/access-migration.html) — крок 6; [етапи реалізації та передача](products/planner/delivery.html) — крок 7; [доповнення після рев’ю: V1 і наступні ітерації](products/planner/product-growth.html), [шаблони та нагадування](products/planner/agronomic-intelligence.html), [інтеграції й групова робота](products/planner/ecosystem-integration.html) — ревізія 05.12.2026, для перегляду.

  [Рішення реалізації Planner V1](../engineering/decisions/2026-12-15-planner-v1.md).

- [Аграрний атлас AgroMega](products/agricultural-atlas/index.html) — крок 1: концепція відкритої карти вирощування, імпорту й експорту культур; [дані та словник](products/agricultural-atlas/data-model.html) — крок 2; [правила розрахунку](products/agricultural-atlas/calculations.html) — крок 3; [бізнес-сценарії](products/agricultural-atlas/scenarios.html) — крок 4; [екрани та навігація](products/agricultural-atlas/screens.html) — крок 5; [якість і контроль публікації](products/agricultural-atlas/quality.html) — крок 6; [реалізація та передача](products/agricultural-atlas/delivery.html) — крок 7, для перегляду; POL-A01 фіксує постійне сіре позначення Росії зі збереженням статистики.

## Domain Documentation Standard

Each domain note should prefer business language over code language. It should capture:

- Purpose and user value.
- Main actors.
- Core workflows.
- Business rules and invariants.
- Important states and lifecycle transitions.
- Integrations or neighboring domains.
- Open questions.

Domain notes do not need to be perfect before work starts. They should become more accurate every time a feature, bug fix, or investigation teaches us something.

# MG 4K / ARCH LOCK

Status: **READY / PRODUCTION**

CORE **8.8.1 R4** · CLOUD UI **R10.3** · processor **result-persist-r11b**

Production: https://4k-upscaler.kontrakevich.workers.dev/

Repository: https://github.com/mkontrakevich/4K_Upscaler

Ready scope:
- generative 4K enhancement with ARCH LOCK;
- SOURCE ↔ RESULT inspection using the proven local V8.8.1 viewer mechanics;
- SIDE / SPLIT / DIFF / BLINK;
- RESULT persistence and safe download;
- rejected-candidate review;
- source replacement without paid regeneration;
- double-click full-screen SOURCE / RESULT preview;
- editable exact generator prompt shown before launch;
- LOCK buttons rebuild the prompt in sync mode;
- user-created prompt presets can be saved, applied and deleted from the control panel;
- user-created additive LOCK buttons can be built directly from prompt fragments, toggled on/off, edited, overwritten and deleted;
- AI scene analysis inspects each newly loaded SOURCE and proposes only the relevant LOCK controls with conservative HARD/SOFT/FREE defaults;
- the full universal LOCK library remains available behind «Все настройки», but hidden irrelevant controls do not enter FINAL PROMPT unless the operator changes them;
- **Prompt AI Assistant** accepts the operator's natural-language goal, uses current scene analysis + LOCK + ADDITIONS + FINAL PROMPT, and returns precise prompt wording plus recommended LOCK changes;
- architecture quick commands include vertical/horizontal straightening, facade preservation, signage preservation, people, sky, evening light and premium-hotel styling;
- ADDITIONS are merged into the visible FINAL PROMPT, while the parameter LOCK profile remains higher priority on conflicts;
- process diagnostics and regression protection;
- **in-site debugger** classifies provider/network/pipeline failures, shows sanitized job state + pipeline excerpt, and exports a secret-free JSON diagnostic bundle;

Project state: **core product done / production ready**.

Commercial extension:
- account and credit UI is implemented in R9.8;
- RU billing gateway + PostgreSQL ledger are included;
- 2-credit trial, credit reservation/settlement and CloudPayments checkout/webhook foundation are implemented;
- current workers.dev production keeps billing safely OFF until the RU-hosted billing gateway, merchant account and fiscalization are configured.

## Production release and rollback policy

- Publish each tested implementation to production immediately after merging; do not wait for a separate publication instruction. Verify the live Worker and processor using the production smoke test; distinguish deployment from visual acceptance.
- Before deployment, record the active Cloudflare deployment/version IDs and retain the new Git commit SHA. The production workflow archives before/after records for 90 days. Never overwrite or delete the previous version to force a rollout.
- For a Worker-only regression, restore the previous verified version in Cloudflare Deployments. For a change involving the Python processor/container, restore the known-good Git revision by reverting the affected commits and redeploying both Worker and Container; a Worker-only rollback is not evidence that the container reverted. Do not roll back or delete R2 data, job history or paid donor assets.
- Report the live version, deployment verification and rollback target with each release. Do not claim completion until checked. If the deployment fails, diagnose and restore a compatible verified version rather than leave a broken service active.

First recorded rollback anchor for Resolution Lock (PR #100): Cloudflare Worker version `603318cc-60fd-49d9-b133-017bffd41f99`, deployment `59f05279-2730-4fa7-b11b-cabb9791c0b3`, previous functional source change `f13edddb7697a8a779b51b2914061ff3483f17be` (PR #99). Full-stack rollback should use the corresponding verified source and rebuild, not simply a Worker version switch.

## MARINS UX standard — понятность без инструкции

Обязательный принцип: интерфейс должен быть понятен даже ребёнку. Пользователь в каждый момент понимает, что происходит, завершилось ли действие и что делать дальше.

- Один главный призыв к действию на текущем этапе. Не дублировать кнопки, не показывать недоступные будущие действия без необходимости.
- Обычный русский язык, понятные названия этапов и короткие подсказки; бренды сохраняются. Технические коды, хеши, служебные ID и журналы — в диагностике.
- Выбранный локальный файл, передача, подтверждённое сервером сохранение и готовность к обработке — разные состояния. Не показывать успешную загрузку по локальному превью.
- Индикатор реального прогресса либо неопределённый индикатор, если процент неизвестен. Не имитировать прогресс.
- Ошибка должна быть видна в основном рабочем контуре, объяснять причину и следующий безопасный шаг. Не обходить лимиты, не повторять платные запросы автоматически.
- Новая фотография означает новую активную задачу; архив предыдущих задач сохраняется. Проверять мобильную версию, понятность переходов и доступность управления.
- Приёмка UX: новый пользователь выполняет сценарий без внешней инструкции; проверяются успешная загрузка, отказ сервера, повтор и отсутствие ложной готовности.

# Тоны: как реализованы

Матрица «профиль × тон» с текстами владельца (что делает тон с отчётом, когда выбирать) — в
[USAGE.md](USAGE.md), раздел 3. Здесь — только как тон попадает в прогон.

## Где живёт тон

| Что | Где | Куда уходит |
|---|---|---|
| `recommended_tone` профиля | `telegram_bot/app/domain/profiles/<profile>.yaml` | Конфигуратор: ★ и выбор по умолчанию при смене профиля; тон, выбранный вручную, сохраняется |
| `tones.<Tone>.hint_ru`, `when_ru` | там же | Только интерфейс бота (подсказка под кнопками) |
| `tones.<Tone>.search_directive` (английский) | там же | `subquery_guidance` = `base_subquery_guidance` + директива тона → `headers` → патчи 4–5 → system-сообщение при генерации подзапросов |
| `tones.<Tone>.report_directive_en` | там же | `report_instructions` = требования профиля → директива тона → общие правила `build_universal_rules(tone)` → `headers` → патч 7a → конец промпта отчёта |
| Поле `tone` в payload ядра | `models.py:to_gptr_payload` | upstream `Tone` → фраза «Write the report in a … tone» в промпте |

Допустимые тоны: `Objective`, `Critical`, `Explanatory`, `Analytical` (`VALID_TONES`). Рекомендуемые:
Systems → Analytical, Hardware → Objective, Local AI → Explanatory, Due Diligence → Critical, General → Analytical.

## Динамические общие правила (`build_universal_rules`)

- **Objective:** правило «без ложного баланса» заменяется на «строгая спецификация без оценок».
- **Explanatory:** «без тривиальных определений» смягчается — пошаговое объяснение механизма разрешено.
- Для всех: формулы LaTeX в `.md` разрешены; язык — английский; запрет на проектирование топологий.

## Оговорки к реализации (решение владельца, 2026-10-08)

- Hardware / Objective: hex-значения регистров — только со ссылкой на даташит или reference manual; иначе
  `Not stated in the collected sources`; формулы выводить, а не цитировать по памяти.
- Local AI / Analytical: «график» → таблица «длина контекста → VRAM / tok/s» плюс формула.
- Due Diligence / Analytical: цены — с датой, валютой и источником; итог TCO — диапазоном.

## Тесты

`telegram_bot/tests/test_profiles.py`: все 5 профилей × 4 тона собираются без пропусков и противоречий
(`test_all_combinations_build_without_gaps_or_contradictions`), директивы тонов различаются внутри профиля,
рекомендуемые тоны совпадают с таблицей выше.

Запланированные изменения текстов директив (противоречия, сжатие, примеры-затравки) — `plans/02-wave-1-prompts.md`.

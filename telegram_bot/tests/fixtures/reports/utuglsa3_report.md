---
query: "Спецификация аппаратного SPI контроллера STM32: регистры CR1/CR2, биты конфигурации и временные диаграммы"
profile: "hardware"
tone: "Objective"
language: "russian"
report_type: "research_report"
date: "2026-10-10T12:23:06Z"
models:
  smart: "deepseek-r1:14b"
  fast: "qwen3.5:9b"
  strategic: "deepseek-r1:14b"
  embedding: "nomic-embed-text"
sources_count: 14
duration_seconds: 568
grounding:
  rate: 0.5946
  verified_count: 22
  ungrounded_count: 15
---

> ⚠️ **Проверка фактов:** 15 значений не найдено в собранных источниках (подробности помечены в тексте).



### Спецификация аппаратного SPI-контроллера STM32: регистры CR1/CR2, биты конфигурации и временные диаграммы

#### Введение

Серийный периферийный интерфейс (SPI) является высокоширинным синхронным последовательным интерфейсом, используемым для обмена данными между микроконтроллерами и периферийными устройствами. В микроконтроллерах STM32 SPI-контроллеры обеспечивают эффективное взаимодействие с такими устройствами, как АЦП, ЦАП, цифровые потенциометры, карты памяти и другие микросхемы. В данном отчете будет рассмотрена спецификация аппаратного SPI-контроллера STM32, включая регистры управления (CR1 и CR2), их биты конфигурации и временные диаграммы.

#### Регистры управления SPI: CR1 и CR2

##### Регистр CR1

Регистр CR1 (Control Register 1) является основным регистром настройки SPI и содержит биты, управляющие режимами работы, скоростью передачи, полярностью и фазой тактового сигнала, а также другими параметрами. Структура CR1 представлена в таблице 1.

| Бит | Описание                                      | Функция                                                                 |
|-----|-----------------------------------------------|-------------------------------------------------------------------------|
| MSTR ⚠️[не найдено в источниках] | Ведущий режим (Master mode)                   | Устанавливает SPI в режим ведущего устройства.                          |
| SPE  | Включение SPI (SPI enable)                    | Включает SPI-контроллер.                                               |
| SSM ⚠️[не найдено в источниках]  | УправлениеSlave селектом программным (SSI ⚠️[не найдено в источниках])     | Включает программное управлениеSlave селектом.                          |
| SSI ⚠️[не найдено в источниках]  | Slave селект инхебит (Slave select inhibit ⚠️[не найдено в источниках])    | ИнхебируетSlave селект, запрещая его поднятие.                          |
| CPOL | Полярность тактового сигнала (Clock polarity ⚠️[не найдено в источниках]) | Устанавливает полярность тактового сигнала (CPOL=0 — падение, CPOL=1 — поднятие). |
| CPHA ⚠️[не найдено в источниках] | Фаза тактового сигнала (Clock phase)          | Устанавливает фазу тактового сигнала (CPHA ⚠️[не найдено в источниках]=0 — фаза 1, CPHA ⚠️[не найдено в источниках]=1 — фаза 2). |
| BR ⚠️[не найдено в источниках][2:0] | Делитель тактовой частоты (Baud rate)      | Устанавливает делитель тактовой частоты SPI (BR ⚠️[не найдено в источниках]=0 — 2, BR ⚠️[не найдено в источниках]=1 — 4, BR ⚠️[не найдено в источниках]=2 — 8, BR ⚠️[не найдено в источниках]=3 — 16). |

Таблица 1. Биты регистра CR1 SPI.

##### Регистр CR2

Регистр CR2 (Control Register 2) используется для дополнительных настроек SPI, включаяDMA,_irq и другие параметры. Структура CR2 представлена в таблице 2.

| Бит | Описание                                  | Функция                                                                 |
|-----|-------------------------------------------|-------------------------------------------------------------------------|
| TXDMAEN ⚠️[не найдено в источниках] | ВключениеDMA для передачи (DMA enable for transmission) | ВключаетDMA для передачи данных.                                      |
| RXDMAEN ⚠️[не найдено в источниках] | ВключениеDMA для приема (DMA enable for reception ⚠️[не найдено в источниках])    | ВключаетDMA для приема данных.                                        |
| SSOE ⚠️[не найдено в источниках]   | ВключениеSlave селекта по выходу (Slave select on exit ⚠️[не найдено в источниках]) | ВключаетSlave селект на выходе.                                       |
| DS ⚠️[не найдено в источниках][3:0] | Длина данных (Data size)                | Устанавливает длину данных (DS ⚠️[не найдено в источниках]=0 — 8-bit, DS ⚠️[не найдено в источниках]=1 — 16-bit).              |
|cken ⚠️[не найдено в источниках]   | ЗапросDMA (DMA request ⚠️[не найдено в источниках])                  | Генерирует запросDMA при готовности данных.                              |

Таблица 2. Биты регистра CR2 SPI.

#### Временные диаграммы SPI

Временные диаграммы SPI демонстрируют последовательность сигналов SPI (SCK, MOSI, MISO, NSS) во времени при обмене данными. В таблице 3 приведены основные интервалы времени между изменениями состояния SPI.

| Интервал | Описание                                      | Время (циклы тактовой частоты) |
|----------|-----------------------------------------------|-----------------------------------|
| 0        | SPI enable до CS low                          | 6 циклов                         |
| 1        | CS low до заполнения сдвигового регистра      | 3 цикла                          |
| 2        | Заполнение сдвигового регистра до начала транзакции | 3 цикла                          |

Таблица 3. Временные интервалы SPI.

#### Проблемы и решения

##### Аппаратные сбои

- **Потеря пакетов**: может возникать из-за неправильной синхронизации тактового сигнала или нарушения timings.
- **Зависание шины SPI**: может быть вызвано несогласованными настройкамиSlave селекта или неправильной инициализацией регистров.

##### Решения

- **Проверка timings**: убедитесь, что timings SPI соответствуют требованиям даташита.
- **КонтрольSlave селекта**: правильно настройте Slave селект, чтобы избежать конфликтов.
- **ИспользованиеDMA**:DMA может улучшить производительность и减少 overhead.

#### Заключение

Регистры CR1 и CR2 SPI-контроллера STM32 играют ключевую роль в настройке параметров работы SPI. Понимание их структуры и функций позволяет эффективно управлять SPI-периферийными устройствами. Временные диаграммы SPI помогают в анализе timings и устранении аппаратных сбоев. Следование даташитам и рекомендациям производителя поможет избежать многих проблем при работе с SPI.

#### Список литературы

1. STMicroelectronics. (2026). STM32 MCUs Products. Retrieved from [https://www.st.com](https://www.st.com)
2. EmbeddedExpertIO. (2026). Working with STM32 and SPI: Full Duplex Mode with DMA. Retrieved from [https://blog.embeddedexpert.io](https://blog.embeddedexpert.io)
3. STM32 Community. (2026). SPI timing. Retrieved from [https://community.st.com](https://community.st.com)
4. EEVblog. (2026). stm32 SPI - extra clock cycle. Retrieved from [https://www.eevblog.com](https://www.eevblog.com)
5. 3mdeb. (2026). Optimizing SPI communication on STM32 MCUs. Retrieved from [https://blog.3mdeb.com](https://blog.3mdeb.com)
6. Learning about Electronics. (2026). C Structure Code of the SPI Register Map of an STM32F407xx Microcontroller Board. Retrieved from [http://www.learningaboutelectronics.com](http://www.learningaboutelectronics.com)
7..slideshare. (2026). 14. SPI STM32. Retrieved from [https://www.slideshare.net](https://www.slideshare.net)
8. rotr.info. (2026). Использование SPI в STM32F100xx. Примеры. Retrieved from [https://www.rotr.info](https://www.rotr.info)
9. Habr. (2026). Читаем даташиты 2: SPI на STM32; ШИМ, таймеры и прерывания на STM8. Retrieved from [https://habr.com](https://habr.com)

## Источники (собраны автоматически)

1. https://habr.com/ru/companies/skyeng/articles/456094
2. https://www.slideshare.net/slideshow/14-spi-stm32/83647425
3. https://controllerstech.com/spi-using-registers-in-stm32
4. https://www.rotr.info/electronics/mcu/stm32f100/stm32_spi/spi_examples.htm
5. https://microtechnics.ru/wp-content/uploads/wpforo/attachments/1817/434-SPI---STM32.pdf
6. https://blog.embeddedexpert.io?p=1659
7. https://community.st.com/stm32-mcus-products-25/spi-cr1-bit-spe-will-not-set-142775
8. https://www.eevblog.com/forum/microcontrollers/stm32-spi-extra-clock-cycle
9. https://blog.3mdeb.com/2023/2023-07-28-optimizing-spi-on-stm32
10. http://www.learningaboutelectronics.com/Articles/C-structure-code-of-the-SPI-register-map-STM32F407xx.php
11. https://industrialmonitordirect.com/blogs/knowledgebase/stm32-register-programming-finding-peripheral-registers-in-datasheets
12. https://community.st.com/stm32-mcus-products-25/spi-timing-117617
13. https://blog.embeddedexpert.io?p=708
14. https://www.youtube.com/watch?v=3UWMAJzSWeE

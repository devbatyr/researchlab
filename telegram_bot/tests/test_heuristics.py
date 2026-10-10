from app.domain.heuristics import (
    MULTI_TOPIC_WARNING,
    SYSTEM_DESIGN_WARNING,
    check_multi_topic,
    check_system_design,
)


def test_system_design_triggers():
    # Run 10-07/12-37 style topics
    assert check_system_design("Проведи ресерч архитектуры высоконагруженного шлюза приема и индексации логов с топологией и разбей на слои") == SYSTEM_DESIGN_WARNING
    assert check_system_design("Спроектируй систему распределенного хранения") == SYSTEM_DESIGN_WARNING
    assert check_system_design("Построй C4 диаграмму взаимодействий микросервисов") == SYSTEM_DESIGN_WARNING
    assert check_system_design("Design a system for real-time video streaming") == SYSTEM_DESIGN_WARNING
    assert check_system_design("Определи архитектурную топологию кластера") == SYSTEM_DESIGN_WARNING
    assert check_system_design("Построй матрицу взаимодействий узлов") == SYSTEM_DESIGN_WARNING


def test_system_design_does_not_trigger_on_canonical_topics():
    # Must NOT trigger on architecture of single components / empirical topics
    assert check_system_design("Механизмы zero-copy передачи данных в ядре Linux: splice, vmsplice, io_uring") is None
    assert check_system_design("Архитектура DeepSeek-V3 vs LLaMA 3.1: сравнение Multi-head Latent Attention (MLA) и RoPE") is None
    assert check_system_design("Спецификация и физический уровень приемопередатчика TI CC1101") is None
    assert check_system_design("Технический аудит 3D-принтеров Bambu Lab X1C vs Voron 2.4: кинематика CoreXY, экструдер и хотэнд") is None
    assert check_system_design("Сравнение производительности брокеров MQTT на Rust: rumqttd vs mosquitto") is None
    assert check_system_design("Архитектура кольцевого буфера DPDK rte_ring: lock-free алгоритмы") is None


def test_multi_topic_triggers():
    assert check_multi_topic("Спецификация SPI контроллера. Альтернативный вариант, если ближе I2C...") == MULTI_TOPIC_WARNING
    assert check_multi_topic("Сравни производительность Redis и Memcached, или же рассмотри Tarantool") == MULTI_TOPIC_WARNING
    assert check_multi_topic("Исследуй вариант 1: eBPF map, вариант 2: shared memory") == MULTI_TOPIC_WARNING
    assert check_multi_topic("Как работает механизм квантования GGUF? Какие архитектурные отличия у MLA в DeepSeek?") == MULTI_TOPIC_WARNING
    assert check_multi_topic("Research NVMe over Fabrics or alternatively RDMA RoCEv2") == MULTI_TOPIC_WARNING


def test_multi_topic_does_not_trigger_on_single_topic():
    assert check_multi_topic("Механизмы zero-copy передачи данных в ядре Linux: splice, vmsplice, io_uring") is None
    assert check_multi_topic("Спецификация аппаратного SPI контроллера STM32: регистры и лимиты частоты") is None
    assert check_multi_topic("Архитектура DeepSeek-V3 vs LLaMA 3.1: сравнение MLA и RoPE") is None


def test_p28_single_question_with_elaboration_does_not_trigger():
    # Table example: single question with follow-up clarification must NOT trigger warning
    query = "Как работает rte_ring в DPDK? Объясни подробно на уровне cache line"
    assert check_multi_topic(query) is None


def test_p28_multiple_actual_questions_trigger():
    query = "Как работает rte_ring в DPDK? Какова структура mempool в DPDK?"
    assert check_multi_topic(query) == MULTI_TOPIC_WARNING


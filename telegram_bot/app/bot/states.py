from aiogram.fsm.state import State, StatesGroup


class ResearchFlow(StatesGroup):
    configuring = State()
    running = State()

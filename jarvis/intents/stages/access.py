"""Стадия pipeline: гостевой режим отклоняет личные команды до обработчиков.

Первый слой защиты от утечек: профиль, история, память, факты, цели,
задачи, таймеры, голос, персона, конфиг, буфер и журналы в гостевом режиме
отклоняются одной и той же фразой, не доходя до быстрых правил и LLM.

Второй слой — в `stages/fast.py`: ответы личных быстрых правил закрываются,
даже если формулировка команды не попала в темы.
"""

import logging

from jarvis import access
from jarvis.intents.stages.base import Stage

log = logging.getLogger("jarvis.intents")


class AccessStage(Stage):
    name = "access"

    def handle(self, ctx):
        h = ctx.handler
        if not access.is_guest(getattr(h, "config", None)):
            return None
        if access.guest_blocks_command(ctx.cmd):
            log.info("access: команда отклонена гостевым режимом")
            return access.REFUSAL_GUEST
        return None

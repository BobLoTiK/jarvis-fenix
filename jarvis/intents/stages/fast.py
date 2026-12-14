"""Вызов реестра быстрых обработчиков.

Реестр собирается один раз в `IntentHandler.__init__` через
`fast.build_registry(handler)`. Порядок = приоритет.

Исключение в обработчике — логируется, не роняет команду.
"""

import logging

from jarvis.intents.stages.base import Stage

log = logging.getLogger("jarvis.intents")


class FastHandlersStage(Stage):
    name = "fast"

    def handle(self, ctx):
        for name, fn in ctx.handler._fast_handlers_cache:
            try:
                reply = fn(ctx.cmd)
            except Exception:
                log.exception("Обработчик %s упал на %r", name, ctx.cmd)
                continue
            if reply:
                # Второй слой гостевого режима: ответы личных правил
                # закрываются, даже если тема команды не распознана.
                from jarvis import access
                if access.is_guest(getattr(ctx.handler, "config", None)) \
                        and access.fast_blocked(name):
                    log.info("access: ответ правила %r закрыт в гостевом режиме", name)
                    return access.REFUSAL_GUEST
                log.debug("Команда %r обработана: %s", ctx.cmd, name)
                return reply
        return None
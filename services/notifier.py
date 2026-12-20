"""One short message to the operator, whatever carries it.

Callers know one function, ``notify``, and never a channel. A channel is a class
with ``send`` and a line in ``NOTIFIERS``: adding one changes neither the callers
nor the other channels. Nothing here is a transport; each channel hands the text
to the service that already sends the platform's alerts.
"""

from enum import StrEnum
from typing import Protocol

from utils.logging import get_logger

logger = get_logger(__name__)


class Channel(StrEnum):
    WHATSAPP = "whatsapp"


class NotSent(RuntimeError):
    """The message did not go out. Carries why, in words for a trader."""


class Notifier(Protocol):
    def send(self, text: str) -> None:
        """Deliver ``text`` to the operator, or raise NotSent."""


class WhatsAppNotifier:
    """The paired device's own chat, or the one /update-here named."""

    def send(self, text: str) -> None:
        # On use: the bot service loads the pairing store, which a caller that
        # never notifies has no need of.
        from services.whatsapp_bot_service import whatsapp_bot_service

        if not whatsapp_bot_service.is_ready():
            raise NotSent(
                whatsapp_bot_service.unavailable_reason()
                or "WhatsApp is not paired or not connected. Pair it on the /whatsapp page."
            )
        report = whatsapp_bot_service.send_sync(text=text)
        if not report["sent"]:
            failed = report["failed"]
            raise NotSent((failed and failed[0].get("error")) or "WhatsApp did not deliver it.")


NOTIFIERS: dict[Channel, Notifier] = {Channel.WHATSAPP: WhatsAppNotifier()}

#: Where the operator is told. WhatsApp only, by the operator's rule: Telegram is
#: not a fallback, so a message that did not go out is reported as not sent.
OPERATOR_CHANNEL = Channel.WHATSAPP


def notify(text: str) -> dict:
    """Tell the operator. Never raises: what was done stands whether or not they were told.

    Returns:
        ``{"sent": True, "channel": ...}``, or ``{"sent": False, "channel": ...,
        "reason": ...}`` for the caller to pass on.
    """
    answer = {"sent": False, "channel": OPERATOR_CHANNEL.value}
    try:
        NOTIFIERS[OPERATOR_CHANNEL].send(text)
    except NotSent as e:
        logger.warning("Operator not notified over %s: %s", OPERATOR_CHANNEL, e)
        return {**answer, "reason": str(e)}
    except Exception:
        logger.exception("Operator not notified over %s", OPERATOR_CHANNEL)
        return {
            **answer,
            "reason": "The message could not be sent. The server log has the details.",
        }
    return {**answer, "sent": True}

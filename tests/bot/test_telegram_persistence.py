import pytest


pytestmark = pytest.mark.django_db(transaction=True)


async def test_django_persistence_round_trips_and_deletes_conversation():
    from nomina.bot.persistence import DjangoTelegramPersistence
    from nomina.core.models import TelegramConversationState

    first = DjangoTelegramPersistence()
    conversation_key = (12345, 67890)

    await first.update_conversation("entry_wizard", conversation_key, 2)

    assert (
        await TelegramConversationState.objects.filter(
            handler_name="entry_wizard",
            conversation_key=[12345, 67890],
        ).acount()
        == 1
    )

    second = DjangoTelegramPersistence()

    assert await second.get_conversations("entry_wizard") == {conversation_key: 2}
    await second.update_conversation("entry_wizard", conversation_key, None)
    assert await DjangoTelegramPersistence().get_conversations("entry_wizard") == {}


async def test_django_persistence_round_trips_and_drops_user_data():
    from nomina.bot.persistence import DjangoTelegramPersistence

    persistence = DjangoTelegramPersistence()

    await persistence.update_user_data(
        777,
        {"entry_wizard": {"fecha": "2099-05-06", "total_pedidos": 21}},
    )

    reloaded = DjangoTelegramPersistence()
    assert await reloaded.get_user_data() == {
        777: {"entry_wizard": {"fecha": "2099-05-06", "total_pedidos": 21}}
    }

    await reloaded.drop_user_data(777)

    assert await DjangoTelegramPersistence().get_user_data() == {}

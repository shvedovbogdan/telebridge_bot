from telethon import TelegramClient
from config import API_ID, API_HASH, PHONE_NUMBER


class TelethonClient:
    def __init__(self):
        self.client = TelegramClient("user_session", API_ID, API_HASH)

    async def start(self):
        await self.client.start(phone=PHONE_NUMBER)
        print("✅ Telethon авторизовано")

    def get_client(self):
        return self.client

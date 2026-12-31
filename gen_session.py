"""Run this ONCE on your own computer to create the TG_SESSION value for Render.

    pip install telethon
    python gen_session.py

It asks for API_ID, API_HASH, your phone number and the login code, then prints a
session string. Put that string into the TG_SESSION environment variable on Render.
Treat it like a password: anyone with it can log in as you.
"""
import os
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

api_id = int(os.environ.get('API_ID') or input('API_ID: '))
api_hash = os.environ.get('API_HASH') or input('API_HASH: ')
with TelegramClient(StringSession(), api_id, api_hash) as client:
    print('\nTG_SESSION=' + client.session.save())

import os
import asyncio
from collections import defaultdict, deque

import discord
import aiohttp
from dotenv import load_dotenv

load_dotenv()

# Configuration
TOKEN = os.getenv("DISCORD_TOKEN", "")
PROXY_URL = os.getenv("PROXY_URL", "")
PROXY_TOKEN = os.getenv("PROXY_TOKEN", "")

ALLOWED = {
    int(x.strip())
    for x in os.getenv("ALLOWED_USERS", "").split(",")
    if x.strip()
}

if not all([TOKEN, PROXY_URL, PROXY_TOKEN, ALLOWED]):
    raise SystemExit("Missing required .env configuration.")

# Discord configuration
intents = discord.Intents.default()
intents.dm_messages = True

client = discord.Client(
    intents=intents,
    allowed_mentions=discord.AllowedMentions.none()
)

# Separate conversation history for each user
history = defaultdict(lambda: deque(maxlen=30))
locks = defaultdict(asyncio.Lock)


async def get_proxy_response(message, context):
    headers = {
        "Authorization": f"Bearer {PROXY_TOKEN}"
    }

    payload = {
        "message": message,
        "history": [
            {"role": role, "content": content}
            for role, content in context
        ]
    }

    timeout = aiohttp.ClientTimeout(total=45)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            PROXY_URL,
            headers=headers,
            json=payload
        ) as response:

            response.raise_for_status()
            data = await response.json()

            reply = data.get("reply", "")
            reaction = data.get("reaction")

            if not isinstance(reply, str):
                raise ValueError("Invalid proxy response")

            return reply, reaction


@client.event
async def on_ready():
    print(f"Juno is online as {client.user}", flush=True)
    print(f"Authorized accounts: {len(ALLOWED)}", flush=True)


@client.event
async def on_message(message):

    # Ignore bots, server messages and unauthorized users
    if (
        message.author.bot
        or message.guild is not None
        or message.author.id not in ALLOWED
    ):
        return

    uid = message.author.id

    async with locks[uid]:

        text = message.content.strip()

        # Clear conversation history
        if text.casefold() == "!reset":
            history[uid].clear()
            await message.channel.send(
                "Conversation context cleared."
            )
            return

        if not text:
            await message.channel.send(
                "I currently support text messages only."
            )
            return

        text = text[:4000]

        try:
            async with message.channel.typing():

                reply, reaction = await get_proxy_response(
                    text,
                    list(history[uid])
                )

            # Add an optional emoji reaction
            if isinstance(reaction, str) and reaction:
                try:
                    await message.add_reaction(reaction)
                except (discord.HTTPException, TypeError):
                    pass

            # Save successful conversation turns
            history[uid].append(("user", text))

            if reply.strip():
                history[uid].append(("assistant", reply))

                # Respect Discord's message length limit
                for start in range(0, len(reply), 1900):
                    await message.channel.send(
                        reply[start:start + 1900]
                    )

        except asyncio.TimeoutError:
            await message.channel.send(
                "The request timed out. Try again shortly."
            )

        except aiohttp.ClientResponseError as error:
            print(f"Proxy HTTP error: {error.status}")

            if error.status == 429:
                await message.channel.send(
                    "Too many requests. Try again shortly."
                )
            else:
                await message.channel.send(
                    "My backend is temporarily unavailable."
                )

        except Exception as error:
            print(f"Error: {type(error).__name__}")

            await message.channel.send(
                "Something went wrong. Try again shortly."
            )


client.run(TOKEN, reconnect=True)

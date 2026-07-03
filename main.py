import asyncio
import os
import discord
from discord.ext import commands
from dotenv import load_dotenv

# 1. Load the hidden variables from your .env file
load_dotenv()

intents = discord.Intents.all()
client = commands.Bot(command_prefix='E.', intents=intents)

async def main():
  async with client:
    await client.load_extension('music')
    
    # 2. Grab the token safely from the environment
    token = os.getenv('DISCORD_TOKEN')
    
    # 3. Start the bot using the safe token variable
    await client.start(token)
    print("done")

asyncio.run(main())

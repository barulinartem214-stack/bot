import discord
from discord.ext import commands, tasks
import aiosqlite
import datetime

import os
TOKEN = os.getenv("TOKEN")
TICKET_CATEGORY_ID = 1476247783768981534
LOG_CHANNEL_ID = 1476248760764993567
MOD_ROLE_ID = 1475102844108538004

intents = discord.Intents.all()
bot = commands.Bot(command_prefix="!", intents=intents)


# ================= ВРЕМЯ =================

def now():
    return int(datetime.datetime.now(datetime.UTC).timestamp())


def format_time(seconds):
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h}ч {m}м {s}с"


def format_cd(last_time):
    remaining = 14400 - (now() - last_time)
    if remaining <= 0:
        return "Готово"
    return format_time(remaining)


# ================= БАЗА =================

async def init_db():
    async with aiosqlite.connect("database.db") as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            voice_time INTEGER DEFAULT 0,
            points INTEGER DEFAULT 0,
            last_task1 INTEGER DEFAULT 0,
            last_task2 INTEGER DEFAULT 0,
            join_time INTEGER DEFAULT 0
        )
        """)
        await db.commit()


# ================= VOICE TRACKING =================

@bot.event
async def on_voice_state_update(member, before, after):
    async with aiosqlite.connect("database.db") as db:

        await db.execute("INSERT OR IGNORE INTO users(user_id) VALUES(?)", (member.id,))
        await db.commit()

        if after.channel and not before.channel:
            await db.execute("UPDATE users SET join_time=? WHERE user_id=?",
                             (now(), member.id))
            await db.commit()

        if before.channel and not after.channel:
            cursor = await db.execute(
                "SELECT join_time, voice_time FROM users WHERE user_id=?",
                (member.id,))
            data = await cursor.fetchone()

            if data and data[0]:
                total = data[1] + (now() - data[0])
                await db.execute(
                    "UPDATE users SET voice_time=?, join_time=0 WHERE user_id=?",
                    (total, member.id))
                await db.commit()


@tasks.loop(seconds=1)
async def update_voice():
    async with aiosqlite.connect("database.db") as db:
        cursor = await db.execute(
            "SELECT user_id, voice_time FROM users WHERE join_time != 0")
        users = await cursor.fetchall()

        for user in users:
            await db.execute(
                "UPDATE users SET voice_time=? WHERE user_id=?",
                (user[1] + 1, user[0]))

        await db.commit()


# ================= EMBED =================

async def generate_voice_embed(user_id):
    async with aiosqlite.connect("database.db") as db:
        cursor = await db.execute(
            "SELECT voice_time, last_task1, last_task2 FROM users WHERE user_id=?",
            (user_id,))
        data = await cursor.fetchone()

    if not data:
        data = (0, 0, 0)

    voice_time, t1, t2 = data

    embed = discord.Embed(
        title="🎙 Статистика войса",
        color=discord.Color.green()
    )

    embed.add_field(name="⏱ Время", value=format_time(voice_time), inline=False)
    embed.add_field(name="📌 КД 1ч", value=format_cd(t1), inline=True)
    embed.add_field(name="📌 КД 1ч30м", value=format_cd(t2), inline=True)

    return embed


# ================= ЗАДАНИЯ =================

async def handle_task(interaction, required_time, column):

    if not interaction.user.voice or not interaction.user.voice.channel:
        return await interaction.response.send_message(
            "❌ Ты должен быть в войсе!",
            ephemeral=True)

    async with aiosqlite.connect("database.db") as db:

        await db.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
            (interaction.user.id,))
        await db.commit()

        cursor = await db.execute(
            f"SELECT voice_time, {column} FROM users WHERE user_id=?",
            (interaction.user.id,))
        data = await cursor.fetchone()

        voice_time = data[0] or 0
        last_time = data[1] or 0

        if now() - last_time < 14400:
            return await interaction.response.send_message(
                f"⏳ КД: {format_cd(last_time)}",
                ephemeral=True)

        if voice_time < required_time:
            return await interaction.response.send_message(
                "❌ Недостаточно времени!",
                ephemeral=True)

        # 🔥 СБРОС ВРЕМЕНИ
        await db.execute(f"""
            UPDATE users 
            SET points = points + 20,
                {column} = ?,
                voice_time = 0
            WHERE user_id = ?
        """, (now(), interaction.user.id))

        await db.commit()

        await interaction.response.send_message(
            "✅ Награда получена! Время сброшено.",
            ephemeral=True)


# ================= VIEW =================

class VoiceView(discord.ui.View):
    def __init__(self, user_id):
        super().__init__(timeout=None)
        self.user_id = user_id

    @discord.ui.button(label="1 час — 20 поинтов", style=discord.ButtonStyle.green)
    async def task1(self, interaction: discord.Interaction, button: discord.ui.Button):
        await handle_task(interaction, 3600, "last_task1")

    @discord.ui.button(label="1ч30м — 20 поинтов", style=discord.ButtonStyle.blurple)
    async def task2(self, interaction: discord.Interaction, button: discord.ui.Button):
        await handle_task(interaction, 5400, "last_task2")

    @discord.ui.button(label="🔄 Обновить", style=discord.ButtonStyle.grey)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = await generate_voice_embed(interaction.user.id)
        await interaction.response.edit_message(
            embed=embed,
            view=VoiceView(interaction.user.id))


# ================= КОМАНДЫ =================

@bot.tree.command(name="войс")
async def voice(interaction: discord.Interaction):
    embed = await generate_voice_embed(interaction.user.id)
    await interaction.response.send_message(
        embed=embed,
        view=VoiceView(interaction.user.id))


@bot.tree.command(name="поинты")
async def points(interaction: discord.Interaction):
    async with aiosqlite.connect("database.db") as db:
        cursor = await db.execute(
            "SELECT points FROM users WHERE user_id=?",
            (interaction.user.id,))
        data = await cursor.fetchone()

    pts = data[0] if data else 0

    embed = discord.Embed(
        title="💎 Твои поинты",
        description=f"У тебя **{pts}** поинтов",
        color=discord.Color.gold()
    )

    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="топ")
async def top(interaction: discord.Interaction):

    async with aiosqlite.connect("database.db") as db:
        cursor = await db.execute(
            "SELECT user_id, voice_time FROM users ORDER BY voice_time DESC LIMIT 10")
        data = await cursor.fetchall()

    embed = discord.Embed(
        title="🏆 Топ по войсу",
        color=discord.Color.purple()
    )

    position = 1
    for user_id, time_spent in data:
        member = interaction.guild.get_member(user_id)
        if member:
            embed.add_field(
                name=f"#{position} {member.display_name}",
                value=format_time(time_spent),
                inline=False)
            position += 1

    await interaction.response.send_message(embed=embed)


# ================= МАГАЗИН =================

class CloseTicket(discord.ui.View):
    @discord.ui.button(label="Закрыть тикет", style=discord.ButtonStyle.red)
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        mod_role = interaction.guild.get_role(MOD_ROLE_ID)
        if mod_role not in interaction.user.roles:
            return await interaction.response.send_message(
                "❌ Только модератор!",
                ephemeral=True)
        await interaction.channel.delete()


class ShopView(discord.ui.View):
    @discord.ui.button(label="40 поинтов — 1500 EXP", style=discord.ButtonStyle.green)
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button):

        async with aiosqlite.connect("database.db") as db:
            cursor = await db.execute(
                "SELECT points FROM users WHERE user_id=?",
                (interaction.user.id,))
            data = await cursor.fetchone()

            if not data or data[0] < 40:
                return await interaction.response.send_message(
                    "❌ Недостаточно поинтов",
                    ephemeral=True)

            await db.execute(
                "UPDATE users SET points=points-40 WHERE user_id=?",
                (interaction.user.id,))
            await db.commit()

        guild = interaction.guild
        category = guild.get_channel(TICKET_CATEGORY_ID)
        mod_role = guild.get_role(MOD_ROLE_ID)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True),
            mod_role: discord.PermissionOverwrite(view_channel=True)
        }

        channel = await guild.create_text_channel(
            name=f"ticket-{interaction.user.name}",
            category=category,
            overwrites=overwrites)

        await channel.send(
            f"{interaction.user.mention} купил 1500 EXP",
            view=CloseTicket())

        log_channel = guild.get_channel(LOG_CHANNEL_ID)
        await log_channel.send(
            f"🛒 {interaction.user} купил 1500 EXP")

        await interaction.response.send_message(
            "🎫 Тикет создан!",
            ephemeral=True)


@bot.tree.command(name="магазин")
async def shop(interaction: discord.Interaction):
    await interaction.response.send_message("🛒 Магазин:", view=ShopView())


# ================= ЗАПУСК =================

@bot.event
async def on_ready():
    await init_db()

    for guild in bot.guilds:
        for member in guild.members:
            if member.voice and member.voice.channel:
                async with aiosqlite.connect("database.db") as db:
                    await db.execute(
                        "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
                        (member.id,))
                    await db.execute(
                        "UPDATE users SET join_time=? WHERE user_id=?",
                        (now(), member.id))
                    await db.commit()

    update_voice.start()
    await bot.tree.sync()
    print(f"Бот запущен как {bot.user}")


bot.run(TOKEN)
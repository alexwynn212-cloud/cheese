import discord
from discord.ext import commands, tasks
from discord import app_commands
import json
import os
from datetime import datetime, timedelta

# ── CONFIG ──────────────────────────────────────────────────────────────────
ROLE_NAME = "cheese-touch"          # Exact name of your role in Discord
COOLDOWN_HOURS = 24                 # Hours between passes/removals
DATA_FILE = "cheese_touch_data.json"
# ────────────────────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.members = True
intents.voice_states = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree


# ── DATA HELPERS ─────────────────────────────────────────────────────────────

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r") as f:
            return json.load(f)
    return {"last_action": {}}  # {user_id: ISO timestamp of last pass/remove}

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=2)

def get_cheese_role(guild: discord.Guild):
    return discord.utils.get(guild.roles, name=ROLE_NAME)

def has_cheese(member: discord.Member):
    return discord.utils.get(member.roles, name=ROLE_NAME) is not None

def on_cooldown(user_id: int, data: dict) -> tuple[bool, str]:
    """Returns (is_on_cooldown, time_remaining_string)"""
    uid = str(user_id)
    if uid not in data["last_action"]:
        return False, ""
    last = datetime.fromisoformat(data["last_action"][uid])
    diff = datetime.utcnow() - last
    remaining = timedelta(hours=COOLDOWN_HOURS) - diff
    if remaining.total_seconds() > 0:
        hours, rem = divmod(int(remaining.total_seconds()), 3600)
        minutes = rem // 60
        return True, f"{hours}h {minutes}m"
    return False, ""

def record_action(user_id: int, data: dict):
    data["last_action"][str(user_id)] = datetime.utcnow().isoformat()
    save_data(data)


# ── VOICE AUTO-PASS ──────────────────────────────────────────────────────────

@bot.event
async def on_voice_state_update(member, before, after):
    """Auto-pass cheese touch when two members share a voice channel."""
    if after.channel is None:
        return

    guild = member.guild
    role = get_cheese_role(guild)
    if role is None:
        return

    # Find who currently has the cheese touch
    cheese_holders = [m for m in guild.members if role in m.roles]
    if not cheese_holders:
        return

    # Check if a cheese holder is in the same voice channel as someone without it
    for holder in cheese_holders:
        if holder.voice and holder.voice.channel == after.channel and holder != member:
            if not has_cheese(member):
                data = load_data()
                cooldown, remaining = on_cooldown(holder.id, data)
                if cooldown:
                    return  # Respect cooldown even for auto-pass
                # Pass the touch!
                await member.add_roles(role)
                await holder.remove_roles(role)
                record_action(holder.id, data)
                # Notify in the first text channel available
                channel = discord.utils.get(guild.text_channels)
                if channel:
                    await channel.send(
                        f"🧀 **Cheese Touch passed!** {holder.mention} → {member.mention} "
                        f"(they were in the same voice channel)"
                    )
                return


# ── SLASH COMMANDS ────────────────────────────────────────────────────────────

@tree.command(name="pass_cheese", description="Pass the Cheese Touch to another user")
@app_commands.describe(target="The user to pass the Cheese Touch to")
async def pass_cheese(interaction: discord.Interaction, target: discord.Member):
    guild = interaction.guild
    giver = interaction.user
    role = get_cheese_role(guild)

    if role is None:
        await interaction.response.send_message("❌ The `cheese-touch` role doesn't exist on this server.", ephemeral=True)
        return

    if not has_cheese(giver):
        await interaction.response.send_message("❌ You don't have the Cheese Touch!", ephemeral=True)
        return

    if target == giver:
        await interaction.response.send_message("❌ You can't pass it to yourself.", ephemeral=True)
        return

    if has_cheese(target):
        await interaction.response.send_message(f"❌ {target.display_name} already has the Cheese Touch.", ephemeral=True)
        return

    data = load_data()
    cooldown, remaining = on_cooldown(giver.id, data)
    if cooldown:
        await interaction.response.send_message(
            f"⏳ You're on cooldown! You can pass again in **{remaining}**.", ephemeral=True
        )
        return

    await target.add_roles(role)
    await giver.remove_roles(role)
    record_action(giver.id, data)

    await interaction.response.send_message(
        f"🧀 {giver.mention} passed the **Cheese Touch** to {target.mention}! Good luck. 😬"
    )


@tree.command(name="remove_cheese", description="Remove the Cheese Touch from a user (only if multiple people have it)")
@app_commands.describe(target="The user to remove the Cheese Touch from")
async def remove_cheese(interaction: discord.Interaction, target: discord.Member):
    guild = interaction.guild
    giver = interaction.user
    role = get_cheese_role(guild)

    if role is None:
        await interaction.response.send_message("❌ The `cheese-touch` role doesn't exist on this server.", ephemeral=True)
        return

    if not has_cheese(giver):
        await interaction.response.send_message("❌ You don't have the Cheese Touch!", ephemeral=True)
        return

    if not has_cheese(target):
        await interaction.response.send_message(f"❌ {target.display_name} doesn't have the Cheese Touch.", ephemeral=True)
        return

    # Count how many people have the cheese touch
    cheese_holders = [m for m in guild.members if role in m.roles]
    if len(cheese_holders) < 2:
        await interaction.response.send_message(
            "❌ You can only remove the Cheese Touch from someone else when **multiple people** have it.", ephemeral=True
        )
        return

    data = load_data()
    cooldown, remaining = on_cooldown(giver.id, data)
    if cooldown:
        await interaction.response.send_message(
            f"⏳ You're on cooldown! You can act again in **{remaining}**.", ephemeral=True
        )
        return

    await target.remove_roles(role)
    record_action(giver.id, data)

    await interaction.response.send_message(
        f"🧀 {giver.mention} removed the **Cheese Touch** from {target.mention}!"
    )


@tree.command(name="cheese_status", description="See who currently has the Cheese Touch")
async def cheese_status(interaction: discord.Interaction):
    guild = interaction.guild
    role = get_cheese_role(guild)

    if role is None:
        await interaction.response.send_message("❌ The `cheese-touch` role doesn't exist on this server.", ephemeral=True)
        return

    holders = [m for m in guild.members if role in m.roles]
    if not holders:
        await interaction.response.send_message("✅ Nobody has the Cheese Touch right now!")
    else:
        names = ", ".join(m.mention for m in holders)
        await interaction.response.send_message(f"🧀 **Cheese Touch holders:** {names}")


# ── STARTUP ──────────────────────────────────────────────────────────────────

@bot.event
async def on_ready():
    await tree.sync()
    print(f"✅ Cheese Touch Bot is online as {bot.user}")


# ── RUN ───────────────────────────────────────────────────────────────────────

bot.run("MTUxNTA1MDc2Njk0NjE0MDE4NQ.GO1FQT.7stvDZ_C1GZ__yKuneJ9CYuDGTb7d3tWlM2Brw")  # Replace with your actual token

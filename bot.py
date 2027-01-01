import os
import json
import time
from datetime import datetime, timezone, timedelta
from collections import defaultdict
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
JST = timezone(timedelta(hours=9))
DATA_FILE = "jsoc_data.json"


def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"warnings": {}, "reports": {}, "log_channel_id": None}


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


bot_data = load_data()


def get_user_warnings(uid: int):
    s_uid = str(uid)
    if s_uid not in bot_data["warnings"]:
        bot_data["warnings"][s_uid] = {"verbal": 0, "admin": 0}
    return bot_data["warnings"][s_uid]


def now_jst_str():
    return datetime.now(JST).strftime("%Y/%m/%d %H:%M:%S")


def fmt(text: str) -> str:
    return text.replace(chr(92) + "n", "\n")


intents = discord.Intents.default()
intents.members = True
intents.message_content = True


class JSOCBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        self.add_view(ExamView())
        self.add_view(ReportPanelView())
        self.add_view(ReadReceiptView())
        await self.tree.sync()


bot = JSOCBot()
msg_history = defaultdict(list)


@bot.event
async def on_ready():
    print(f"JSOC Bot Online: {bot.user}")


@bot.event
async def on_member_join(member: discord.Member):
    if member.bot:
        return
    age = (datetime.now(timezone.utc) - member.created_at).days
    if age <= 7:
        ch_id = bot_data.get("log_channel_id")
        ch = member.guild.get_channel(ch_id) if ch_id else None
        if ch:
            embed = discord.Embed(
                title="🚨 新規作成アカウントの入室検知",
                description=f"**対象者:** {member.mention} (`{member.name}`)\n**作成経過日数:** **{age}日**",
                color=discord.Color.from_rgb(237, 66, 69),
            )
            embed.set_footer(text=f"タイムスタンプ: {now_jst_str()}")
            await ch.send(embed=embed)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    if message.author.guild_permissions.administrator:
        await bot.process_commands(message)
        return

    now = time.time()
    uid = message.author.id
    msg_history[uid] = [t for t in msg_history[uid] if now - t < 5.0]
    msg_history[uid].append(now)

    if len(msg_history[uid]) >= 5:
        try:
            await message.delete()
        except Exception:
            pass
        if len(msg_history[uid]) == 5:
            await message.channel.send(
                f"⚠️ {message.author.mention} 短時間の連続投稿は控えてください。",
                delete_after=5,
            )
            ch_id = bot_data.get("log_channel_id")
            ch = message.guild.get_channel(ch_id) if ch_id else None
            if ch:
                embed = discord.Embed(
                    title="🛡️ スパム連投を自動検知・削除",
                    description=f"**対象者:** {message.author.mention}\n**場所:** {message.channel.mention}",
                    color=discord.Color.orange(),
                )
                embed.set_footer(text=f"タイムスタンプ: {now_jst_str()}")
                await ch.send(embed=embed)

    await bot.process_commands(message)


class CustomAuthView(discord.ui.View):
    def __init__(self, role_id: int = None):
        super().__init__(timeout=None)
        self.role_id = role_id

    @discord.ui.button(
        label="自分のロールを更新",
        style=discord.ButtonStyle.primary,
        custom_id="custom_rover_auth_btn",
    )
    async def auth_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        role = interaction.guild.get_role(self.role_id) if self.role_id else None
        if not role:
            await interaction.response.send_message(
                "⚠️ 付与ロールが見つかりません。", ephemeral=True
            )
            return
        if role in interaction.user.roles:
            await interaction.response.send_message(
                f"✅ すでに **{role.name}** を所持しています。", ephemeral=True
            )
            return
        try:
            await interaction.user.add_roles(role)
            await interaction.response.send_message(
                f"✅ 認証完了！ **{role.name}** を付与しました。",
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ 権限エラー：Botのロールを上に配置してください。",
                ephemeral=True,
            )

class ExamView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.attend = set()
        self.maybe = set()
        self.absent = set()

    def build_embed(self, embed: discord.Embed) -> discord.Embed:
        embed.clear_fields()
        a_str = "\n".join([f"<@{u}>" for u in self.attend]) or "なし"
        m_str = "\n".join([f"<@{u}>" for u in self.maybe]) or "なし"
        x_str = "\n".join([f"<@{u}>" for u in self.absent]) or "なし"
        embed.add_field(
            name=f"🟩 参加 ({len(self.attend)}名)", value=a_str, inline=True
        )
        embed.add_field(
            name=f"🟨 未定 ({len(self.maybe)}名)", value=m_str, inline=True
        )
        embed.add_field(
            name=f"🟥 不参加 ({len(self.absent)}名)", value=x_str, inline=True
        )
        return embed

    async def set_status(self, interaction: discord.Interaction, status: str):
        uid = interaction.user.id
        self.attend.discard(uid)
        self.maybe.discard(uid)
        self.absent.discard(uid)
        if status == "attend":
            self.attend.add(uid)
        elif status == "maybe":
            self.maybe.add(uid)
        elif status == "absent":
            self.absent.add(uid)
        embed = self.build_embed(interaction.message.embeds[0])
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(
        emoji="🟩",
        label="参加",
        style=discord.ButtonStyle.secondary,
        custom_id="exam_attend",
    )
    async def btn_a(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.set_status(interaction, "attend")

    @discord.ui.button(
        emoji="🟨",
        label="未定",
        style=discord.ButtonStyle.secondary,
        custom_id="exam_maybe",
    )
    async def btn_m(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.set_status(interaction, "maybe")

    @discord.ui.button(
        emoji="🟥",
        label="不参加",
        style=discord.ButtonStyle.secondary,
        custom_id="exam_absent",
    )
    async def btn_x(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.set_status(interaction, "absent")



class SelfRoleButton(discord.ui.Button):
    def __init__(self, role: discord.Role):
        super().__init__(
            label=role.name,
            style=discord.ButtonStyle.secondary,
            custom_id=f"srole_{role.id}",
        )
        self.role_id = role.id

    async def callback(self, interaction: discord.Interaction):
        role = interaction.guild.get_role(self.role_id)
        if not role:
            await interaction.response.send_message(
                "⚠️ ロールが見つかりません。", ephemeral=True
            )
            return
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role)
                await interaction.response.send_message(
                    f"➖ **{role.name}** を解除しました。", ephemeral=True
                )
            else:
                await interaction.user.add_roles(role)
                await interaction.response.send_message(
                    f"➕ **{role.name}** を付与しました。", ephemeral=True
                )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ 権限エラー：Botのロールを上に配置してください。", ephemeral=True
            )


class SelfRoleView(discord.ui.View):
    def __init__(self, roles: list):
        super().__init__(timeout=None)
        for r in roles:
            if r:
                self.add_item(SelfRoleButton(r))


class ReportModal(discord.ui.Modal, title="活動・パトロール報告書"):
    r_type = discord.ui.TextInput(
        label="報告種別", placeholder="パトロール報告", required=True
    )
    dt_place = discord.ui.TextInput(
        label="日時・場所", placeholder="2026/12/28 21:00 / 中央エリア", required=True
    )
    members = discord.ui.TextInput(
        label="同行隊員", placeholder="なし", required=True
    )
    details = discord.ui.TextInput(
        label="報告詳細", style=discord.TextStyle.paragraph, required=True
    )

    async def on_submit(self, interaction: discord.Interaction):
        uid_str = str(interaction.user.id)
        bot_data["reports"][uid_str] = bot_data["reports"].get(uid_str, 0) + 1
        save_data(bot_data)

        embed = discord.Embed(
            title=f"📝 新しい報告書: {self.r_type.value}",
            color=discord.Color.from_rgb(88, 101, 242),
        )
        embed.add_field(name="提出者", value=interaction.user.mention, inline=True)
        embed.add_field(name="日時・場所", value=self.dt_place.value, inline=True)
        embed.add_field(name="同行隊員", value=self.members.value, inline=False)
        embed.add_field(name="報告内容", value=self.details.value, inline=False)
        embed.set_footer(
            text=f"累計提出数: {bot_data['reports'][uid_str]}件 | {now_jst_str()}"
        )
        await interaction.response.send_message(
            "✅ 報告書を提出しました。", ephemeral=True
        )
        await interaction.channel.send(embed=embed)


class ReportPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)


    @discord.ui.button(
        label="📝 報告書を提出する",
        style=discord.ButtonStyle.success,
        custom_id="open_report_modal",
    )
    async def open_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(ReportModal())
class ReadReceiptView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="✅ 既読済み (0人)",
        style=discord.ButtonStyle.secondary,
        custom_id="jsoc_announce_read_btn",
    )
    async def read_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        embed = interaction.message.embeds[0]
        user_mention = interaction.user.mention

        read_users = []
        field_index = None
        for i, field in enumerate(embed.fields):
            if field.name.startswith("👀 既読者"):
                field_index = i
                if field.value != "なし":
                    read_users = [u.strip() for u in field.value.split(",")]
                break

        if user_mention in read_users:
            await interaction.response.send_message(
                "✅ すでに既読済みになっています。", ephemeral=True
            )
            return

        read_users.append(user_mention)
        new_value = ", ".join(read_users)
        if len(new_value) > 1000:
            new_value = new_value[:990] + " ほか"

        if field_index is not None:
            embed.set_field_at(
                field_index,
                name=f"👀 既読者 ({len(read_users)}人)",
                value=new_value,
                inline=False,
            )
        else:
            embed.add_field(
                name=f"👀 既読者 ({len(read_users)}人)",
                value=new_value,
                inline=False,
            )

        button.label = f"✅ 既読済み ({len(read_users)}人)"
        await interaction.response.edit_message(embed=embed, view=self)

class ApprovalView(discord.ui.View):
    def __init__(
        self, target_id: int, old_role_id: int = None, new_role_id: int = None
    ):
        super().__init__(timeout=None)
        self.target_id = target_id
        self.old_role_id = old_role_id
        self.new_role_id = new_role_id

    @discord.ui.button(label="✅ 承認する", style=discord.ButtonStyle.success)
    async def ok_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "❌ 管理者のみ操作できます。", ephemeral=True
            )
            return
        member = interaction.guild.get_member(self.target_id)
        if not member:
            await interaction.response.send_message(
                "⚠️ 対象者が見つかりません。", ephemeral=True
            )
            return
        try:
            if self.old_role_id:
                old_r = interaction.guild.get_role(self.old_role_id)
                if old_r and old_r in member.roles:
                    await member.remove_roles(old_r)
            if self.new_role_id:
                new_r = interaction.guild.get_role(self.new_role_id)
                if new_r:
                    await member.add_roles(new_r)
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ 権限エラー：Botのロールを上に配置してください。", ephemeral=True
            )
            return
        embed = interaction.message.embeds[0]
        embed.color = discord.Color.green()
        embed.add_field(
            name="処理結果",
            value=f"✅ {interaction.user.display_name} が承認しました",
            inline=False,
        )
        for c in self.children:
            c.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="❌ 却下する", style=discord.ButtonStyle.danger)
    async def no_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                "❌ 管理者のみ操作できます。", ephemeral=True
            )
            return
        embed = interaction.message.embeds[0]
        embed.color = discord.Color.dark_gray()
        embed.add_field(
            name="処理結果",
            value=f"❌ {interaction.user.display_name} が却下しました",
            inline=False,
        )
        for c in self.children:
            c.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)

@bot.tree.command(name="set_log_channel", description="自動監視ログの送信先を設定")
@app_commands.default_permissions(administrator=True)
async def set_log(
    interaction: discord.Interaction, channel: discord.TextChannel
):
    bot_data["log_channel_id"] = channel.id
    save_data(bot_data)
    await interaction.response.send_message(
        f"✅ ログ送信先を {channel.mention} に設定しました。", ephemeral=True
    )

@bot.tree.command(name="announce", description="枠線カラー付きのお知らせを送信")
@app_commands.choices(
    color=[
        app_commands.Choice(name="赤枠", value="red"),
        app_commands.Choice(name="黄枠", value="yellow"),
        app_commands.Choice(name="緑枠", value="green"),
        app_commands.Choice(name="青枠", value="blue"),
    ]
)
@app_commands.default_permissions(administrator=True)
async def announce(
    interaction: discord.Interaction,
    title: str,
    content: str,
    color: str = "yellow",
):
    cmap = {
        "red": discord.Color.from_rgb(237, 66, 69),
        "yellow": discord.Color.from_rgb(254, 231, 92),
        "green": discord.Color.from_rgb(87, 242, 135),
        "blue": discord.Color.from_rgb(88, 101, 242),
    }
    embed = discord.Embed(
        title=title,
        description=fmt(content),
        color=cmap.get(color, discord.Color.gold()),
    )
    embed.add_field(name="👀 既読者 (0人)", value="なし", inline=False)

    await interaction.response.send_message(
        "✅ お知らせを送信しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed ,view=ReadReceiptView())

@bot.tree.command(
    name="exam_panel", description="赤枠の試験・訓練出欠パネル（🟩🟨🟥）を設置"
)
@app_commands.default_permissions(administrator=True)
async def exam_panel(
    interaction: discord.Interaction,
    title: str,
    datetime_str: str,
    details: str,
):
    embed = discord.Embed(
        title=f"📋 {title}",
        description=f"**日時:** {datetime_str}\n\n{fmt(details)}\n\n下のボタンから出欠を選択してください。",
        color=discord.Color.from_rgb(237, 66, 69),
    )
    view = ExamView()
    embed = view.build_embed(embed)
    await interaction.response.send_message(
        "✅ 試験パネルを設置しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=view)

@bot.tree.command(
    name="auth_panel", description="RoVer風の赤枠認証パネルを設置"
)
@app_commands.default_permissions(administrator=True)
async def auth_panel(
    interaction: discord.Interaction,
    role: discord.Role,
    title: str = "隊員認証システム",
    description: str = "下のボタンを押してロールを更新・認証してください。",
):
    embed = discord.Embed(
        title=title,
        description=fmt(description),
        color=discord.Color.from_rgb(237, 66, 69),
    )
    await interaction.response.send_message(
        "✅ 認証パネルを設置しました。", ephemeral=True
    )
    await interaction.channel.send(
        embed=embed, view=CustomAuthView(role_id=role.id)
    )

@bot.tree.command(
    name="punish", description="処分ログを記録し累積警告を自動判定"
)
@app_commands.choices(
    punishment=[
        app_commands.Choice(name="口頭警告", value="口頭警告"),
        app_commands.Choice(name="管理警告", value="管理警告"),
        app_commands.Choice(name="投獄", value="投獄"),
        app_commands.Choice(name="ServerBAN", value="ServerBAN"),
    ]
)
@app_commands.default_permissions(administrator=True)
async def punish(
    interaction: discord.Interaction,
    target: discord.Member,
    punishment: str,
    reason: str,
):
    w = get_user_warnings(target.id)
    if punishment == "口頭警告":
        w["verbal"] += 1
    elif punishment == "管理警告":
        w["admin"] += 1
    save_data(bot_data)

    v, a = w["verbal"], w["admin"]
    if punishment == "ServerBAN" or v >= 3 or a >= 2:
        st = "🚨 警告: 【ServerBAN】の基準に達しています。"
    elif v == 2 or a == 1:
        st = "📢 注意: 現在【投獄】の基準に達しています。あと口頭警告1回で【ServerBAN】対象です。"
    elif v == 1:
        st = "ℹ️ 確認: あと口頭警告1回で【投獄】の基準に達します。"
    else:
        st = "✅ 基準内（累積警告なし）"

    embed = discord.Embed(
        title="📜 新しい処分ログが記録されました",
        color=discord.Color.from_rgb(237, 66, 69),
    )
    embed.add_field(name="対象者", value=target.display_name, inline=False)
    embed.add_field(name="処罰内容", value=punishment, inline=False)
    embed.add_field(
        name="対応者", value=interaction.user.display_name, inline=False
    )
    embed.add_field(name="備考", value=reason, inline=False)
    embed.add_field(
        name="現在の累積警告",
        value=f"口頭警告: {v}回\n管理警告: {a}回",
        inline=False,
    )
    embed.add_field(name="ステータス確認", value=st, inline=False)
    embed.set_footer(text=f"タイムスタンプ: {now_jst_str()}")
    await interaction.response.send_message(
        "✅ 処分ログを記録しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed)


@bot.tree.command(
    name="punish_reset", description="対象者の累積警告をリセット"
)
@app_commands.default_permissions(administrator=True)
async def punish_reset(
    interaction: discord.Interaction, target: discord.Member
):
    bot_data["warnings"][str(target.id)] = {"verbal": 0, "admin": 0}
    save_data(bot_data)
    await interaction.response.send_message(
        f"✅ {target.display_name} の累積警告をリセットしました。",
        ephemeral=True,
    )


@bot.tree.command(
    name="promote", description="昇進・降格辞令を発令し階級ロールを変更"
)
@app_commands.choices(
    action=[
        app_commands.Choice(name="昇進", value="昇進"),
        app_commands.Choice(name="降格", value="降格"),
        app_commands.Choice(name="任命", value="任命"),
    ]
)
@app_commands.default_permissions(administrator=True)
async def promote(
    interaction: discord.Interaction,
    target: discord.Member,
    action: str,
    new_role: discord.Role,
    reason: str,
    old_role: discord.Role = None,
):
    try:
        if old_role and old_role in target.roles:
            await target.remove_roles(old_role)
        await target.add_roles(new_role)
    except discord.Forbidden:
        await interaction.response.send_message(
            "❌ 権限エラー：Botのロールを上に配置してください。", ephemeral=True
        )
        return
    color = discord.Color.gold() if action != "降格" else discord.Color.red()
    embed = discord.Embed(title=f"🎖️ 公式人事辞令（{action}）", color=color)
    embed.add_field(name="対象隊員", value=target.mention, inline=True)
    embed.add_field(name="発令者", value=interaction.user.mention, inline=True)
    embed.add_field(
        name="階級変更",
        value=f"{old_role.name if old_role else 'なし'} ➡️ **{new_role.name}**",
        inline=False,
    )
    embed.add_field(name="辞令理由", value=reason, inline=False)
    embed.set_footer(text=f"発令日時: {now_jst_str()}")
    await interaction.response.send_message(
        "✅ 人事辞令を発令しました。", ephemeral=True
    )
    await interaction.channel.send(content=target.mention, embed=embed)


@bot.tree.command(
    name="role_panel", description="セルフロール取得パネルを設置（最大5個）"
)
@app_commands.default_permissions(administrator=True)
async def role_panel(
    interaction: discord.Interaction,
    title: str,
    description: str,
    role1: discord.Role,
    role2: discord.Role = None,
    role3: discord.Role = None,
    role4: discord.Role = None,
    role5: discord.Role = None,
):
    roles = [r for r in [role1, role2, role3, role4, role5] if r]
    embed = discord.Embed(
        title=title,
        description=fmt(description),
        color=discord.Color.from_rgb(88, 101, 242),
    )
    await interaction.response.send_message(
        "✅ ロール取得パネルを設置しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=SelfRoleView(roles))


@bot.tree.command(
    name="report_panel", description="報告書提出ボタンパネルを設置"
)
@app_commands.default_permissions(administrator=True)
async def report_panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="📝 活動・パトロール報告書提出窓口",
        description="下のボタンを押して報告書を提出してください。",
        color=discord.Color.from_rgb(87, 242, 135),
    )
    await interaction.response.send_message(
        "✅ 報告書パネルを設置しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=ReportPanelView())


@bot.tree.command(
    name="leave", description="休暇届を提出し休暇中ロールを付与"
)
async def leave(
    interaction: discord.Interaction,
    period: str,
    reason: str,
    leave_role: discord.Role = None,
):
    r_msg = "なし"
    if leave_role:
        try:
            await interaction.user.add_roles(leave_role)
            r_msg = f"{leave_role.name} を付与"
        except discord.Forbidden:
            r_msg = "権限エラー"
    embed = discord.Embed(
        title="🏖️ 休暇・長期不在届", color=discord.Color.from_rgb(254, 231, 92)
    )
    embed.add_field(name="申請者", value=interaction.user.mention, inline=True)
    embed.add_field(name="期間", value=period, inline=True)
    embed.add_field(name="理由", value=reason, inline=False)
    embed.add_field(name="ロール", value=r_msg, inline=False)
    embed.set_footer(text=f"申請日時: {now_jst_str()}")
    await interaction.response.send_message(
        "✅ 休暇届を受理しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed)


@bot.tree.command(
    name="profile", description="隊員の戦績・累積警告プロフィールを表示"
)
async def profile(
    interaction: discord.Interaction, target: discord.Member = None
):
    m = target or interaction.user
    w = get_user_warnings(m.id)
    rep = bot_data["reports"].get(str(m.id), 0)
    roles = [r.mention for r in reversed(m.roles) if r.name != "@everyone"]
    embed = discord.Embed(
        title=f"🪪 隊員プロフィール: {m.display_name}",
        color=m.color if m.color.value != 0 else discord.Color.blue(),
    )
    embed.set_thumbnail(url=m.display_avatar.url)
    embed.add_field(
        name="保有ロール",
        value=" ".join(roles[:10]) if roles else "なし",
        inline=False,
    )
    embed.add_field(name="📝 報告書提出数", value=f"{rep} 件", inline=True)
    embed.add_field(
        name="⚠️ 累積警告",
        value=f"口頭: {w['verbal']}回 / 管理: {w['admin']}回",
        inline=True,
    )
    embed.set_footer(text=f"照会日時: {now_jst_str()}")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="alert", description="サーバーの警戒レベルを発令")
@app_commands.choices(
    level=[
        app_commands.Choice(name="🟢 通常態勢（NORMAL）", value="normal"),
        app_commands.Choice(name="🟡 警戒態勢（CAUTION）", value="caution"),
        app_commands.Choice(name="🔴 緊急出動（EMERGENCY）", value="emergency"),
    ]
)
@app_commands.default_permissions(administrator=True)
async def alert(
    interaction: discord.Interaction, level: str, details: str
):
    cfg = {
        "normal": (
            "🟢 警戒レベル: 通常態勢（NORMAL）",
            discord.Color.from_rgb(87, 242, 135),
        ),
        "caution": (
            "🟡 警戒レベル: 警戒態勢（CAUTION）",
            discord.Color.from_rgb(254, 231, 92),
        ),
        "emergency": (
            "🚨 緊急発令: 最高警戒態勢（EMERGENCY）",
            discord.Color.from_rgb(237, 66, 69),
        ),
    }
    title, color = cfg[level]
    embed = discord.Embed(title=title, description=fmt(details), color=color)
    embed.add_field(name="発令者", value=interaction.user.mention, inline=True)
    embed.set_footer(text=f"発令時刻: {now_jst_str()}")
    await interaction.response.send_message(
        "✅ 警戒レベルを発令しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed)


@bot.tree.command(name="transfer", description="部隊の異動・転属を申請")
async def transfer(
    interaction: discord.Interaction,
    old_role: discord.Role,
    new_role: discord.Role,
    reason: str,
):
    embed = discord.Embed(
        title="🔄 部隊異動・転属申請",
        color=discord.Color.from_rgb(254, 231, 92),
    )
    embed.add_field(name="申請者", value=interaction.user.mention, inline=True)
    embed.add_field(
        name="異動内容",
        value=f"{old_role.mention} ➡️ {new_role.mention}",
        inline=True,
    )
    embed.add_field(name="理由", value=reason, inline=False)
    embed.set_footer(text=f"申請日時: {now_jst_str()}")
    view = ApprovalView(interaction.user.id, old_role.id, new_role.id)
    await interaction.response.send_message(
        "✅ 異動申請を提出しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=view)


@bot.tree.command(name="discharge", description="除隊・退役届を提出")
async def discharge(
    interaction: discord.Interaction,
    current_role: discord.Role,
    reason: str,
    ob_role: discord.Role = None,
):
    embed = discord.Embed(
        title="🫡 除隊・退役届", color=discord.Color.from_rgb(237, 66, 69)
    )
    embed.add_field(name="申請者", value=interaction.user.mention, inline=True)
    embed.add_field(
        name="解除ロール", value=current_role.mention, inline=True
    )
    embed.add_field(name="理由", value=reason, inline=False)
    embed.set_footer(text=f"提出日時: {now_jst_str()}")
    view = ApprovalView(
        interaction.user.id,
        current_role.id,
        ob_role.id if ob_role else None,
    )
    await interaction.response.send_message(
        "✅ 除隊届を提出しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=view)

if __name__ == "__main__":
    bot.run(TOKEN)


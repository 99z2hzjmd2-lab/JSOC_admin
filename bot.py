import os
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True


class MyBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        # 再起動後も試験パネルのボタンが動くように登録
        self.add_view(ExamAttendanceView())
        await self.tree.sync()


bot = MyBot()


@bot.event
async def on_ready():
    print(f"✅ ログイン完了: {bot.user}")


# ==========================================
# 1. RoVer風 カスタム認証パネル用 View
# ==========================================
class CustomAuthView(discord.ui.View):
    def __init__(self, role_id: int = None):
        super().__init__(timeout=None)
        self.role_id = role_id

    @discord.ui.button(
        label="自分のロールを更新",
        style=discord.ButtonStyle.primary,
        custom_id="custom_rover_auth_btn",
    )
    async def auth_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not self.role_id:
            await interaction.response.send_message(
                "⚠️ 付与するロールが設定されていません。パネルを再設置してください。",
                ephemeral=True,
            )
            return

        role = interaction.guild.get_role(self.role_id)
        if not role:
            await interaction.response.send_message(
                "⚠️ 指定されたロールが見つかりません。", ephemeral=True
            )
            return

        if role in interaction.user.roles:
            await interaction.response.send_message(
                f"✅ すでに **{role.name}** を所持しています。", ephemeral=True
            )
        else:
            try:
                await interaction.user.add_roles(role)
                await interaction.response.send_message(
                    f"✅ 認証が完了しました！ **{role.name}** を付与しました。",
                    ephemeral=True,
                )
            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ 権限エラー：サーバー設定でBotのロールを付与したいロールより上に配置してください。",
                    ephemeral=True,
                )


# ==========================================
# 2. 試験・訓練パネル（🟩参加・🟨未定・🟥不参加）用 View
# ==========================================
class ExamAttendanceView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.attend = set()
        self.maybe = set()
        self.absent = set()

    def build_embed(self, base_embed: discord.Embed) -> discord.Embed:
        base_embed.clear_fields()

        attend_str = "\n".join([f"<@{uid}>" for uid in self.attend]) or "なし"
        maybe_str = "\n".join([f"<@{uid}>" for uid in self.maybe]) or "なし"
        absent_str = "\n".join([f"<@{uid}>" for uid in self.absent]) or "なし"

        base_embed.add_field(
            name=f"🟩 参加 ({len(self.attend)}名)",
            value=attend_str,
            inline=True,
        )
        base_embed.add_field(
            name=f"🟨 未定 ({len(self.maybe)}名)", value=maybe_str, inline=True
        )
        base_embed.add_field(
            name=f"🟥 不参加 ({len(self.absent)}名)",
            value=absent_str,
            inline=True,
        )
        return base_embed

    async def update_status(self, interaction: discord.Interaction, status: str):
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

        embed = interaction.message.embeds[0]
        updated_embed = self.build_embed(embed)
        await interaction.response.edit_message(embed=updated_embed, view=self)

    @discord.ui.button(
        emoji="🟩",
        label="参加",
        style=discord.ButtonStyle.secondary,
        custom_id="exam_attend_btn",
    )
    async def btn_attend(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.update_status(interaction, "attend")

    @discord.ui.button(
        emoji="🟨",
        label="未定",
        style=discord.ButtonStyle.secondary,
        custom_id="exam_maybe_btn",
    )
    async def btn_maybe(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.update_status(interaction, "maybe")

    @discord.ui.button(
        emoji="🟥",
        label="不参加",
        style=discord.ButtonStyle.secondary,
        custom_id="exam_absent_btn",
    )
    async def btn_absent(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self.update_status(interaction, "absent")


# ==========================================
# 3. スラッシュコマンド定義
# ==========================================


# --- ① お知らせ作成コマンド ---
@bot.tree.command(
    name="announce", description="枠線カラー付きのお知らせを送信します"
)
@app_commands.describe(
    title="お知らせのタイトル",
    content="本文（改行したい場所には \\n と入力）",
    color="左側の枠線の色",
)
@app_commands.choices(
    color=[
        app_commands.Choice(name="赤枠（警告・重要・認証風）", value="red"),
        app_commands.Choice(name="黄枠（公式案内・通達風）", value="yellow"),
        app_commands.Choice(name="緑枠（完了・合格・案内）", value="green"),
        app_commands.Choice(name="青枠（一般連絡）", value="blue"),
    ]
)
@app_commands.default_permissions(administrator=True)
async def announce_cmd(
    interaction: discord.Interaction,
    title: str,
    content: str,
    color: str = "yellow",
):
    color_map = {
        "red": discord.Color.from_rgb(237, 66, 69),
        "yellow": discord.Color.from_rgb(254, 231, 92),
        "green": discord.Color.from_rgb(87, 242, 135),
        "blue": discord.Color.from_rgb(88, 101, 242),
    }
    formatted_content = content.replace("\\n", "\n")
    embed = discord.Embed(
        title=title,
        description=formatted_content,
        color=color_map.get(color, discord.Color.gold()),
    )
    await interaction.response.send_message(
        "✅ お知らせを送信しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed)


# --- ② 赤枠付き 試験・訓練パネル作成コマンド ---
@bot.tree.command(
    name="exam_panel",
    description="赤枠の試験・訓練出欠パネル（🟩🟨🟥）を作成します",
)
@app_commands.describe(
    title="試験・訓練のタイトル",
    datetime_str="開催日時（例: 2026/12/30 21:00〜）",
    details="試験内容や集合場所などの詳細（改行は \\n）",
)
@app_commands.default_permissions(administrator=True)
async def exam_panel_cmd(
    interaction: discord.Interaction,
    title: str,
    datetime_str: str,
    details: str,
):
    formatted_details = details.replace("\\n", "\n")
    embed = discord.Embed(
        title=f"📋 {title}",
        description=(
            f"**日時:** {datetime_str}\n\n{formatted_details}\n\n下のボタンから出欠を選択してください。"
        ),
        color=discord.Color.from_rgb(237, 66, 69),  # 赤枠
    )
    view = ExamAttendanceView()
    embed = view.build_embed(embed)

    await interaction.response.send_message(
        "✅ 試験パネルを設置しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=view)


# --- ③ RoVer風 カスタム認証パネル作成コマンド ---
@bot.tree.command(
    name="auth_panel", description="RoVer風の赤枠認証パネルを設置します"
)
@app_commands.describe(
    role="ボタンを押した人に付与するロール",
    title="パネルのタイトル（省略可）",
    description="説明文（省略可）",
)
@app_commands.default_permissions(administrator=True)
async def auth_panel_cmd(
    interaction: discord.Interaction,
    role: discord.Role,
    title: str = "隊員認証システム",
    description: str = (
        "このサーバーのすべての機能を利用するには、下のボタンを押してロールを更新・認証する必要があります！\n\n下のボタンをクリックして開始してください。"
    ),
):
    embed = discord.Embed(
        title=title,
        description=description.replace("\\n", "\n"),
        color=discord.Color.from_rgb(237, 66, 69),  # 赤枠
    )
    view = CustomAuthView(role_id=role.id)
    await interaction.response.send_message(
        "✅ 認証パネルを設置しました。", ephemeral=True
    )
    await interaction.channel.send(embed=embed, view=view)


if __name__ == "__main__":
    bot.run(TOKEN)

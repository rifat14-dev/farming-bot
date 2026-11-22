import os
import asyncio
from aiogram import Bot, Dispatcher, types
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

TOKEN = os.environ["BOT_TOKEN"]
CH1 = "@farmingalive_updates"
CH2 = "@farmingalive_chat"
APP_URL = "https://rifat14-dev.github.io/my-mini-app/"

bot = Bot(TOKEN)
dp = Dispatcher()


async def joined(user_id):
    for ch in (CH1, CH2):
        try:
            m = await bot.get_chat_member(ch, user_id)
        except Exception:
            return False
        if m.status in ("left", "kicked"):
            return False
    return True


def join_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Join Updates", url="https://t.me/farmingalive_updates")],
        [InlineKeyboardButton(text="💬 Join Chat", url="https://t.me/farmingalive_chat")],
        [InlineKeyboardButton(text="✅ I Joined", callback_data="check")],
    ])


def app_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌾 Play Now", web_app=WebAppInfo(url=APP_URL))]
    ])


@dp.message(CommandStart())
async def start(msg: types.Message):
    if await joined(msg.from_user.id):
        await msg.answer("Welcome back, farmer! 🌾", reply_markup=app_kb())
    else:
        await msg.answer(
            "Welcome to Farming Alive 🌾\n\nPlease join both channels to continue 👇",
            reply_markup=join_kb(),
        )


@dp.callback_query(lambda c: c.data == "check")
async def check(cb: types.CallbackQuery):
    if await joined(cb.from_user.id):
        await cb.message.answer("Verified ✅ Let's farm!", reply_markup=app_kb())
        await cb.answer()
    else:
        await cb.answer("Please join both channels first!", show_alert=True)


async def main():
    await dp.start_polling(bot)

asyncio.run(main())

import asyncio, logging, os, sqlite3
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.deep_linking import create_start_link

load_dotenv()
TOKEN = os.getenv('BOT_TOKEN')
DB_PATH = os.getenv('DB_PATH', 'offers.sqlite3')
if not TOKEN:
    raise RuntimeError('Set BOT_TOKEN in your hosting environment variables.')
logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher(storage=MemoryStorage())

class OfferForm(StatesGroup):
    seller = State(); gift = State(); amount = State(); photo = State(); duration = State()

def connect():
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row; return c

def init_db():
    with connect() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER NOT NULL,
            seller TEXT NOT NULL, gift TEXT NOT NULL, photo TEXT, amount TEXT NOT NULL,
            expires TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', seller_id INTEGER,
            created TEXT NOT NULL)''')

def menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='➕ Создать предложение', callback_data='new')],
        [InlineKeyboardButton(text='📋 Мои предложения', callback_data='mine')],
        [InlineKeyboardButton(text='ℹ️ Как работает', callback_data='help')]
    ])

def actions(oid):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🎁 Показать подарок', callback_data=f'show:{oid}')],
        [InlineKeyboardButton(text='Принять', callback_data=f'accept:{oid}'), InlineKeyboardButton(text='Отклонить', callback_data=f'decline:{oid}')]
    ])

def fmt(row):
    expiry = datetime.fromisoformat(row['expires']).astimezone(timezone.utc)
    secs = max(0, int((expiry-datetime.now(timezone.utc)).total_seconds()))
    h, rem = divmod(secs, 3600); m = rem//60
    return (f"**{row['seller']} предлагает обсудить покупку NFT**\n"
            f"Действует ещё {h}h {m}m\n\n🎁 **{row['gift']}**\n\n"
            f"Предложенная сумма: **{row['amount']}** 🔹\n\n"
            "Это сообщение создано ботом, а не Telegram. Нажатие «Принять» фиксирует согласие продолжить сделку, "
            "но не переводит NFT и не списывает TON. Реальная сумма и условия должны быть понятны обеим сторонам.")

@dp.message(CommandStart())
async def start(m: Message):
    args = (m.text or '').split(maxsplit=1)
    if len(args)>1 and args[1].startswith('offer_'):
        try: oid=int(args[1][6:])
        except ValueError:
            await m.answer('Некорректная ссылка.'); return
        with connect() as c:
            r=c.execute('SELECT * FROM offers WHERE id=?',(oid,)).fetchone()
            if not r: await m.answer('Предложение не найдено.'); return
            if r['buyer_id']==m.chat.id: await m.answer('Отправь эту ссылку продавцу.'); return
            c.execute('UPDATE offers SET seller_id=? WHERE id=?',(m.chat.id,oid))
        if r['photo']:
            await m.answer_photo(r['photo'], caption=fmt(r), parse_mode='Markdown', reply_markup=actions(oid))
        else: await m.answer(fmt(r), parse_mode='Markdown', reply_markup=actions(oid))
        return
    await m.answer('Привет! Я NFT OFFER BOT — секретарь для подготовки и учёта предложений.\n\n'
                   'Создай карточку NFT, укажи сумму и срок, а затем отправь ссылку продавцу.\n'
                   'Я не являюсь системным оффером Telegram и не перевожу NFT/TON автоматически.', reply_markup=menu())

@dp.callback_query(F.data=='help')
async def help_cb(q):
    await q.message.answer('Создай предложение, укажи продавца, название NFT, сумму, фото и срок. Затем отправь ссылку продавцу. Продавец должен сам открыть бота. Кнопка «Принять» означает согласие продолжить сделку; перевод NFT и расчёт выполняются отдельно через официальные функции Telegram.')
    await q.answer()

@dp.callback_query(F.data=='new')
async def new_cb(q,s: FSMContext):
    await s.set_state(OfferForm.seller); await q.message.answer('Напиши имя или @username продавца:'); await q.answer()

@dp.message(OfferForm.seller)
async def seller(m,s):
    await s.update_data(seller=(m.text or '').strip()[:64]); await s.set_state(OfferForm.gift); await m.answer('Как называется NFT?')

@dp.message(OfferForm.gift)
async def gift(m,s):
    await s.update_data(gift=(m.text or '').strip()[:100]); await s.set_state(OfferForm.amount); await m.answer('Какую сумму указать? Введи число, например 5 или 18.')

@dp.message(OfferForm.amount)
async def amount(m,s):
    try:
        n=float((m.text or '').replace(',','.'))
        if n<=0 or n>100000000: raise ValueError
    except ValueError:
        await m.answer('Введи положительное число, например 5 или 18.'); return
    await s.update_data(amount=str(int(n)) if n.is_integer() else str(n)); await s.set_state(OfferForm.photo); await m.answer('Пришли фото NFT или напиши «пропустить».')

@dp.message(OfferForm.photo)
async def photo(m,s):
    if m.photo: photo_id=m.photo[-1].file_id
    elif (m.text or '').strip().lower() in ('пропустить','skip'): photo_id=None
    else: await m.answer('Пришли фото или напиши «пропустить».'); return
    await s.update_data(photo=photo_id); await s.set_state(OfferForm.duration); await m.answer('На сколько часов действует предложение? От 1 до 168.')

@dp.message(OfferForm.duration)
async def duration(m,s):
    try:
        hours=int((m.text or '').strip())
        if not 1<=hours<=168: raise ValueError
    except ValueError: await m.answer('Укажи число от 1 до 168.'); return
    d=await s.get_data(); now=datetime.now(timezone.utc); exp=now+timedelta(hours=hours)
    with connect() as c:
        cur=c.execute('INSERT INTO offers(buyer_id,seller,gift,photo,amount,expires,created) VALUES(?,?,?,?,?,?,?)',
                      (m.chat.id,d['seller'],d['gift'],d.get('photo'),d['amount'],exp.isoformat(),now.isoformat()))
        oid=cur.lastrowid
    await s.clear(); link=await create_start_link(bot,f'offer_{oid}',encode=False)
    await m.answer(f'Предложение №{oid} создано.\n\nОтправь продавцу эту ссылку:\n{link}\n\nПродавец должен открыть её в Telegram. Это не системный оффер Telegram и не автоматическая передача NFT.',reply_markup=menu())

@dp.callback_query(F.data=='mine')
async def mine(q):
    with connect() as c: rows=c.execute('SELECT id,seller,gift,amount,status FROM offers WHERE buyer_id=? ORDER BY id DESC LIMIT 15',(q.message.chat.id,)).fetchall()
    if not rows: await q.message.answer('Пока предложений нет.')
    else:
        labels={'pending':'ожидает ответа','accepted':'согласие получено','declined':'отклонено'}
        await q.message.answer('\n'.join(f"№{r['id']} · {r['gift']} · {r['amount']} TON · {labels.get(r['status'],r['status'])}" for r in rows))
    await q.answer()

@dp.callback_query(F.data.startswith('show:'))
async def show(q):
    oid=int(q.data.split(':')[1])
    with connect() as c: r=c.execute('SELECT * FROM offers WHERE id=?',(oid,)).fetchone()
    if r and r['photo']: await q.message.answer_photo(r['photo'],caption=f"NFT: {r['gift']}")
    else: await q.answer('Фото не добавлено.',show_alert=True); return
    await q.answer()

@dp.callback_query(F.data.startswith('accept:'))
async def accept(q):
    oid=int(q.data.split(':')[1])
    with connect() as c:
        r=c.execute('SELECT * FROM offers WHERE id=?',(oid,)).fetchone()
        if not r or r['seller_id']!=q.message.chat.id or r['status']!='pending': await q.answer('Предложение недоступно.',show_alert=True); return
        if datetime.fromisoformat(r['expires'])<datetime.now(timezone.utc): c.execute("UPDATE offers SET status='expired' WHERE id=?",(oid,)); await q.answer('Срок истёк.',show_alert=True); return
        c.execute("UPDATE offers SET status='accepted' WHERE id=?",(oid,))
    await q.message.answer('Согласие записано. Для завершения сделки свяжитесь друг с другом и выполните передачу NFT и расчёт через официальные функции Telegram. Бот не переводит подарок и не списывает TON.')
    try: await bot.send_message(r['buyer_id'],f"Продавец {r['seller']} согласился продолжить сделку по NFT «{r['gift']}». Условия: {r['amount']} TON. Завершите сделку официально.")
    except Exception: pass
    await q.answer('Согласие записано.')

@dp.callback_query(F.data.startswith('decline:'))
async def decline(q):
    oid=int(q.data.split(':')[1])
    with connect() as c:
        r=c.execute('SELECT * FROM offers WHERE id=?',(oid,)).fetchone()
        if not r or r['seller_id']!=q.message.chat.id or r['status']!='pending': await q.answer('Предложение недоступно.',show_alert=True); return
        c.execute("UPDATE offers SET status='declined' WHERE id=?",(oid,))
    await q.message.answer('Предложение отклонено.')
    try: await bot.send_message(r['buyer_id'],f"Продавец отклонил предложение по NFT «{r['gift']}».")
    except Exception: pass
    await q.answer('Отклонено.')

async def main():
    init_db(); await dp.start_polling(bot)

if __name__=='__main__': asyncio.run(main())

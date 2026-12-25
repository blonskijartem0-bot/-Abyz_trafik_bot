import logging, os
from decimal import Decimal
from pathlib import Path
from html import escape
from dotenv import load_dotenv
from telegram import Update, Message, Bot, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.constants import ChatMemberStatus
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ChatMemberHandler, ContextTypes, filters
from database import Database

BASE=Path(__file__).resolve().parent; load_dotenv(BASE/'.env')
# Токен навмисно не записаний у коді. Задай BOT_TOKEN у .env / Railway Variables.
BOT_TOKEN=os.getenv('BOT_TOKEN','9196947584:AAFI9aLlBeSWjn9Xr9LQCZmDSCdoO5lnPU4').strip()
ADMIN_ID=int(os.getenv('ADMIN_ID','1453927562'))
MODERATION_CHANNEL_ID=int(os.getenv('MODERATION_CHANNEL_ID','-1005909601539'))
PAYOUT_CHANNEL_ID=int(os.getenv('PAYOUT_CHANNEL_ID','-1002369774463') or '0')
SUPPORT_USERNAME=os.getenv('SUPPORT_USERNAME','@agronom_maga').lstrip('@')
MIN_WITHDRAWAL=Decimal(os.getenv('MIN_WITHDRAWAL','1.00')); REFERRAL_REWARD=Decimal(os.getenv('REFERRAL_REWARD','0.50'))
DB_PATH=os.getenv('DB_PATH',str(BASE/'data'/'bot.sqlite3'))
# === НАЛАШТУВАННЯ КАНАЛІВ ===
# ГОЛОВНИЙ КАНАЛ AGRO: бот створює персональні реферальні посилання ТІЛЬКИ тут.
AGRO_CHAT_ID=int(os.getenv('AGRO_CHAT_ID','-1003945477739'))  # ВСТАВ ID каналу Agro
AGRO_URL=os.getenv('AGRO_URL','https://t.me/+1FAJGWqbINw4ZjAy')  # Посилання на Agro
# ДОДАТКОВІ КАНАЛИ: бот НЕ створює для них реферальних посилань.
# Користувач підписується за звичайним посиланням і надсилає відеопідтвердження.
CHANNELS=[
 {'key':'mogtim','name':'Могтім','url':os.getenv('MOGTIM_URL','https://t.me/+4tFACZ3v8OY2YTli'),'reward':Decimal('1.00'),'mode':'video'},
 {'key':'gaidulyan','name':'Гайдулян','url':os.getenv('GAIDULYAN_URL','https://t.me/+GCejKaOUqstmZWYy'),'reward':Decimal('1.00'),'mode':'video'},
{'key':'pazany','name':'Пацани','url':os.getenv('PAZANY_URL','https://t.me/+Y7eVz3rFdTI2NzQy'),'reward':Decimal('0.50'),'mode':'video'}
]
logging.basicConfig(level=logging.INFO); log=logging.getLogger('agrotim'); db=Database(DB_PATH)

# Усі текстові відповіді бота надсилаються одним повідомленням: фото + підпис (caption).
BANNER_PATH = BASE / 'agrotim_banner.jpg'
_original_reply_text = Message.reply_text
_original_send_message = Bot.send_message

async def _reply_text_with_banner(self, text, *args, **kwargs):
    if not BANNER_PATH.is_file():
        log.error('Banner file not found: %s', BANNER_PATH)
        return await _original_reply_text(self, text, *args, **kwargs)
    kwargs.pop('disable_web_page_preview', None)
    kwargs.pop('link_preview_options', None)
    caption = str(text)
    if len(caption) > 1024:
        # Telegram limits photo captions to 1024 characters. Keep the full text
        # by sending the overflow separately only for unusually long admin reports.
        first, rest = caption[:1024], caption[1024:]
        sent = await self.reply_photo(photo=str(BANNER_PATH), caption=first, *args, **kwargs)
        await _original_send_message(self.get_bot(), chat_id=self.chat_id, text=rest,
                                     reply_to_message_id=sent.message_id)
        return sent
    return await self.reply_photo(photo=str(BANNER_PATH), caption=caption, *args, **kwargs)

async def _send_message_with_banner(self, chat_id, text, *args, **kwargs):
    if not BANNER_PATH.is_file():
        log.error('Banner file not found: %s', BANNER_PATH)
        return await _original_send_message(self, chat_id=chat_id, text=text, *args, **kwargs)
    kwargs.pop('disable_web_page_preview', None)
    kwargs.pop('link_preview_options', None)
    caption = str(text)
    if len(caption) > 1024:
        first, rest = caption[:1024], caption[1024:]
        sent = await self.send_photo(chat_id=chat_id, photo=str(BANNER_PATH), caption=first, *args, **kwargs)
        await _original_send_message(self, chat_id=chat_id, text=rest, reply_to_message_id=sent.message_id)
        return sent
    return await self.send_photo(chat_id=chat_id, photo=str(BANNER_PATH), caption=caption, *args, **kwargs)

Message.reply_text = _reply_text_with_banner
Bot.send_message = _send_message_with_banner
USER_MENU=ReplyKeyboardMarkup([[KeyboardButton('💰 Реферали для заробітку'),KeyboardButton('👤 Кабінет')],[KeyboardButton('👥 Запросити друга'),KeyboardButton('💳 Виведення')],[KeyboardButton('📜 Правила'),KeyboardButton('🆘 Підтримка')]],resize_keyboard=True)
ADMIN_MENU=ReplyKeyboardMarkup([[KeyboardButton('🛠 Адмінпанель'),KeyboardButton('💰 Реферали для заробітку')],[KeyboardButton('👤 Кабінет'),KeyboardButton('👥 Запросити друга')],[KeyboardButton('💳 Виведення'),KeyboardButton('📜 Правила')],[KeyboardButton('🆘 Підтримка')]],resize_keyboard=True)
def cash(x): return f'${Decimal(str(x)):.2f}'
def admin(uid): return uid==ADMIN_ID
AGRO_CHANNEL = {
 'key': 'agro',
 'name': 'Agro',
 'url': AGRO_URL,
 'chat_id': AGRO_CHAT_ID,
 'reward': REFERRAL_REWARD,
 'mode': 'auto',
}
def channel(key):
 if key == 'agro':
  return AGRO_CHANNEL
 return next((x for x in CHANNELS if x['key']==key),None)
def member_ok(m): return m.status in (ChatMemberStatus.MEMBER,ChatMemberStatus.ADMINISTRATOR,ChatMemberStatus.OWNER) or (m.status==ChatMemberStatus.RESTRICTED and getattr(m,'is_member',False))

async def start(update:Update,context:ContextTypes.DEFAULT_TYPE):
 u=update.effective_user; ref=None
 if context.args and context.args[0].startswith('ref_') and context.args[0][4:].isdigit(): ref=int(context.args[0][4:])
 new=db.register_user(u.id,u.username,u.first_name or '',u.last_name or '',ref)
 if new and ref and db.add_referral(ref,u.id,str(REFERRAL_REWARD)):
  try: await context.bot.send_message(ref,f'Новий користувач зареєструвався. Нараховано {cash(REFERRAL_REWARD)}.')
  except Exception: pass
 profile=db.user(u.id)
 if not profile.get('display_username'):
  kb=InlineKeyboardMarkup([[InlineKeyboardButton('📲 Надати мій @username',callback_data='register_username')]])
  return await update.message.reply_text('Для реєстрації натисни кнопку нижче. Бот автоматично отримає твій Telegram @username.',reply_markup=kb)
 await update.message.reply_text('Вітаю! Ти вже зареєстрований.',reply_markup=ADMIN_MENU if admin(u.id) else USER_MENU)

async def register_username(update:Update,context:ContextTypes.DEFAULT_TYPE):
 q=update.callback_query
 await q.answer()
 user=q.from_user
 if not user.username:
  return await q.message.reply_text('У тебе ще немає Telegram @username. Спочатку створи його в Telegram: Налаштування → Ім’я користувача, потім натисни кнопку ще раз.')
 value=user.username
 db.set_display_username(user.id,value)
 await q.message.reply_text(f'✅ Username підтверджено: @{escape(value)}')
 await q.message.reply_text('Реєстрацію завершено! Можеш користуватися ботом.',reply_markup=ADMIN_MENU if admin(user.id) else USER_MENU)

async def personal_invite(uid,ch,context):
 link=db.get_invite(uid,ch['key'])
 if link: return link
 inv=await context.bot.create_chat_invite_link(chat_id=ch['chat_id'],name=('@'+(db.user(uid).get('display_username') or db.user(uid).get('username') or f'user_{uid}'))[:32],creates_join_request=False)
 db.save_invite(uid,ch['key'],inv.invite_link); return inv.invite_link

async def offers(update,context):
 uid=update.effective_user.id
 lines=['💰 <b>Реферали для заробітку</b>','','Обери канал, підпишись і натисни перевірку:']
 buttons=[]
 for ch in CHANNELS:
  link=ch['url']
  if ch['key']=='agro':
   try: link=await personal_invite(uid,ch,context)
   except Exception: log.exception('Invite creation failed')
  lines.append(f"\n📢 <b>{escape(ch['name'])}</b> — <b>{cash(ch['reward'])}</b>")
  mode='автоматична перевірка' if ch['mode']=='auto' else 'перевірка за відеопідтвердженням'
  lines.append(f'Перевірка: {mode}.')
  buttons.append([InlineKeyboardButton(f"📢 {ch['name']} — {cash(ch['reward'])}",url=link)])
  buttons.append([InlineKeyboardButton(f"🔎 Перевірити {ch['name']}",callback_data=f"check:{ch['key']}")])
 await update.message.reply_text('\n'.join(lines),parse_mode='HTML',reply_markup=InlineKeyboardMarkup(buttons),disable_web_page_preview=True)

async def send_claim(context,user,ch,video=None):
 uname='@'+escape(user.username) if user.username else 'немає'
 text=f"🆕 <b>Заявка на підписку</b>\nКористувач: @{escape(db.user(user.id).get('display_username') or (user.username or 'не вказано'))}\nID: <code>{user.id}</code>\nКанал: {escape(ch['name'])}\nСума: {cash(ch['reward'])}"
 kb=InlineKeyboardMarkup([[InlineKeyboardButton('✅ Схвалити',callback_data=f"claim:yes:{user.id}:{ch['key']}"),InlineKeyboardButton('❌ Відхилити',callback_data=f"claim:no:{user.id}:{ch['key']}")]])
 await context.bot.send_message(MODERATION_CHANNEL_ID,text,parse_mode='HTML',reply_markup=kb)
 if video: await video.copy(chat_id=MODERATION_CHANNEL_ID)

async def check_sub(update,context):
 q=update.callback_query; await q.answer(); key=q.data.split(':',1)[1]; ch=channel(key)
 if not ch: return await q.message.reply_text('Канал не знайдено.')
 if ch['mode']=='auto':
  try: m=await context.bot.get_chat_member(ch['chat_id'],q.from_user.id)
  except Exception:
   log.exception('Membership check failed'); return await q.message.reply_text('Не вдалося перевірити. Бот має бути адміністратором Agrotim.')
  if not member_ok(m): return await q.message.reply_text('Підписку не знайдено. Підпишись і спробуй ще раз.')
 status=db.claim(q.from_user.id,key,str(ch['reward']))
 if status=='approved': return await q.message.reply_text('Ця підписка вже підтверджена.')
 if status!='pending': return await q.message.reply_text('Заявка вже обробляється.')
 if ch['mode']=='video':
  context.user_data['video_claim_key']=key
  return await q.message.reply_text(f"Для «{ch['name']}» надішли короткий запис екрана (близько 5 секунд), де видно твій @username і підписку. Запис зроби самостійно на своєму пристрої та надішли сюди як відео.")
 await send_claim(context,q.from_user,ch)
 await q.message.reply_text('Підписку знайдено. Заявку передано модератору.')

async def video_handler(update,context):
 key=context.user_data.pop('video_claim_key',None); ch=channel(key) if key else None
 if not ch or ch['mode']!='video': return await update.message.reply_text('Спочатку відкрий «Реферали для заробітку» і натисни перевірку біля потрібного додаткового каналу.')
 try: await send_claim(context,update.effective_user,ch,update.message)
 except Exception:
  log.exception('Video forwarding failed'); context.user_data['video_claim_key']=key
  return await update.message.reply_text('Не вдалося передати відео. Спробуй ще раз.')
 await update.message.reply_text('Відео передано модератору. Очікуй рішення.')

async def invite_join(update,context):
 cm=update.chat_member
 if not cm or cm.chat.id!=-1003945477739: return
 if member_ok(cm.old_chat_member) or not member_ok(cm.new_chat_member) or not cm.invite_link: return
 link=cm.invite_link.invite_link; ref=db.referrer_for_invite(link,'agro'); joined=cm.new_chat_member.user.id
 if db.record_invite_join('agro',link,joined,ref,str(REFERRAL_REWARD)):
  try: await context.bot.send_message(ref,f'🎉 Друг приєднався до Agrotim. Нараховано {cash(REFERRAL_REWARD)}.')
  except Exception: pass

async def account(update,context):
 uid=update.effective_user.id; s=db.stats(uid); u=db.user(uid)
 await update.message.reply_text(f"👤 <b>Кабінет</b>\nUsername: @{escape(u.get('display_username') or u.get('username') or 'не вказано')}\nID: <code>{uid}</code>\n\nДоступно: <b>{cash(s['available'])}</b>\nНа перевірці: {cash(s['pending'])}\nНараховано: {cash(s['earned'])}\nЗапрошено друзів: {s['referrals']}",parse_mode='HTML')
async def invite_friend(update,context):
 ch=channel('agro')
 try: link=await personal_invite(update.effective_user.id,ch,context)
 except Exception as e:
  log.exception('Personal invite failed')
  return await update.message.reply_text(
   'Не вдалося створити посилання на Agro. Перевір правильність AGRO_CHAT_ID, '
   'права адміністратора та дозвіл «Запрошувати користувачів». '
   f'Технічна помилка: {type(e).__name__}: {e}'
  )
 s=db.stats(update.effective_user.id)
 await update.message.reply_text(f"Твоє персональне посилання на Agro:\n{link}\n\nЗапрошено друзів: {s['referrals']}\nВинагорода за реальне приєднання: {cash(REFERRAL_REWARD)}",disable_web_page_preview=True)

async def withdraw(update,context):
 # Перед кожною заявкою повторно перевіряємо підписку на головний канал Agro.
 try:
  if not member_ok(await context.bot.get_chat_member(AGRO_CHAT_ID,update.effective_user.id)):
   return await update.message.reply_text('Для подання заявки потрібно бути підписаним на головний канал Agro.')
 except Exception:
  log.exception('Agro membership check before payout failed')
  return await update.message.reply_text('Не вдалося перевірити підписку на Agro. Переконайся, що бот є адміністратором каналу.')
 missing=[c['name'] for c in CHANNELS if c['mode']=='video' and c['key'] not in db.approved_claims(update.effective_user.id)]
 if missing:
  return await update.message.reply_text('Спочатку підтверди підписку відео на додаткові канали: '+', '.join(missing)+'. Відкрий «Реферали для заробітку».')
 if db.stats(update.effective_user.id)['available']<MIN_WITHDRAWAL: return await update.message.reply_text(f"Мінімальна виплата — {cash(MIN_WITHDRAWAL)}. Доступно: {cash(db.stats(update.effective_user.id)['available'])}.")
 kb=InlineKeyboardMarkup([[InlineKeyboardButton('TRC20',callback_data='payout_method:TRC20'),InlineKeyboardButton('Картка',callback_data='payout_method:Картка')]])
 await update.message.reply_text('Обери спосіб виплати:',reply_markup=kb)
async def payout_method(update,context):
 q=update.callback_query; await q.answer(); context.user_data['payout_method']=q.data.split(':',1)[1]; context.user_data['await_payout']=True
 prompt=('Надішли адресу USDT-гаманця в мережі TRON (TRC20). Не надсилай seed-фразу чи приватний ключ.' if context.user_data['payout_method']=='TRC20' else 'Надішли номер банківської картки. Не надсилай CVV/CVC, PIN, паролі або SMS-коди.')
 await q.message.reply_text(prompt)

async def admin_cmd(update,context):
 if not admin(update.effective_user.id): return
 s=db.global_stats(); kb=InlineKeyboardMarkup([[InlineKeyboardButton('👥 Користувачі',callback_data='adm:users')],[InlineKeyboardButton('🔗 Переходи за посиланнями',callback_data='adm:joins')],[InlineKeyboardButton('🧾 Заявки підписок',callback_data='adm:claims')],[InlineKeyboardButton('💳 Заявки виплат',callback_data='adm:payouts')]])
 await update.message.reply_text(f"🛠 <b>Адмінпанель</b>\nКористувачів: {s['users']}\nПідписок на перевірці: {s['claims']}\nВиплат на перевірці: {s['payouts']}",parse_mode='HTML',reply_markup=kb)

async def admin_cb(update,context):
 q=update.callback_query
 if not admin(q.from_user.id): return await q.answer('Немає доступу.',show_alert=True)
 await q.answer(); p=q.data.split(':')
 if p[0]=='claim':
  action,uid,key=p[1],int(p[2]),p[3]; ch=channel(key)
  if not ch: return
  if action=='yes' and ch['mode']=='auto':
   try:
    if not member_ok(await context.bot.get_chat_member(ch['chat_id'],uid)): return await q.message.reply_text('Не схвалено: підписка зараз не підтверджується.')
   except Exception: return await q.message.reply_text('Не вдалося повторно перевірити підписку.')
  ok=db.review_claim(uid,key,'approved' if action=='yes' else 'rejected')
  if ok:
   await context.bot.send_message(uid,f"{'✅ Схвалено' if action=='yes' else '❌ Відхилено'} заявку на {ch['name']}"+(f". Нараховано {cash(ch['reward'])}." if action=='yes' else '. Можеш подати повторно.'))
   await q.message.reply_text('Готово.')
  else: await q.message.reply_text('Заявка вже оброблена.')
 elif p[0]=='pay':
  r=db.review_payout(int(p[2]),'paid' if p[1]=='paid' else 'rejected')
  if r:
   await context.bot.send_message(r['user_id'],f"Заявку на виплату №{r['id']} оброблено: {r['status']}."); await q.message.reply_text('Статус оновлено.')
  else: await q.message.reply_text('Заявка вже оброблена.')
 elif p[0]=='adm':
  if p[1]=='users':
   rows=db.users()
   if not rows: return await q.message.reply_text('Поки немає користувачів.')
   for x in rows:
    label=('@'+(x.get('display_username') or x.get('username') or str(x['user_id'])))[:45]
    kb=InlineKeyboardMarkup([[InlineKeyboardButton(f'👤 {label}',callback_data=f"adm:user:{x['user_id']}")]])
    await q.message.reply_text(f"{escape(label)} | ID: {x['user_id']}",reply_markup=kb)
  elif p[1]=='user' and len(p)>2:
   uid=int(p[2]); detail=db.admin_user_detail(uid)
   if not detail: return await q.message.reply_text('Користувача не знайдено.')
   u=detail['user']; st=detail['stats']
   agro='не перевірено'
   try:
    m=await context.bot.get_chat_member(AGRO_CHAT_ID,uid)
    agro='підписаний' if member_ok(m) else 'не підписаний'
   except Exception: agro='не вдалося перевірити (перевір права бота)'
   lines=[f"👤 <b>Користувач</b>",f"Username: @{escape(u.get('display_username') or u.get('username') or '—')}",f"ID: <code>{uid}</code>",f"\n💰 <b>Заробіток</b>",f"Усього нараховано: {cash(st['earned'])}",f"Доступно: {cash(st['available'])}",f"На перевірці: {cash(st['pending'])}",f"Запрошено друзів: {detail['referrals']}",f"\n📢 <b>Підписки</b>",f"Agro: {agro}"]
   if detail['claims']:
    for claim in detail['claims']:
     ch=channel(claim['channel_key']); cname=ch['name'] if ch else claim['channel_key']
     status={'approved':'підтверджено відео/модератором','pending':'очікує перевірки','rejected':'відхилено'}.get(claim['status'],claim['status'])
     lines.append(f"{escape(cname)}: {status} ({cash(claim['reward'])})")
   else: lines.append('Додаткові канали: заявок ще немає.')
   await q.message.reply_text('\n'.join(lines),parse_mode='HTML')
  elif p[1]=='joins':
   rows=db.invite_join_history(100)
   if not rows: return await q.message.reply_text('Поки немає зафіксованих переходів.')
   lines=['🔗 <b>Останні переходи за реферальними посиланнями</b>']
   for x in rows:
    joined='@'+(x.get('joined_name') or x.get('joined_tg_username') or 'без_username')
    refname='@'+(x.get('referrer_name') or x.get('referrer_tg_username') or 'невідомо')
    lines.append(f"\n• Канал: {escape(x['channel_key'])}\nКористувач: {escape(joined)} (ID {x['joined_user_id']})\nЗапросив: {escape(refname)} (ID {x['referrer_id']})\nПосилання: {escape(x['invite_url'])}\nДата: {escape(x['created_at'])}")
   await q.message.reply_text('\n'.join(lines),parse_mode='HTML',disable_web_page_preview=True)
  elif p[1]=='claims':
   rows=db.pending_claims()
   if not rows: return await q.message.reply_text('Немає заявок.')
   for x in rows:
    ch=channel(x['channel_key']); name=ch['name'] if ch else x['channel_key']; kb=InlineKeyboardMarkup([[InlineKeyboardButton('✅ Схвалити',callback_data=f"claim:yes:{x['user_id']}:{x['channel_key']}"),InlineKeyboardButton('❌ Відхилити',callback_data=f"claim:no:{x['user_id']}:{x['channel_key']}")]])
    await q.message.reply_text(f"ID {x['user_id']} | {name} | {cash(x['reward'])}",reply_markup=kb)
  elif p[1]=='payouts':
   rows=db.pending_payouts()
   if not rows: return await q.message.reply_text('Немає заявок.')
   for x in rows:
    kb=InlineKeyboardMarkup([[InlineKeyboardButton('✅ Виплачено',callback_data=f"pay:paid:{x['id']}"),InlineKeyboardButton('❌ Відхилити',callback_data=f"pay:reject:{x['id']}")]])
    await q.message.reply_text(f"№{x['id']} | ID {x['user_id']} | {cash(x['amount'])} | {x['method']}\n{x['details']}",reply_markup=kb)

async def text_handler(update,context):
 t=(update.message.text or '').strip(); uid=update.effective_user.id
 if context.user_data.pop('await_payout',False):
  method=context.user_data.pop('payout_method','')
  if not PAYOUT_CHANNEL_ID: return await update.message.reply_text('Виплати ще не налаштовані: додай PAYOUT_CHANNEL_ID у Railway Variables.')
  if len(t)<8 or len(t)>120: return await update.message.reply_text('Перевір реквізити та створи заявку повторно.')
  amount=db.stats(uid)['available']
  try: pid=db.new_payout(uid,amount,method,t)
  except ValueError: return await update.message.reply_text('Недостатньо коштів для виплати.')
  await update.message.reply_text(f'Заявку №{pid} на {cash(amount)} створено.')
  u=update.effective_user; kb=InlineKeyboardMarkup([[InlineKeyboardButton('✅ Виплачено',callback_data=f'pay:paid:{pid}'),InlineKeyboardButton('❌ Відхилити',callback_data=f'pay:reject:{pid}')]])
  await context.bot.send_message(PAYOUT_CHANNEL_ID,f"💳 <b>Виплата №{pid}</b>\nUsername: @{escape(db.user(uid).get('display_username') or u.username or '—')}\nID: <code>{uid}</code>\n@{escape(u.username or '—')}\nСума: {cash(amount)}\nМетод: {escape(method)}\nРеквізити: <code>{escape(t)}</code>",parse_mode='HTML',reply_markup=kb); return
 if t=='💰 Реферали для заробітку': return await offers(update,context)
 if t=='👤 Кабінет': return await account(update,context)
 if t=='👥 Запросити друга': return await invite_friend(update,context)
 if t=='💳 Виведення': return await withdraw(update,context)
 if t=='🛠 Адмінпанель': return await admin_cmd(update,context)
 if t=='🆘 Підтримка': return await update.message.reply_text(f'З допомогою або неполадками пиши: @{SUPPORT_USERNAME}')
 if t=='📜 Правила': return await update.message.reply_text('Правила:\n1. Участь добровільна, без спаму.\n2. Оплачуються лише реальні підписки після перевірки.\n3. Підписка має залишатися активною до завершення перевірки.\n4. Самореферали й накрутка не оплачуються.\n5. Для кожного додаткового каналу (Могтім, Гайдулян тощо) потрібне відеопідтвердження модератору.\n6. Виплати обробляються вручну.\n7. Не надсилай CVV, PIN, паролі, коди чи seed-фрази.')

async def errors(update,context): log.exception('Bot error',exc_info=context.error)
def main():
 if not BOT_TOKEN: raise RuntimeError('BOT_TOKEN не заданий у Railway Variables. Не вставляй токен у код.')
 if not BANNER_PATH.is_file(): raise RuntimeError(f'Не знайдено банер: {BANNER_PATH.name}. Додай agrotim_banner.jpg поруч із файлом бота.')
 Path(DB_PATH).parent.mkdir(parents=True,exist_ok=True)
 app=Application.builder().token(BOT_TOKEN).build()
 app.add_handler(CommandHandler('start',start)); app.add_handler(CommandHandler('admin',admin_cmd))
 app.add_handler(CallbackQueryHandler(register_username,pattern=r'^register_username$'))
 app.add_handler(CallbackQueryHandler(check_sub,pattern=r'^check:'))
 app.add_handler(CallbackQueryHandler(payout_method,pattern=r'^payout_method:'))
 app.add_handler(CallbackQueryHandler(admin_cb,pattern=r'^(claim:|pay:|adm:)'))
 app.add_handler(ChatMemberHandler(invite_join,ChatMemberHandler.CHAT_MEMBER))
 app.add_handler(MessageHandler(filters.VIDEO,video_handler))
 app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text_handler))
 app.add_error_handler(errors); app.run_polling(allowed_updates=['message','callback_query','chat_member'])
if __name__=='__main__': main()

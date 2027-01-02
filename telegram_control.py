# RA7 Telegram owner panel. The first owner is claimed with RA7_OWNER_SETUP_KEY.
import os
import json
import asyncio
import threading
from pathlib import Path

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters,
)

DATA_PATH = Path(os.getenv('RA7_CONTROL_DATA', 'ra7_control.json'))
ACCOUNTS_PATH = Path(os.getenv('RA7_ACCOUNTS_FILE', 'ra7_accounts.json'))
_DATA_LOCK = threading.RLock()
_ACCOUNT_THREADS = {}
_RUNTIME = {}


def _read_data():
    try:
        data = json.loads(DATA_PATH.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('invalid data')
    except FileNotFoundError:
        data = {}
    except Exception:
        data = {}
    data.setdefault('owner_id', None)
    data.setdefault('enabled_users', [])
    return data


def _write_data(data):
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_PATH.with_suffix(DATA_PATH.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(DATA_PATH)


def _read_accounts():
    try:
        rows = json.loads(ACCOUNTS_PATH.read_text(encoding='utf-8'))
        return rows if isinstance(rows, list) else []
    except FileNotFoundError:
        return []
    except Exception:
        return []


def _save_account(uid, password):
    with _DATA_LOCK:
        rows = _read_accounts()
        for row in rows:
            if str(row.get('id')) == str(uid):
                row['password'] = password
                break
        else:
            rows.append({'id': str(uid), 'password': password})
        ACCOUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = ACCOUNTS_PATH.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(ACCOUNTS_PATH)


def _is_owner(user_id):
    return str(_read_data().get('owner_id')) == str(user_id)


def report_owner_error(bot_name, source, exc):
    """Send uncaught runtime errors to the configured Telegram owner."""
    try:
        owner_id = _read_data().get('owner_id')
        loop = _RUNTIME.get('telegram_loop')
        app = _RUNTIME.get('telegram_app')
        if not owner_id or not loop or not app or loop.is_closed():
            print(f'[OWNER-ERROR] {bot_name} | {source} | {type(exc).__name__}: {exc}', flush=True)
            return False
        detail = str(exc) or repr(exc)
        message = (
            '🚨 <b>RA7 CONTROL — خطأ في البوت</b>\\n'
            f'🤖 <b>البوت:</b> <code>{str(bot_name)[:100]}</code>\\n'
            f'📍 <b>المكان:</b> {str(source)[:120]}\\n'
            f'⚠️ <b>الخطأ:</b> <code>{type(exc).__name__}</code>\\n'
            f'📝 <b>التفاصيل:</b> <code>{detail[:2500]}</code>'
        )
        future = asyncio.run_coroutine_threadsafe(
            app.bot.send_message(chat_id=int(owner_id), text=message, parse_mode='HTML'),
            loop,
        )
        # Do not block a game worker waiting for Telegram delivery.
        future.add_done_callback(
            lambda done: print(f'[OWNER-ERROR] delivery failed: {done.exception()}', flush=True)
            if done.exception() else None
        )
        return True
    except Exception as send_exc:
        print(f'[OWNER-ERROR] notification failed: {type(send_exc).__name__}: {send_exc}', flush=True)
        return False


def _is_allowed(user_id):
    data = _read_data()
    return _is_owner(user_id) or str(user_id) in {str(x) for x in data.get('enabled_users', [])}


def _main_keyboard(owner=False):
    rows = [
        [InlineKeyboardButton('➕ إضافة حساب لعبة', callback_data='account_add')],
        [InlineKeyboardButton('👥 حسابات اللعبة', callback_data='accounts_list'),
         InlineKeyboardButton('📊 حالة الحسابات', callback_data='accounts_status')],
        [InlineKeyboardButton('🤝 إرسال طلب صداقة', callback_data='friend_select')],
    ]
    if owner:
        rows.extend([
            [InlineKeyboardButton('🔓 تفعيل مستخدم', callback_data='user_enable'),
             InlineKeyboardButton('🔒 إلغاء تفعيل', callback_data='user_disable')],
            [InlineKeyboardButton('👑 معلومات المالك', callback_data='owner_info')],
            [InlineKeyboardButton('🧪 تشخيص الأخطاء — كل البوتات', callback_data='diagnostics')],
        ])
    rows.append([InlineKeyboardButton('🔄 تحديث', callback_data='refresh')])
    return InlineKeyboardMarkup(rows)


async def _deny(update):
    if update.callback_query:
        await update.callback_query.answer('غير مصرح لك باستخدام اللوحة.', show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text('⛔ هذه اللوحة خاصة بالمستخدمين المفعّلين فقط.')


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    data = _read_data()
    if not data.get('owner_id'):
        await update.effective_message.reply_text(
            '🔐 لوحة RA7 CONTROL غير مهيأة بعد. المالك الأول يثبت نفسه باستخدام /claim ومفتاح الإعداد الموجود في متغير RA7_OWNER_SETUP_KEY.'
        )
        return
    if not _is_allowed(user_id):
        await _deny(update)
        return
    await update.effective_message.reply_text(
        '🔥 RA7 CONTROL\nاختر العملية المطلوبة:',
        reply_markup=_main_keyboard(_is_owner(user_id)),
    )


async def claim_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != 'private':
        await update.effective_message.reply_text('استخدم أمر تهيئة المالك في الخاص فقط.')
        return
    user_id = update.effective_user.id
    setup_key = os.getenv('RA7_OWNER_SETUP_KEY', '').strip()
    if not setup_key:
        await update.effective_message.reply_text('⛔ لم يتم إعداد RA7_OWNER_SETUP_KEY في متغيرات الاستضافة.')
        return
    supplied = context.args[0] if context.args else ''
    with _DATA_LOCK:
        data = _read_data()
        if data.get('owner_id'):
            await update.effective_message.reply_text('⛔ تم تعيين المالك مسبقاً. لا يمكن المطالبة بالملكية مرة أخرى.')
            return
        if not supplied or supplied != setup_key:
            await update.effective_message.reply_text('❌ مفتاح الإعداد غير صحيح. استخدم /claim مفتاح_الإعداد في الخاص.')
            return
        data['owner_id'] = str(user_id)
        _write_data(data)
    try:
        await update.effective_message.delete()
    except Exception:
        pass
    await update.effective_chat.send_message('👑 تم تعيينك مالكاً رئيسياً. احتفظ بمفتاح الإعداد ولا تشاركه.', reply_markup=_main_keyboard(True))


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    if not _is_allowed(uid):
        await _deny(update)
        return
    owner = _is_owner(uid)
    action = q.data
    if action == 'refresh':
        await q.edit_message_text('🔥 RA7 CONTROL\nاختر العملية المطلوبة:', reply_markup=_main_keyboard(owner))
    elif action == 'diagnostics':
        if not owner:
            await _deny(update); return
        clients = _RUNTIME.get('connected_clients', {})
        lock = _RUNTIME.get('connected_clients_lock')
        if lock:
            with lock:
                rows = list(clients.items())
        else:
            rows = list(clients.items())
        account_threads = _ACCOUNT_THREADS
        lines = [
            '🧪 <b>تقرير تشخيص RA7 CONTROL</b>',
            f'📦 عدد الحسابات المسجلة في الذاكرة: <b>{len(rows)}</b>',
            f'🤖 خيط تيليجرام: <b>{"يعمل" if _RUNTIME.get("telegram_loop") and not _RUNTIME["telegram_loop"].is_closed() else "غير جاهز"}</b>',
            '',
        ]
        if not rows:
            lines.append('لا توجد حسابات لعبة محملة حالياً.')
        for key, client in rows[:80]:
            name = str(getattr(client, 'Name', None) or f'Bot-{str(key)[-4:]}')
            game_event = getattr(client, 'game_connected', None)
            online_event = getattr(client, 'online_connected', None)
            game_ok = bool(game_event and game_event.is_set())
            online_ok = bool(online_event and online_event.is_set())
            sock = getattr(client, 'CliEnts', None)
            sock2 = getattr(client, 'CliEnts2', None)
            try:
                socket1 = 'مفتوح' if sock and sock.fileno() >= 0 else 'مغلق'
            except Exception:
                socket1 = 'غير معروف'
            try:
                socket2 = 'مفتوح' if sock2 and sock2.fileno() >= 0 else 'مغلق'
            except Exception:
                socket2 = 'غير معروف'
            worker = account_threads.get(str(key))
            worker_state = 'يعمل' if worker and worker.is_alive() else 'متوقف/غير مسجل'
            last_error = str(getattr(client, 'last_error', '') or 'لا يوجد خطأ مسجل')
            last_command = str(getattr(client, 'InPuTMsG', '') or 'لا يوجد')
            lines.extend([
                f'🤖 <b>{name}</b> | UID: <code>{key}</code>',
                f'🧵 عامل الحساب: {worker_state}',
                f'🎮 اتصال اللعبة: {"🟢 متصل" if game_ok else "🔴 غير متصل"} | Socket: {socket1}',
                f'🌐 الاتصال الثانوي: {"🟢 متصل" if online_ok else "🔴 غير متصل"} | Socket: {socket2}',
                f'⌨️ آخر أمر ظاهر: <code>{last_command[:180]}</code>',
                f'⚠️ آخر خطأ: <code>{last_error[:700]}</code>',
                '',
            ])
        report = '\n'.join(lines)
        # Telegram limits messages to 4096 characters.
        for start in range(0, len(report), 3900):
            await q.message.reply_text(report[start:start + 3900], parse_mode='HTML')
        return
    elif action == 'owner_info':
        if not owner:
            await _deny(update); return
        data = _read_data()
        await q.edit_message_text(f"👑 المالك الرئيسي: <code>{data['owner_id']}</code>\nالمستخدمون المفعّلون: {len(data.get('enabled_users', []))}", parse_mode='HTML', reply_markup=_main_keyboard(True))
    elif action in ('user_enable', 'user_disable'):
        if not owner:
            await _deny(update); return
        context.user_data['awaiting'] = action
        await q.message.reply_text('أرسل Telegram ID للمستخدم الآن:')
    elif action == 'account_add':
        if not owner:
            await _deny(update); return
        context.user_data['awaiting'] = 'account_uid'
        await q.message.reply_text('أرسل UID حساب Free Fire:')
    elif action == 'accounts_list':
        rows = _read_accounts()
        if not rows:
            msg = 'لا توجد حسابات محفوظة بعد.'
        else:
            msg = '📋 الحسابات المحفوظة:\n' + '\n'.join(f"• {r.get('id')}" for r in rows[:100])
        await q.edit_message_text(msg, reply_markup=_main_keyboard(owner))
    elif action == 'accounts_status':
        clients = _RUNTIME.get('connected_clients', {})
        lock = _RUNTIME.get('connected_clients_lock')
        if lock:
            with lock:
                rows = list(clients.items())
        else:
            rows = list(clients.items())
        lines = []
        for key, client in rows[:100]:
            game_ok = bool(getattr(getattr(client, 'game_connected', None), 'is_set', lambda: False)())
            online_ok = bool(getattr(getattr(client, 'online_connected', None), 'is_set', lambda: False)())
            online = game_ok and online_ok
            lines.append(f"• {key}: {'🟢 متصل' if online else '🔴 غير متصل / يعيد الاتصال'}")
        await q.edit_message_text('📊 حالة الحسابات:\n' + ('\n'.join(lines) if lines else 'لا توجد حسابات قيد التشغيل.'), reply_markup=_main_keyboard(owner))
    elif action == 'friend_select':
        clients = _RUNTIME.get('connected_clients', {})
        lock = _RUNTIME.get('connected_clients_lock')
        if lock:
            with lock:
                rows = list(clients.items())
        else:
            rows = list(clients.items())
        def _friend_ready(client):
            game_event = getattr(client, 'game_connected', None)
            online_event = getattr(client, 'online_connected', None)
            if not (game_event and game_event.is_set() and online_event and online_event.is_set()
                    and getattr(client, 'JwT_ToKen', None)):
                return False
            for attr in ('CliEnts', 'CliEnts2'):
                sock = getattr(client, attr, None)
                try:
                    if sock is None or sock.fileno() < 0:
                        return False
                except Exception:
                    return False
            return True
        rows = [(k, c) for k, c in rows if _friend_ready(c)]
        if not rows:
            await q.edit_message_text('❌ لا يوجد حساب متصل فعلياً داخل اللعبة لإرسال طلب الصداقة.', reply_markup=_main_keyboard(owner)); return
        buttons = [[InlineKeyboardButton(f"🎮 {getattr(c, 'Name', k)} — {k}", callback_data=f'friend_account:{k}')] for k, c in rows[:50]]
        await q.edit_message_text('اختر الحساب الذي سيرسل طلب الصداقة:', reply_markup=InlineKeyboardMarkup(buttons))
    elif action.startswith('friend_account:'):
        account_id = action.split(':', 1)[1]
        context.user_data['friend_account'] = account_id
        context.user_data['awaiting'] = 'friend_target'
        await q.message.reply_text('أرسل UID اللاعب الذي تريد إرسال طلب الصداقة إليه:')


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type != 'private' or not _is_allowed(update.effective_user.id):
        return
    value = (update.effective_message.text or '').strip()
    owner = _is_owner(update.effective_user.id)
    if value.lower().strip() in ('@help', 'help', 'مساعدة'):
        await update.effective_message.reply_text(
            '🔥 RA7 CONTROL — المساعدة\\n'
            '/start — فتح لوحة التحكم\\n'
            '@help — عرض هذه المساعدة\\n'
            '➕ إضافة حساب لعبة: من زر إضافة حساب لعبة\\n'
            '🤝 طلب صداقة: اختر الحساب أولاً ثم أرسل UID اللاعب\\n'
            '🧪 تشخيص الأخطاء: للمالك فقط',
            reply_markup=_main_keyboard(owner),
        )
        return
    waiting = context.user_data.get('awaiting')
    if not waiting:
        return
    if waiting in ('user_enable', 'user_disable'):
        if not owner:
            context.user_data.pop('awaiting', None); return
        if not value.isdigit():
            await update.effective_message.reply_text('❌ أرسل Telegram ID رقمي صحيح.'); return
        with _DATA_LOCK:
            data = _read_data()
            users = {str(x) for x in data.get('enabled_users', [])}
            if waiting == 'user_enable': users.add(value)
            else: users.discard(value)
            data['enabled_users'] = sorted(users)
            _write_data(data)
        context.user_data.pop('awaiting', None)
        await update.effective_message.reply_text('✅ تم تحديث الصلاحية.', reply_markup=_main_keyboard(True))
        return
    if waiting == 'account_uid':
        if not owner or not value.isdigit():
            await update.effective_message.reply_text('❌ UID غير صحيح أو لا تملك صلاحية إضافة الحساب.'); return
        context.user_data['new_account_uid'] = value
        context.user_data['awaiting'] = 'account_password'
        await update.effective_message.reply_text('أرسل كلمة مرور الحساب. سيتم حذف رسالة كلمة المرور بعد استلامها إن أمكن:')
        return
    if waiting == 'account_password':
        if not owner:
            context.user_data.pop('awaiting', None); return
        uid = context.user_data.get('new_account_uid')
        password = value
        try:
            await update.effective_message.delete()
        except Exception:
            pass
        context.user_data.pop('awaiting', None)
        context.user_data.pop('new_account_uid', None)
        await update.effective_chat.send_message('⏳ جاري تسجيل الدخول وتشغيل الحساب...')
        try:
            starter = _RUNTIME['start_account']
            ok, info = await asyncio.to_thread(starter, uid, password)
            if not ok:
                await update.effective_chat.send_message(f'❌ تعذر تشغيل الحساب: {info}')
                return
            _save_account(uid, password)
            await update.effective_chat.send_message(
                f"✅ تم قبول الحساب وإضافته.\nUID: <code>{uid}</code>\nالاسم: <b>{info}</b>\nسيستمر بمحاولة الاتصال وفق آلية المشروع الأصلية.",
                parse_mode='HTML', reply_markup=_main_keyboard(True),
            )
        except Exception as exc:
            await update.effective_chat.send_message(f'❌ فشل تشغيل الحساب: {type(exc).__name__}: {exc}')
        return
    if waiting == 'friend_target':
        account_id = context.user_data.get('friend_account')
        context.user_data.pop('awaiting', None)
        context.user_data.pop('friend_account', None)
        if not value.isdigit():
            await update.effective_message.reply_text('❌ UID اللاعب يجب أن يكون أرقاماً فقط.'); return
        clients = _RUNTIME.get('connected_clients', {})
        client = clients.get(account_id)
        if not client or not getattr(client, 'JwT_ToKen', None):
            await update.effective_message.reply_text('❌ الحساب المختار غير متصل حالياً.'); return
        game_event = getattr(client, 'game_connected', None)
        online_event = getattr(client, 'online_connected', None)
        try:
            sockets_ready = all(
                getattr(client, attr, None) is not None
                and getattr(client, attr).fileno() >= 0
                for attr in ('CliEnts', 'CliEnts2')
            )
        except Exception:
            sockets_ready = False
        if not (game_event and game_event.is_set() and online_event and online_event.is_set() and sockets_ready):
            await update.effective_message.reply_text('❌ الحساب المختار فقد الاتصال داخل اللعبة. أعد تشغيله ثم جرّب مجدداً.')
            return
        try:
            ok, result = await asyncio.to_thread(_RUNTIME['send_friend'], value, client.JwT_ToKen, getattr(client, 'AccounT_Uid', None) or getattr(client, 'id', account_id))
            await update.effective_message.reply_text(('✅ ' if ok else '❌ ') + str(result), reply_markup=_main_keyboard(owner))
        except Exception as exc:
            await update.effective_message.reply_text(f'❌ تعذر إرسال الطلب: {exc}')


def start_telegram_control(xclf_class, connected_clients, connected_clients_lock, send_friend_request, run_async):
    token = os.getenv('RA7_TELEGRAM_TOKEN', '').strip()
    if not token:
        print('[Telegram] RA7_TELEGRAM_TOKEN غير مضبوط؛ تم تخطي لوحة Telegram.')
        return None

    def start_account(uid, password):
        import time
        account_key = str(uid)

        def game_session_started(client):
            # The primary game/chat handshake is the real login milestone.
            # The secondary Online socket reconnects independently and must not
            # cause a valid game session to be rejected by the Telegram panel.
            event = getattr(client, 'game_connected', None)
            sock = getattr(client, 'CliEnts', None)
            secondary = getattr(client, 'secondary_thread', None)
            try:
                socket_ready = sock is not None and sock.fileno() >= 0
            except Exception:
                socket_ready = False
            # The primary game/chat socket is the required login milestone.
            # The secondary online socket reconnects independently and must not block account activation.
            return bool(event and event.is_set() and socket_ready)

        with connected_clients_lock:
            client = connected_clients.get(account_key)

        if client and game_session_started(client):
            return True, getattr(client, 'Name', account_key)

        # Reuse an existing login worker instead of creating a duplicate.
        thread = _ACCOUNT_THREADS.get(account_key)
        if thread and thread.is_alive():
            deadline = time.time() + 60
            while time.time() < deadline:
                with connected_clients_lock:
                    client = connected_clients.get(account_key)
                if client and game_session_started(client):
                    return True, getattr(client, 'Name', account_key)
                time.sleep(0.5)
            return False, 'تم تسجيل الدخول لكن اتصال اللعبة الأساسي لم يكتمل خلال المهلة.'

        def worker():
            try:
                xclf_class(account_key, password)
            except Exception as exc:
                print(f'[Telegram account {uid}] {type(exc).__name__}: {exc}', flush=True)
                with connected_clients_lock:
                    failed_client = connected_clients.get(account_key)
                bot_name = getattr(failed_client, 'Name', f'Bot-{str(uid)[-4:]}')
                report_owner_error(bot_name, f'تشغيل حساب اللعبة UID {uid}', exc)

        thread = threading.Thread(target=worker, name=f'ra7-account-{uid}', daemon=True)
        thread.start()
        _ACCOUNT_THREADS[account_key] = thread
        deadline = time.time() + 60
        while time.time() < deadline:
            with connected_clients_lock:
                client = connected_clients.get(account_key)
            if client and game_session_started(client):
                return True, getattr(client, 'Name', account_key)
            if not thread.is_alive():
                break
            time.sleep(0.5)
        return False, 'لم يكتمل تسجيل دخول اللعبة الأساسي خلال المهلة؛ لم يتم حفظ الحساب.'

    _RUNTIME.update({
        'connected_clients': connected_clients,
        'connected_clients_lock': connected_clients_lock,
        'start_account': start_account,
        'send_friend': lambda target, token, author_uid=None: run_async(send_friend_request(target, token, author_uid)),
    })

    app = Application.builder().token(token).build()
    _RUNTIME['telegram_app'] = app
    app.add_handler(CommandHandler('start', start_cmd))
    app.add_handler(CommandHandler('claim', claim_cmd))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler))

    async def _telegram_error_handler(update, context):
        exc = context.error or RuntimeError('Unknown Telegram handler error')
        user = getattr(update, 'effective_user', None) if update else None
        source = f'Telegram handler / user {getattr(user, "id", "unknown")}'
        report_owner_error('Telegram Control Bot', source, exc)

    app.add_error_handler(_telegram_error_handler)

    # run_polling must have an event loop in the polling thread.
    # Without this, newer Python versions can terminate the thread before
    # it starts receiving /start updates, while the game-account threads keep running.
    def _polling_worker():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        _RUNTIME['telegram_loop'] = loop
        try:
            app.run_polling(drop_pending_updates=True, stop_signals=())
        except Exception as exc:
            import traceback
            print(f'[Telegram] Polling stopped: {type(exc).__name__}: {exc}', flush=True)
            report_owner_error('Telegram Control Bot', 'تشغيل استقبال رسائل تيليجرام (Polling)', exc)
            traceback.print_exc()
        finally:
            try:
                if not loop.is_closed():
                    loop.close()
            except Exception:
                pass

    thread = threading.Thread(target=_polling_worker, name='ra7-telegram-control', daemon=True)
    thread.start()
    print('[Telegram] لوحة RA7 CONTROL بدأت؛ polling thread initialized.', flush=True)
    return thread

"""Private Telegram command menu; runs independently of browser checks."""
import json
import os
import time
from threading import Thread
from urllib.request import Request, urlopen

COMMANDS = {
    'tracking': 'See what is tracked',
    'add': 'Add a title search: /add phrase',
    'remove': 'Remove a title search: /remove phrase',
    'settings': 'Manage tracking categories and Skyzone budget',
    'matches': 'Latest matching items',
    'pcs': 'Mini PC matches',
    'goggles': 'Skyzone goggles matches',
    'check': 'Run a marketplace check now',
    'status': 'Tracker health and next check',
    'help': 'Show menu commands',
}

def api(method, **params):
    url = 'https://api.telegram.org/bot' + os.environ['TELEGRAM_BOT_TOKEN'] + '/' + method
    with urlopen(Request(url, data=json.dumps(params).encode(),
                        headers={'Content-Type':'application/json'}), timeout=12) as response:
        payload = json.load(response)
    if not payload.get('ok'):
        raise RuntimeError('Telegram operation failed')
    return payload['result']

def authorized_command(update, chat_id, username):
    msg = update.get('message', {})
    chat = msg.get('chat', {})
    if chat.get('type') != 'private' or chat.get('id') != chat_id or msg.get('from', {}).get('id') != chat_id:
        return None
    if not isinstance(msg.get('date'), int) or msg['date'] < time.time() - 300:
        return None
    text = msg.get('text', '').strip().split()
    if not text or not text[0].startswith('/'):
        return None
    command, _, target = text[0][1:].partition('@')
    if target and target.casefold() != username.casefold():
        return None
    return ' '.join([command,*text[1:]]) if command in COMMANDS or command == 'start' else None

def register(chat_id):
    if api('getWebhookInfo').get('url'):
        raise RuntimeError('Existing Telegram webhook')
    username = api('getMe')['username']
    commands = [dict(command=k,description=v) for k,v in COMMANDS.items()]
    if api('setMyCommands', scope={'type':'chat','chat_id':chat_id}, commands=commands) is not True:
        raise RuntimeError('Command registration failed')
    if api('setChatMenuButton', chat_id=chat_id, menu_button={'type':'commands'}) is not True:
        raise RuntimeError('Menu registration failed')
    if api('getChatMenuButton', chat_id=chat_id).get('type') != 'commands':
        raise RuntimeError('Menu verification failed')
    return username

def manual_check_reply(run_check):
    try:
        result = run_check()
    except Exception as exc:
        print('Telegram manual check failed: ' + type(exc).__name__, flush=True)
        return 'The manual check failed. See /status for the last completed check.'
    if result.get('state') == 'BUSY':
        return 'A marketplace check is already running.'
    lines = [
        'Marketplace check finished.',
        f"New candidates found: {result['new_candidates']}",
        f"Recent matches: {result['recent_matches']} ({result['confirmed_available']} confirmed available)",
    ]
    if result['outcome'] != 'AUTHORIZED_BROWSER_CHECK':
        lines.append('Scan status: ' + result['outcome'].replace('_', ' ').lower())
    if result['recent_matches']:
        lines.append('See /matches for listings.')
    return '\n'.join(lines)


def send_reply(chat_id, body):
    api('sendMessage', chat_id=chat_id, text=body, link_preview_options={'is_disabled': True})


def run_and_report_check(chat_id, run_check):
    try:
        send_reply(chat_id, manual_check_reply(run_check))
    except Exception as exc:
        print('Telegram manual check reply unavailable: ' + type(exc).__name__, flush=True)


def worker(connect, reply, run_check):
    chat_id = os.getenv('TELEGRAM_CHAT_ID','')
    if os.getenv('ENABLE_TELEGRAM','').lower() != 'true' or not chat_id.isascii() or not chat_id.isdecimal() or not os.getenv('TELEGRAM_BOT_TOKEN'):
        return
    chat_id = int(chat_id)
    offset = 0
    username = None
    failed = False
    manual_run = None
    while True:
        try:
            if username is None:
                username = register(chat_id)
                print('Telegram command menu verified', flush=True)
            updates = api('getUpdates', offset=offset, timeout=5, limit=20, allowed_updates=['message'])
            for update in updates:
                offset = update['update_id'] + 1
                command = authorized_command(update, chat_id, username)
                if command == 'check':
                    if manual_run is not None and manual_run.is_alive():
                        send_reply(chat_id, 'A manual check is already running.')
                    else:
                        send_reply(chat_id, 'Running a marketplace check now.')
                        manual_run = Thread(target=run_and_report_check, args=(chat_id, run_check), daemon=True)
                        manual_run.start()
                elif command:
                    c = connect()
                    try:
                        body = reply(c, command)
                    finally:
                        c.close()
                    send_reply(chat_id, body)
            failed = False
        except Exception as exc:
            if not failed:
                print('Telegram menu temporarily unavailable: '+type(exc).__name__, flush=True)
            failed = True
            time.sleep(60)

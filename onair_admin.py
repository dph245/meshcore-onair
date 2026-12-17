"""Optional administrative HTTP endpoints. AdminBoundary protects the whole namespace."""
import json
from pathlib import Path
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from webauthn.helpers.exceptions import WebAuthnException

from onair_admin_auth import COOKIE, COOKIE_FLAGS, LOGIN_INTERVAL, MAX_AGE
from onair_admin_backup import information
from onair_admin_history import TraceIndexPending
from onair_admin_passkeys import PasskeyBusy, PasskeyDenied
import onair_admin_repeaters as repeaters
from onair_assets import render_page
from onair_packet_diagnostics import MAX_ROW_ID, packet_diagnostics

ROOT = Path(__file__).resolve().parent


def _require_boundary(request: Request):
    if getattr(request.state, 'admin_address', None) is None:
        raise HTTPException(404, 'Nicht gefunden.')


router = APIRouter(include_in_schema=False, dependencies=[Depends(_require_boundary)])


async def _body(request, limit=32768):
    data = bytearray()
    try:
        async for chunk in request.stream():
            if len(data) + len(chunk) > limit:
                raise HTTPException(413, 'Anfrage ist zu groß.')
            data.extend(chunk)
        return json.loads(data)
    except (ValueError, RecursionError, ClientDisconnect) as exc:
        raise HTTPException(400, 'Ungültige JSON-Anfrage.') from exc


def _database(request, work, *, write=False):
    try:
        with request.app.state.archive.connect() as db, db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            return work(db)
    except repeaters.UnknownRepeater as exc:
        raise HTTPException(404, str(exc)) from exc
    except repeaters.ChangedRepeater as exc:
        raise HTTPException(409, str(exc)) from exc
    except TraceIndexPending as exc:
        raise HTTPException(503, str(exc), headers={'Retry-After': '5'}) from exc
    except sqlite3.Error as exc:
        raise HTTPException(503, 'Archiv momentan nicht verfügbar. Bitte erneut versuchen.') from exc


def _validate(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/admin/login')
def login_page(request: Request):
    if request.state.admin_session:
        return RedirectResponse('/admin', status_code=303)
    page = 'passkey.html' if request.app.state.admin_auth.passkeys else 'login.html'
    return HTMLResponse(render_page(ROOT / 'admin' / page, ROOT / 'static'))


@router.get('/admin/setup')
def setup_page(request: Request):
    if not request.app.state.admin_auth.passkeys:
        raise HTTPException(404, 'Nicht gefunden.')
    return HTMLResponse(render_page(ROOT / 'admin' / 'passkey.html', ROOT / 'static'))


@router.get('/admin')
def admin_page():
    return HTMLResponse(render_page(ROOT / 'admin' / 'index.html', ROOT / 'static'))


@router.post('/api/admin/login')
async def login(request: Request):
    auth = request.app.state.admin_auth
    if auth.passkeys:
        raise HTTPException(404, 'Nicht gefunden.')
    body = await _body(request, 4096)
    password = body.get('password') if isinstance(body, dict) and set(body) == {'password'} else None
    if not isinstance(password, str) or not 1 <= len(password.encode(errors='surrogatepass')) <= 512:
        raise HTTPException(401, 'Anmeldung fehlgeschlagen.')
    if any('\ud800' <= character <= '\udfff' for character in password):
        raise HTTPException(401, 'Anmeldung fehlgeschlagen.')
    token, session = await run_in_threadpool(auth.login, request.state.admin_address,
                                              password, request.cookies.get(COOKIE, ''))
    if session is None:
        if token == 429:
            raise HTTPException(429, 'Zu viele Anmeldeversuche. Bitte später versuchen.',
                                headers={'Retry-After': str(LOGIN_INTERVAL)})
        raise HTTPException(401, 'Anmeldung fehlgeschlagen.')
    return _signed_in(token)


def _signed_in(token):
    response = Response(status_code=204)
    response.set_cookie(COOKIE, token, max_age=MAX_AGE, **COOKIE_FLAGS)
    return response


@router.post('/api/admin/passkey/{operation}/{step}')
async def passkey(request: Request, operation: str, step: str):
    auth = request.app.state.admin_auth
    if not auth.passkeys or operation not in ('login', 'setup') or step not in ('options', 'verify'):
        raise HTTPException(404, 'Nicht gefunden.')
    address = request.state.admin_address
    if not auth.take_attempt((address, operation)):
        raise HTTPException(429, 'Zu viele Anmeldeversuche. Bitte später versuchen.',
                            headers={'Retry-After': str(LOGIN_INTERVAL)})
    body = await _body(request)
    if not isinstance(body, dict):
        raise HTTPException(400, 'Ungültige JSON-Anfrage.')
    return await run_in_threadpool(_passkey, request, operation, step, body, auth, address)


def _passkey(request, operation, step, body, auth, address):
    passkeys = auth.passkeys
    if not passkeys.lock.acquire(blocking=False):
        raise HTTPException(429, 'Passkey-Prüfung ausgelastet. Bitte erneut versuchen.')
    try:
        if step == 'options':
            return passkeys.options(operation, address, body.get('setup_code'))
        replaced = passkeys.finish(operation, address, body.get('challenge_id'), body.get('credential'))
        if operation == 'setup':
            if replaced:
                auth.revoke_sessions()
                response = Response(status_code=204)
                response.delete_cookie(COOKIE, **COOKIE_FLAGS)
                return response
            return Response(status_code=204)
        token, _ = auth.new_session(address, request.cookies.get(COOKIE, ''), (address, operation))
        return _signed_in(token)
    except PasskeyBusy as exc:
        raise HTTPException(429, 'Passkey-Prüfung ausgelastet. Bitte später versuchen.') from exc
    except (PasskeyDenied, WebAuthnException, ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(403, 'Passkey oder Einmalcode konnte nicht bestätigt werden.') from exc
    except sqlite3.Error as exc:
        raise HTTPException(503, 'Passkey-Anmeldung momentan nicht verfügbar.') from exc
    finally:
        passkeys.lock.release()


@router.get('/api/admin/session')
def session(request: Request):
    return {'csrf_token': request.state.admin_session.csrf}


@router.post('/api/admin/logout')
def logout(request: Request):
    request.app.state.admin_auth.logout(request.cookies.get(COOKIE, ''))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, **COOKIE_FLAGS)
    return response


@router.get('/api/admin/database')
def database_info(request: Request):
    try:
        return dict(information(request.app.state.archive), last=request.app.state.admin_auth.backups.last)
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, 'Datenbankinformationen nicht verfügbar.') from exc


@router.post('/api/admin/backup', status_code=202)
def create_backup(request: Request):
    backups = request.app.state.admin_auth.backups
    if not backups.start(request.app.state.archive.path, request.state.admin_session):
        raise HTTPException(409, 'Eine Sicherung oder ein Download ist bereits aktiv.')
    return backups.status(request.state.admin_session)


@router.get('/api/admin/backup')
def backup_status(request: Request):
    return request.app.state.admin_auth.backups.status(request.state.admin_session)


@router.get('/api/admin/backup/{key}')
def download_backup(request: Request, key: str):
    response = request.app.state.admin_auth.backups.download(request.state.admin_session, key)
    if response is None:
        raise HTTPException(404, 'Sicherung nicht verfügbar.')
    return response


@router.get('/api/admin/repeaters')
def list_repeaters(request: Request, q: str = '', after: str = '', limit: int = 50):
    if len(q) > 200 or not 1 <= limit <= 100:
        raise HTTPException(422, 'Ungültiger Suchfilter.')
    cursor = _validate(repeaters.public_key, after) if after else ''
    return _database(request, lambda db: repeaters.list_repeaters(db, q, cursor, limit))


@router.get('/api/admin/packet-diagnostics')
def packets(request: Request, mode: str, q: str = Query(max_length=128),
            before: int = Query(MAX_ROW_ID, ge=1, le=MAX_ROW_ID)):
    return _validate(_database, request, lambda db: packet_diagnostics(db, mode, q, before))


@router.get('/api/admin/repeaters/{key}')
def repeater(request: Request, key: str):
    key = _validate(repeaters.public_key, key)
    return _database(request, lambda db: repeaters.repeater(db, key))


@router.get('/api/admin/repeaters/{key}/audit')
def audit(request: Request, key: str, before: int = 2**63 - 1, limit: int = 30):
    key = _validate(repeaters.public_key, key)
    if not 1 <= before < 2**63 or not 1 <= limit <= 100:
        raise HTTPException(422, 'Ungültiger Seitenfilter.')
    return _database(request, lambda db: repeaters.audit(db, key, before, limit))


@router.post('/api/admin/repeaters/{key}/preview')
async def preview(request: Request, key: str):
    key = _validate(repeaters.public_key, key)
    settings = _validate(repeaters.parse_proposal, await _body(request))
    result, _ = await run_in_threadpool(_review, request, key, settings)
    if result['changed']:
        result['confirmation'] = request.app.state.admin_auth.confirm_changes(
            request.state.admin_session, repeaters.proposal_text(key, settings, result['preview_context']))
    return result


def _review(request, key, settings):
    archive = request.app.state.archive
    return _database(request, lambda db: archive.review_repeater(db, key, settings))


def _checked_save(request, key, settings, context):
    # The expensive preview is always evaluated on a read snapshot. Only the
    # watermark and the optimistic edit are checked under the SQLite writer lock.
    for _ in range(3):
        result, watermark = _review(request, key, settings)
        if result['preview_context'] != context:
            raise HTTPException(409, 'Die Datenbasis hat sich seit der Vorschau geändert. Erneut prüfen.')
        try:
            _database(request, lambda db: repeaters.save(
                db, key, settings, request.state.admin_session.administrator, watermark), write=True)
        except repeaters.PreviewRace:
            continue
        return watermark is not None
    raise HTTPException(409, 'Die Datenbasis ändert sich gerade. Bitte erneut prüfen.')


@router.put('/api/admin/repeaters/{key}')
async def save(request: Request, key: str):
    key = _validate(repeaters.public_key, key)
    body = await _body(request)
    settings = _validate(repeaters.parse_proposal, body, confirmed=True)
    context = body['preview_context']
    if not request.app.state.admin_auth.confirm_changes(request.state.admin_session,
            repeaters.proposal_text(key, settings, context), body['confirmation']):
        raise HTTPException(409, 'Änderungen erneut prüfen und bestätigen.')
    public_changed = await run_in_threadpool(_checked_save, request, key, settings, context)
    dashboard = getattr(request.app.state, 'dashboard', None)
    if public_changed and dashboard is not None:
        await dashboard.refresh_policy()
    return {'saved': True, 'revision': settings['revision'] + 1}

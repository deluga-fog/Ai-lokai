"""Versioned, in-process facade over the *existing* sequential WebManager.

This is not a server and must not be exposed to untrusted HTML. Only one
WebManager may own the agent's global hooks in a process. Project-level modes,
parallel generations and trusted module configuration are not implemented.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

API_VERSION = '1.0-experimental'


@dataclass(frozen=True)
class SessionContext:
    session_id: str
    workspace: str
    model_id: str
    # project and provider isolation are intentionally unavailable in this slice.


@dataclass(frozen=True)
class RequestContext:
    request_id: str
    session_id: str


def _ok(**value: Any) -> dict:
    return {'api_version': API_VERSION, 'ok': True, **value}


def _error(code: str, message: str) -> dict:
    return {'api_version': API_VERSION, 'ok': False, 'error': {'code': code, 'message': message}}


def _call(operation):
    try:
        return operation()
    except ValueError:
        return _error('invalid_request', 'Неверный запрос или сессия недоступна.')
    except OSError:
        return _error('storage_error', 'Ошибка доступа к данным; операция не завершена.')
    except RuntimeError:
        return _error('unavailable', 'Операция недоступна или уже выполняется другой запрос.')
    except Exception:
        # Internal exception text may contain paths or credentials.
        return _error('internal_error', 'Внутренняя ошибка адаптера.')


class BackendAdapter:
    """Wrap an existing manager. It does not construct one or configure hooks."""

    def __init__(self, manager):
        self._manager = manager

    def state(self):
        return _call(lambda: _ok(state=self._manager.state_payload()))

    def snapshot(self):
        return _call(lambda: _ok(**self._manager.b1_snapshot()))

    def watch(self):
        """Cheap current identity check; no history or filesystem reads."""
        def read():
            with self._manager.lock:
                active = self._manager.active_request if self._manager.busy else None
                with self._manager.hub.condition:
                    cursor = self._manager.hub.sequence
                return _ok(session_id=str(self._manager.session.get('id', '')), cursor=cursor,
                           active=({'session_id': active[0], 'request_id': active[1]} if active else None),
                           translation_busy=bool(getattr(self._manager, 'translation_busy', False)),
                           voice_busy=bool(getattr(self._manager, 'voice_busy', False)))
        return _call(read)

    def sessions(self):
        def read():
            import agent
            sessions = agent.list_sessions()
            with self._manager.lock:
                current = dict(self._manager.session)
            sid = str(current.get('id', ''))
            if not any(item.get('id') == sid for item in sessions):
                sessions.insert(0, {'id': sid, 'title': current.get('title', ''),
                                    'created': current.get('created', ''), 'updated': current.get('updated', ''),
                                    'preview': agent._session_preview(current.get('messages', [])),
                                    'count': max(0, len(current.get('messages', [])) - 1)})
            return _ok(sessions=sessions, session_id=sid)
        return _call(read)

    def capabilities(self):
        def collect():
            from agent import capability_report, session_tool_scope
            with self._manager.lock:
                with session_tool_scope(self._manager.session):
                    capabilities = capability_report()
                return _ok(tools=[item['id'] for item in capabilities if item['available']],
                           capabilities=capabilities, scope='session_model_schemas', project_isolation=False)
        return _call(collect)

    def skills(self):
        def read():
            import agent
            with self._manager.lock:
                with agent.session_tool_scope(self._manager.session):
                    skills = agent.desktop_skill_inventory()
            return _ok(skills=skills, scope="static_python_tool_registry", notes_content="not_read")
        return _call(read)

    def skill_document(self, skill_id: str):
        def read():
            import agent
            result = agent.desktop_skill_document(skill_id)
            return _ok(document=result, content_type="text/plain; charset=utf-8")
        return _call(read)

    def translate(self, text: str, context: str = ""):
        return _call(lambda: _ok(**self._manager.translate(text, context)))

    def workspace_files(self, session_id: str):
        def read():
            import agent
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                workspace = self._manager.session.get('cwd')
                if not workspace:
                    raise ValueError('workspace unavailable')
                result = agent.workspace_ops.list_workspace_files(
                    workspace, skip_dirs=agent.UI_CHANGE_SKIP_DIRS)
                return _ok(session_id=current_id, files=result['files'], truncated=result['truncated'],
                           scanned_entries=result['scanned_entries'], read_only=True,
                           scope='current_chat_workspace', hidden_sensitive_files=True)
        return _call(read)

    def workspace_file(self, session_id: str, path: str):
        def read():
            import agent
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                workspace = self._manager.session.get('cwd')
                if not workspace:
                    raise ValueError('workspace unavailable')
                try:
                    result = agent.workspace_ops.read_workspace_preview(
                        workspace, path, skip_dirs=agent.UI_CHANGE_SKIP_DIRS)
                except agent.workspace_ops.WorkspaceError:
                    return _error('preview_unavailable', 'Файл недоступен для безопасного текстового предпросмотра.')
                return _ok(session_id=current_id, file={'path': path, **result},
                           content_type='text/plain; charset=utf-8', read_only=True)
        return _call(read)

    def update_permission_policy(self, action: str, effect: str = "", rule: str = ""):
        def update():
            import agent
            with self._manager.lock:
                if (self._manager.busy or self._manager.translation_busy
                        or getattr(self._manager, "voice_busy", False)):
                    raise RuntimeError("permission policy cannot change during an active operation")
                policy = agent.update_user_permission_policy(action, effect, rule)
            return _ok(permission_policy=policy, scope="global_installation",
                       editable_operations=["add_ask", "add_deny", "revoke_allow"])
        return _call(update)

    def set_session_disabled_components(self, session_id: str, disabled: list[str]):
        return _call(lambda: _ok(session_id=session_id,
                                 disabled_components=self._manager.set_session_disabled_components(session_id, disabled)))

    def set_project_disabled_components(self, session_id: str, disabled: list[str]):
        return _call(lambda: _ok(session_id=session_id,
                                 disabled_components=self._manager.set_project_disabled_components(session_id, disabled)))

    def projects(self):
        def read():
            import agent
            with self._manager.lock:
                current = self._manager.session.get('project_id')
                session_id = self._manager.session.get('id')
            return _ok(projects=agent.project_policy.list_policies(agent.project_data_root()),
                       project_id=current, session_id=session_id)
        return _call(read)

    def create_project(self, disabled: list[str]):
        def create():
            project_id, values = self._manager.create_project(disabled)
            return _ok(project_id=project_id, disabled_components=values)
        return _call(create)

    def update_project(self, project_id: str, disabled: list[str]):
        return _call(lambda: _ok(project_id=project_id,
                                 disabled_components=self._manager.update_project(project_id, disabled)))

    def assign_project(self, session_id: str, project_id: str | None):
        return _call(lambda: _ok(session_id=session_id,
                                 project_id=self._manager.assign_project(session_id, project_id)))

    def create_session(self):
        return _call(lambda: _ok(state=self._manager.new_session()))

    def select_session(self, session_id: str):
        return _call(lambda: _ok(state=self._manager.load_session(session_id)))

    def create_history_session(self):
        return _call(lambda: _ok(state=self._manager.create_history_session()))

    def rename_session(self, session_id: str, title: str):
        return _call(lambda: _ok(state=self._manager.rename_session(session_id, title)))

    def delete_session(self, session_id: str):
        return _call(lambda: _ok(state=self._manager.delete_history_session(session_id)))

    def history(self, session_id: str):
        def read():
            payload = self._manager.state_payload()
            if payload['session_id'] != session_id:
                return _error('session_mismatch', 'Сначала выберите нужный чат.')
            return _ok(session_id=session_id, messages=payload['messages'])
        return _call(read)

    def send(self, session_id: str, text: str, images=None, attachments=None):
        def start():
            result = self._manager.send(text, images=images, attachments=attachments, expected_session_id=session_id)
            return _ok(session_id=result['session_id'], request_id=result['request_id'], event_cursor=result['event_cursor'])
        return _call(start)

    def stop(self, request_id: str):
        def stop():
            if not self._manager.request_stop(request_id=request_id):
                return _error('stale_request', 'Запрос уже завершён или не является активным.')
            return _ok(request_id=request_id)
        return _call(stop)

    def resolve_permission(self, request_id: str, permission_id: str, choice: str):
        def resolve():
            if not self._manager.resolve_permission(permission_id, choice, request_id=request_id):
                return _error('stale_permission', 'Разрешение уже закрыто или не относится к запросу.')
            return _ok(request_id=request_id, permission_id=permission_id)
        return _call(resolve)

    def events(self, session_id: str, request_id: str, after: int = 0):
        """Nonblocking replay; an overwritten cursor is an explicit error, not a silent gap."""
        def read():
            if not isinstance(after, int) or isinstance(after, bool) or after < 0:
                raise ValueError('invalid cursor')
            hub = self._manager.hub
            with hub.condition:
                if after > hub.sequence:
                    raise ValueError('cursor ahead of stream')
                if hub.events and after < hub.events[0][0] - 1:
                    return _error('events_expired', 'Часть событий уже удалена; обновите историю.')
                selected = []
                for seq, event in hub.events:
                    if seq <= after or event.get('session_id') != session_id or event.get('request_id') != request_id:
                        continue
                    clean = dict(event)
                    if clean.get('type') in ('turn_error', 'model_error'):
                        # Provider exception text is not a safe place for credentials.
                        clean['error'] = 'Ошибка выполнения запроса; подробности доступны только в доверенной диагностике.'
                    selected.append({'sequence': seq, **clean})
                return _ok(events=selected, cursor=hub.sequence)
        return _call(read)

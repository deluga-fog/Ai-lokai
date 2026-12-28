"""Versioned, in-process facade over the *existing* sequential WebManager.

This is not a server and must not be exposed to untrusted HTML. Only one
WebManager may own the agent's global hooks in a process. Project-level modes,
parallel generations and trusted module configuration are not implemented.
"""
from __future__ import annotations

from dataclasses import dataclass
import copy
import json
import math
import os
import re
import stat
import sys
from pathlib import Path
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


def _model_call(operation):
    """Expose bounded, locally generated model-manager validation messages only."""
    try:
        return operation()
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        return _error('unavailable', str(exc)[:300] or 'Операция управления моделью недоступна.')
    except OSError:
        return _error('storage_error', 'Не удалось прочитать выбранную папку или сохранить настройки Desktop.')
    except Exception:
        return _error('internal_error', 'Внутренняя ошибка менеджера моделей.')


def _blender_policy_details(plan: dict) -> tuple[str, str]:
    action = plan['action']
    if action == 'python':
        description = ('Blender Python API\nФайл: ' + str(plan.get('blend') or '(новая сцена)')
                       + '\nКод:\n' + str(plan.get('code') or ''))
    elif action == 'render':
        description = ('Blender preview-атлас\nФайл: ' + str(plan['blend']) + '\nДвижок: ' + plan['level']
                       + '\nРакурсы: ' + ', '.join(plan['views']) + ' и все камеры сцены'
                       + '\nНастройки пользователя: ' + json.dumps(plan['render_settings'], ensure_ascii=False))
    elif action == 'final_render':
        description = ('Отдельный финальный рендер с активной камеры сцены\nФайл: ' + str(plan['blend'])
                       + '\nДвижок: ' + plan['level']
                       + '\nНастройки пользователя: ' + json.dumps(plan['render_settings'], ensure_ascii=False))
    elif action == 'restore':
        description = 'Восстановить версию в новую копию\nID: ' + plan['version']
    elif action == 'snapshot':
        description = 'Сохранить копию версии\nФайл: ' + str(plan['blend'])
    elif action == 'snapshot_packed':
        description = ('Blender: сохранить отдельную версию с упаковкой поддерживаемых ресурсов\nФайл: '
                       + str(plan['blend']))
    elif action == 'versions':
        description = 'Показать версии Blender в папке этого чата'
    else:
        description = 'Данные Blender без рендера\nФайл: ' + str(plan['blend'])
    command = 'blender ' + description
    if len(command) > 15000:
        raise ValueError('Сократите код или путь: описание действия превышает допустимый размер.')
    klass = 'read' if action == 'versions' else 'write' if action in ('snapshot', 'restore') else 'exec'
    return command, klass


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
                           voice_busy=bool(getattr(self._manager, 'voice_busy', False)),
                           blender_busy=bool(getattr(self._manager, 'blender_busy', False)))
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
                                    'count': max(0, len(current.get('messages', [])) - 1),
                                    'archived': current.get('archived') is True})
            return _ok(sessions=sessions, session_id=sid)
        return _call(read)

    def context(self, session_id: str):
        def read():
            import agent
            with self._manager.lock:
                session = self._manager.session
                current_id = str(session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                messages = session.get('messages', [])
                used = max(0, int(agent._ctx_used(messages)))
                estimate = max(0, int(agent._est_tokens(messages)))
                limit = max(1, int(agent.CONTEXT_HINT))
                trigger = float(agent.COMPACT_TRIGGER)
                runtime = session.get('_b1_runtime')
                runtime = runtime if isinstance(runtime, dict) else {}
                busy = bool(self._manager.busy
                            or getattr(self._manager, 'voice_busy', False)
                            or getattr(self._manager, 'blender_busy', False))
                context = {
                    'session_id': current_id,
                    'used_tokens': used,
                    'estimated_tokens': estimate,
                    'limit_tokens': limit,
                    'percent': round(used * 100 / limit, 1),
                    'compact_trigger_percent': round(trigger * 100, 1),
                    'compact_trigger_tokens': max(0, int(limit * trigger)),
                    'message_count': len(messages),
                    'calibrated': bool(agent.CTX_CAL.get('est', 0) and agent.CTX_CAL.get('real', 0)),
                    'method': 'existing_core_character_estimate_with_usage_calibration',
                    'compact_blocked': bool(runtime.get('compact_blocked')),
                    'compact_failures': max(0, int(runtime.get('n', 0) or 0)),
                    'busy': busy,
                    'read_only': True,
                }
                return _ok(context=context)
        return _call(read)

    def compact(self, session_id: str):
        def run():
            import agent
            with self._manager.lock:
                session = self._manager.session
                current_id = str(session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                if (self._manager.busy
                        or getattr(self._manager, 'voice_busy', False)
                        or getattr(self._manager, 'blender_busy', False)):
                    raise RuntimeError('compaction is unavailable during an active operation')
                messages = session.get('messages', [])
                old_messages = copy.deepcopy(messages)
                agent.CTX_CAL['real'] = agent.LAST_STATS.get('prompt_tokens', 0)
                try:
                    with agent.turn_runtime_scope(session):
                        status = agent._auto_compact(
                            messages, self._manager.base_url, self._manager.model,
                            force=True, manual=True)
                except agent.ModelError:
                    # The core marks uncertain model outcomes and deliberately refuses
                    # automatic retry. Do not expose provider exception details here.
                    return _error('compaction_uncertain',
                                  'Сжатие не подтверждено; проверьте историю и состояние локального провайдера. Автоповтора не будет.')
                if status:
                    if not agent.save_session(session):
                        messages[:] = old_messages
                        return _error('storage_error', 'Не удалось сохранить историю; прежняя версия восстановлена в памяти.')
                context = self.context(current_id)
                if not context.get('ok'):
                    return context
                return _ok(session_id=current_id, status=status or 'Истории пока нечего сжимать.',
                           changed=bool(status), context=context['context'],
                           compaction='existing_core_manual_auto_compact', automatic_retry=False)
        return _call(run)

    def search_diagnostics(self, session_id: str):
        def read():
            import agent
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                with agent.session_tool_scope(self._manager.session):
                    capabilities = {item['id']: item for item in agent.capability_report()
                                    if item['id'] in {'web_search', 'web_fetch', 'download_file'}}
                tools = [{key: item.get(key) for key in ('id', 'component', 'available', 'unavailable_reason')}
                         for item in capabilities.values()]
                return _ok(session_id=current_id, search=agent.desktop_search_diagnostics(),
                           network_tools=tools,
                           scope='passive_last_search_snapshot', probes_network=False,
                           privacy='query_urls_snippets_and_error_details_not_returned')
        return _call(read)

    def capabilities(self):
        def collect():
            from agent import capability_report, session_tool_scope
            with self._manager.lock:
                with session_tool_scope(self._manager.session):
                    capabilities = capability_report()
                public = []
                for item in capabilities:
                    if item['available']:
                        public.append(item)
                    else:
                        public.append({key: item.get(key) for key in
                                       ('id', 'component', 'available', 'unavailable_reason', 'permission')})
                return _ok(tools=[item['id'] for item in capabilities if item['available']],
                           capabilities=public, scope='session_model_schemas', project_isolation=False)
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
            with self._manager.lock:
                with agent.session_tool_scope(self._manager.session):
                    result = agent.desktop_skill_document(skill_id)
            return _ok(document=result, content_type="text/plain; charset=utf-8")
        return _call(read)

    def _require_desktop_idle(self):
        with self._manager.lock:
            if (self._manager.busy or getattr(self._manager, "voice_busy", False)
                    or getattr(self._manager, "blender_busy", False)):
                raise RuntimeError("Дождитесь завершения текущей операции.")

    def _desktop_modules(self):
        getter = getattr(self._manager, "_get_desktop_modules", None)
        if callable(getter):
            return getter()
        manager = getattr(self._manager, "desktop_module_manager", None)
        if manager is None:
            import agent
            from desktop_modules import DesktopModuleManager
            manager = DesktopModuleManager(agent.RUNTIME_PATHS.data)
            self._manager.desktop_module_manager = manager
        return manager

    def _desktop_arena(self):
        getter = getattr(self._manager, "_get_desktop_arena", None)
        if callable(getter):
            return getter()
        provider = getattr(self._manager, "desktop_arena_provider", None)
        if provider is None:
            import agent
            from windows_app.backend.arena_provider import DesktopArenaProvider
            provider = DesktopArenaProvider(agent.RUNTIME_PATHS.data)
            self._manager.desktop_arena_provider = provider
        return provider

    def modules_status(self):
        return _call(lambda: _ok(**self._desktop_modules().status()))

    def modules_set_enabled(self, module_id: str, enabled: bool, confirmed: bool = False):
        def update():
            with self._manager.lock:
                self._require_desktop_idle()
                result = self._desktop_modules().set_enabled(
                    module_id, enabled, confirmed=confirmed, installed=True)
                refresh = getattr(self._manager, "_update_runtime_provider", None)
                if callable(refresh):
                    refresh()
                return _ok(**result, chats_touched=False, workspace_touched=False,
                           plugin_code_loaded=False)
        return _call(update)

    def modules_restore_defaults(self, confirmed: bool = False):
        def restore():
            with self._manager.lock:
                self._require_desktop_idle()
                result = self._desktop_modules().restore_defaults(confirmed=confirmed)
                refresh = getattr(self._manager, "_update_runtime_provider", None)
                if callable(refresh):
                    refresh()
                return _ok(**result, chats_touched=False, workspace_touched=False,
                           plugin_code_loaded=False)
        return _call(restore)

    def arena_status(self):
        def read():
            enabled = self._desktop_modules().is_enabled("arena")
            return _ok(arena=self._desktop_arena().status(module_enabled=enabled))
        return _call(read)

    def arena_save_key(self, secret, confirmed: bool = False):
        def save():
            with self._manager.lock:
                self._require_desktop_idle()
                result = self._desktop_arena().save_key(secret, confirmed=confirmed)
                return _ok(**result, key_returned=False, saved_to="windows_credential_manager")
        return _call(save)

    def arena_delete_key(self, confirmed: bool = False):
        def remove():
            with self._manager.lock:
                self._require_desktop_idle()
                result = self._desktop_arena().delete_key(confirmed=confirmed)
                return _ok(**result, key_returned=False, deleted_from="windows_credential_manager")
        return _call(remove)

    def arena_configure(self, data: dict):
        def configure():
            if not isinstance(data, dict):
                raise ValueError("Неверные настройки Arena.")
            allowed = {
                "enabled", "model", "max_requests_per_day", "max_output_tokens_per_request",
                "max_output_tokens_per_day", "usd_reservation_per_request", "usd_limit_per_turn",
                "usd_limit_per_day", "consent_to_external_data",
            }
            if set(data) - allowed - {"action"}:
                raise ValueError("Неизвестное поле настроек Arena.")
            with self._manager.lock:
                self._require_desktop_idle()
                result = self._desktop_arena().configure(
                    enabled=data.get("enabled"), model=data.get("model"),
                    max_requests_per_day=data.get("max_requests_per_day"),
                    max_output_tokens_per_request=data.get("max_output_tokens_per_request"),
                    max_output_tokens_per_day=data.get("max_output_tokens_per_day"),
                    usd_reservation_per_request=data.get("usd_reservation_per_request"),
                    usd_limit_per_turn=data.get("usd_limit_per_turn"),
                    usd_limit_per_day=data.get("usd_limit_per_day"),
                    consent_to_external_data=data.get("consent_to_external_data", False),
                )
                refresh = getattr(self._manager, "_update_runtime_provider", None)
                if callable(refresh):
                    refresh()
                status = self._desktop_arena().status(
                    module_enabled=self._desktop_modules().is_enabled("arena"))
                return _ok(configuration={key: value for key, value in result.items()
                                          if key != "external_data_consent"}, arena=status,
                           external_data_consent=bool(result.get("external_data_consent")),
                           key_returned=False)
        return _call(configure)

    def arena_restore_defaults(self, confirmed: bool = False):
        def restore():
            with self._manager.lock:
                self._require_desktop_idle()
                result = self._desktop_arena().restore_defaults(confirmed=confirmed)
                refresh = getattr(self._manager, "_update_runtime_provider", None)
                if callable(refresh):
                    refresh()
                status = self._desktop_arena().status(
                    module_enabled=self._desktop_modules().is_enabled("arena"))
                return _ok(configuration={key: value for key, value in result.items()
                                          if key != "external_data_consent"}, arena=status,
                           key_retained=True)
        return _call(restore)

    def _optional_dictionary(self):
        manager = getattr(self._manager, "optional_dictionary_manager", None)
        if manager is None:
            import agent
            from windows_app.backend.optional_dictionary import OptionalDictionaryManager
            manager = OptionalDictionaryManager(agent.RUNTIME_PATHS.data)
            self._manager.optional_dictionary_manager = manager
        return manager

    def _require_dictionary_idle(self):
        with self._manager.lock:
            if (self._manager.busy
                    or getattr(self._manager, "voice_busy", False)
                    or getattr(self._manager, "blender_busy", False)):
                raise RuntimeError("Дождитесь завершения текущей операции.")

    def dictionary_status(self):
        return _call(lambda: _ok(dictionary=self._optional_dictionary().status()))

    def dictionary_install(self, confirmed: bool = False, restore: bool = False):
        def install():
            self._require_dictionary_idle()
            result = self._optional_dictionary().install(confirmed=confirmed, restore=restore)
            return _ok(dictionary=result, user_data_touched=False, chats_touched=False,
                       network_used_for_install=True, lookup_network=False)
        return _call(install)

    def dictionary_set_enabled(self, enabled: bool):
        def change():
            self._require_dictionary_idle()
            result = self._optional_dictionary().set_enabled(enabled)
            return _ok(dictionary=result, user_data_touched=False, chats_touched=False)
        return _call(change)

    def dictionary_uninstall(self, confirmed: bool = False):
        def remove():
            self._require_dictionary_idle()
            result = self._optional_dictionary().uninstall(confirmed=confirmed)
            return _ok(dictionary=result, user_data_touched=False, chats_touched=False)
        return _call(remove)

    def dictionary_lookup(self, query: str):
        return _call(lambda: _ok(result=self._optional_dictionary().lookup(query)))

    def _blender_lifecycle(self):
        lifecycle = getattr(self._manager, 'desktop_blender_lifecycle', None)
        if lifecycle is not None:
            return lifecycle
        import agent
        from windows_app.backend.blender_lifecycle import LocalBlenderLifecycle
        lifecycle = LocalBlenderLifecycle(agent.RUNTIME_PATHS.data, self._manager)
        self._manager.desktop_blender_lifecycle = lifecycle
        return lifecycle

    def blender_status(self, session_id: str):
        def read():
            import agent
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                with agent.session_tool_scope(self._manager.session):
                    disabled = agent._component_disabled('blender')
                    project_id = self._manager.session.get('project_id')
                installed = agent._blender_component_present()
                status = self._blender_lifecycle().status(current_id)
                status['component_installed'] = installed
                status['component_available'] = installed and not disabled
                status['unavailable_reason'] = (
                    'component_not_installed' if not installed else
                    'disabled_by_session_or_project' if disabled else None)
                status['project_id'] = project_id
                return _ok(blender=status)
        return _model_call(read)

    def set_blender_executable(self, session_id: str, path: str):
        def save():
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                if (self._manager.busy
                        or getattr(self._manager, 'voice_busy', False)
                        or getattr(self._manager, 'blender_busy', False)):
                    raise RuntimeError('Дождитесь завершения текущей операции.')
                selected = self._blender_lifecycle().set_executable(path)
                return _ok(blender=selected, legacy_configuration_touched=False,
                           scope='desktop_data_only')
        return _model_call(save)

    def set_blender_render_settings(self, session_id: str, settings: dict):
        def save():
            import agent
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                with agent.session_tool_scope(self._manager.session):
                    if agent._component_disabled('blender'):
                        return _error('component_disabled', 'Blender отключён для этого чата политикой сессии или проекта.')
                if not agent._blender_component_present():
                    return _error('component_not_installed', 'Поддержка Blender отсутствует в этой поставке Desktop.')
                if (self._manager.busy
                        or getattr(self._manager, 'voice_busy', False)
                        or getattr(self._manager, 'blender_busy', False)):
                    raise RuntimeError('Дождитесь завершения текущей операции.')
                normalized = self._blender_lifecycle().set_render_settings(settings)
                return _ok(render_settings=normalized, user_data_touched=False,
                           chats_touched=False, scope='desktop_data_only')
        return _model_call(save)

    def start_blender_action(self, session_id: str, args: dict, confirmed: bool = False):
        def start():
            import agent
            if confirmed is not True:
                return _error('confirmation_required', 'Каждая операция Blender требует отдельного подтверждения в UI.')
            if not agent._blender_component_present():
                return _error('component_not_installed', 'Поддержка Blender отсутствует в этой поставке Desktop.')
            blender_tools = agent._load_blender_component()
            if blender_tools is None:
                return _error('component_not_installed', 'Поддержка Blender отсутствует в этой поставке Desktop.')
            if not isinstance(args, dict) or set(args) - {'action', 'blend', 'code', 'version', 'level', 'views'}:
                raise ValueError('Некорректные аргументы Blender.')
            with self._manager.lock:
                current_id = str(self._manager.session.get('id', ''))
                if not isinstance(session_id, str) or not session_id or session_id != current_id:
                    return _error('session_mismatch', 'Сначала выберите нужный чат.')
                if (self._manager.busy
                        or getattr(self._manager, 'voice_busy', False)
                        or getattr(self._manager, 'blender_busy', False)):
                    raise RuntimeError('Дождитесь завершения текущей операции.')
                session = self._manager.session
                with agent.session_tool_scope(session):
                    if agent._component_disabled('blender'):
                        return _error('component_disabled', 'Blender отключён для этого чата политикой сессии или проекта.')
                lifecycle = self._blender_lifecycle()
                action = args.get('action')
                if not isinstance(action, str):
                    raise ValueError('Укажите действие Blender.')
                needs_executable = action in {'python', 'render', 'final_render', 'inspect', 'snapshot_packed'}
                executable = lifecycle.executable(required=needs_executable)
                prepare_executable = executable or Path('blender.exe')
                workspace = Path(agent._prepare_session_workspace(session)).resolve(strict=True)
                plan = blender_tools.prepare(dict(args), workspace, prepare_executable,
                                             render_settings=lifecycle.render_settings())
                command, klass = _blender_policy_details(plan)
                policy = agent._load_policy()
                for rule in list(agent.DEFAULT_DENY) + policy['deny']:
                    if agent._analysis_rule_hits(rule, command, 'blender', klass):
                        return _error('permission_denied', 'Blender заблокирован постоянным запрещающим правилом ядра.')

                def execute_job(job_plan, job_workspace, selected_executable, cancel, kill_tree, timeout=1800):
                    return blender_tools.execute(job_plan, job_workspace, selected_executable,
                                                 cancel, kill_tree, timeout=timeout)

                job = lifecycle.start(current_id, workspace, plan, executable,
                                      execute_job, agent._kill_command_tree)
                return _ok(job=job, confirmed_once=True,
                           warning='Код Blender не изолирован и может обращаться к файлам вне папки чата.')
        return _model_call(start)

    def stop_blender_action(self, session_id: str, job_id: str, confirmed: bool = False):
        def stop():
            if confirmed is not True:
                return _error('confirmation_required', 'Остановка задачи Blender требует отдельного подтверждения в UI.')
            return _ok(**self._blender_lifecycle().stop(session_id, job_id))
        return _model_call(stop)

    def _model_lifecycle(self):
        lifecycle = getattr(self._manager, 'local_model_lifecycle', None)
        if lifecycle is not None:
            return lifecycle
        import pick_model
        from windows_app.backend.model_lifecycle import LocalModelLifecycle

        program_dir = (Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False)
                       else Path(pick_model.ROOT))
        lifecycle = LocalModelLifecycle(
            pick_model.RUNTIME_PATHS.data, program_dir, pick_model.MODELS)
        self._manager.local_model_lifecycle = lifecycle
        return lifecycle

    @staticmethod
    def _safe_local_gguf_name(name: str) -> bool:
        if (not isinstance(name, str) or not name or len(name) > 255
                or not name.lower().endswith('.gguf') or name.rstrip(' .') != name
                or any(ord(char) < 32 for char in name)
                or any(char in name for char in ('/', chr(92), ':'))):
            return False
        stem = name.split('.', 1)[0].upper()
        if stem in {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'}:
            return False
        if len(stem) == 4 and stem[:3] in {'COM', 'LPT'} and (stem[3].isdigit() or stem[3] in '¹²³'):
            return False
        return True

    def _local_model_inventory(self):
        """Read the top level of the explicitly selected model directory."""
        import pick_model
        from windows_app.backend.model_lifecycle import (
            _open_plain_file, _path_identity, _same_path_descriptor_identity, inspect_gguf_file,
        )

        lifecycle = self._model_lifecycle()
        directory = lifecycle.models_directory()
        max_entries = 5000
        max_files = 1000
        max_ignored = 100
        reparse_flag = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)

        def empty_inventory(directory_exists, error=None):
            result = {'directory_exists': directory_exists, 'models': [], 'projectors': [],
                      'ignored': [], 'ignored_count': 0, 'ignored_by_reason': {},
                      'diagnostics_truncated': False, 'scanned_entries': 0, 'truncated': False,
                      'last_selected_name': '', 'models_directory': str(directory),
                      'scope': 'selected_local_models_directory', 'read_only': True}
            if error:
                result['directory_error'] = error
            return result

        def io_error(exc):
            if isinstance(exc, FileNotFoundError):
                reason, diagnostic = 'disappeared', 'Папка исчезла или была переименована.'
            elif isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) == 5:
                reason, diagnostic = 'access_denied', 'Нет доступа к папке; проверьте ACL и блокировку.'
            else:
                reason, diagnostic = 'io_error', 'Не удалось безопасно прочитать папку.'
            return {'reason': reason, 'diagnostic': diagnostic,
                    'system_error': {key: value for key, value in
                                     (('errno', getattr(exc, 'errno', None)),
                                      ('winerror', getattr(exc, 'winerror', None)))
                                     if isinstance(value, int)}}

        try:
            root_stat = directory.stat(follow_symlinks=False)
        except FileNotFoundError:
            return empty_inventory(False)
        except OSError as exc:
            return empty_inventory(True, io_error(exc))
        if (not stat.S_ISDIR(root_stat.st_mode)
                or getattr(root_stat, 'st_file_attributes', 0) & reparse_flag):
            return empty_inventory(True, {'reason': 'reparse_point_or_not_directory',
                                          'diagnostic': 'Выбранный путь больше не является обычной папкой; сканирование остановлено.'})
        root_identity = _path_identity(directory, root_stat)
        if root_identity is None:
            return empty_inventory(True, {'reason': 'identity_unavailable',
                                          'diagnostic': 'ОС не предоставила надёжный ID папки; сканирование остановлено.'})

        models, projectors, ignored = [], [], []
        ignored_count = 0
        ignored_by_reason = {}
        scanned = 0
        truncated = False
        scan_error = None

        def record_ignored(name, inspection):
            nonlocal ignored_count
            ignored_count += 1
            reason = str(inspection.get('reason') or 'io_error')
            ignored_by_reason[reason] = ignored_by_reason.get(reason, 0) + 1
            if len(ignored) < max_ignored:
                item = {'name': name, 'size_bytes': inspection.get('size_bytes'),
                        'reason': reason, 'diagnostic': str(inspection.get('diagnostic') or 'Файл не прошёл проверку.')}
                if inspection.get('version') is not None:
                    item['version'] = inspection['version']
                if inspection.get('system_error'):
                    item['system_error'] = inspection['system_error']
                ignored.append(item)

        try:
            listing = os.scandir(directory)
        except OSError as exc:
            return empty_inventory(True, io_error(exc))
        with listing:
            try:
                for entry in listing:
                    if scanned >= max_entries or len(models) + len(projectors) >= max_files:
                        truncated = True
                        break
                    scanned += 1
                    name = entry.name
                    if not isinstance(name, str) or not name.casefold().endswith('.gguf'):
                        continue
                    if not BackendAdapter._safe_local_gguf_name(name):
                        record_ignored(name, {'reason': 'unsafe_name',
                                              'diagnostic': 'Имя файла небезопасно для запуска; файл не открывался.'})
                        continue
                    # Do not use DirEntry.stat here: on some Windows 11 / CPython
                    # 3.11 filesystems it returns st_ino == 0.  inspect_gguf_file
                    # uses a fresh no-follow path stat and checks the opened handle.
                    inspection = inspect_gguf_file(directory / name)
                    if not inspection.get('valid'):
                        record_ignored(name, inspection)
                        continue
                    version = int(inspection['version'])
                    item = {'name': name, 'size_bytes': int(inspection['size_bytes']),
                            'gguf_version': version, 'metadata_supported': version in (2, 3)}
                    if pick_model.is_mmproj_file(name):
                        projectors.append(item)
                    else:
                        models.append(item)
            except OSError as exc:
                scan_error = io_error(exc)

        try:
            root_after = directory.stat(follow_symlinks=False)
            after_identity = _path_identity(directory, root_after)
        except OSError:
            root_after = None
            after_identity = None
        if (root_after is None or not stat.S_ISDIR(root_after.st_mode)
                or getattr(root_after, 'st_file_attributes', 0) & reparse_flag
                or after_identity is None or after_identity != root_identity):
            return empty_inventory(True, {'reason': 'identity_mismatch',
                                          'diagnostic': 'Папка изменилась во время сканирования; результаты отброшены.'})

        models.sort(key=lambda item: item['name'].casefold())
        projectors.sort(key=lambda item: item['name'].casefold())
        ignored.sort(key=lambda item: item['name'].casefold())
        model_names = {item['name'] for item in models}
        last_selected = ''
        saved_model_files = [directory.parent / 'last_model.txt', pick_model.LAST]
        for saved_file in dict.fromkeys(saved_model_files):
            try:
                saved_stat = saved_file.stat(follow_symlinks=False)
                if (stat.S_ISREG(saved_stat.st_mode)
                        and not getattr(saved_stat, 'st_file_attributes', 0) & reparse_flag
                        and saved_stat.st_size <= 512):
                    candidate = ''
                    with _open_plain_file(saved_file) as stream:
                        opened = os.fstat(stream.fileno())
                        matched = _same_path_descriptor_identity(saved_file, saved_stat, opened, stream.fileno())
                        if matched is True:
                            raw_candidate = stream.read(513)
                            opened_after = os.fstat(stream.fileno())
                            path_after = saved_file.stat(follow_symlinks=False)
                            matched_after = _same_path_descriptor_identity(
                                saved_file, path_after, opened_after, stream.fileno())
                            unchanged = (matched_after is True
                                         and stat.S_ISREG(path_after.st_mode)
                                         and not getattr(path_after, 'st_file_attributes', 0) & reparse_flag
                                         and path_after.st_size == saved_stat.st_size == opened_after.st_size
                                         and getattr(path_after, 'st_mtime_ns', 0) == getattr(saved_stat, 'st_mtime_ns', 0)
                                         and getattr(opened_after, 'st_mtime_ns', 0) == getattr(saved_stat, 'st_mtime_ns', 0))
                            if unchanged and len(raw_candidate) <= 512:
                                candidate = raw_candidate.decode('utf-8').strip()
                    if candidate in model_names:
                        last_selected = candidate
                        break
            except (OSError, UnicodeError):
                continue
        projector_keys = {pick_model._mmproj_key(item['name']) for item in projectors}
        last_context = None
        context_files = [directory.parent / 'agent_context.bat', pick_model.ROOT / 'agent_context.bat']
        for context_file in dict.fromkeys(context_files):
            try:
                context_stat = context_file.stat(follow_symlinks=False)
                if (not stat.S_ISREG(context_stat.st_mode) or context_stat.st_size > 1024
                        or getattr(context_stat, 'st_file_attributes', 0) & reparse_flag):
                    continue
                context_text = context_file.read_text(encoding='utf-8', errors='replace')
                match = re.search(r'(?im)^\s*@?\s*set\s+"?AI_CONTEXT\s*=\s*(\d+)"?\s*$', context_text)
                if match:
                    last_context = pick_model.parse_context(match.group(1))
                    break
            except (OSError, ValueError):
                continue
        for item in models:
            item['description'] = pick_model.model_description(Path(item['name']))
            item['has_matching_projector'] = pick_model._mmproj_key(item['name']) in projector_keys
            item['default_context_tokens'] = (last_context if last_context is not None else
                                              (2048 if pick_model.is_big(Path(item['name'])) else 8192))
        result = {'directory_exists': True, 'models': models, 'projectors': projectors,
                  'ignored': ignored, 'ignored_count': ignored_count,
                  'ignored_by_reason': dict(sorted(ignored_by_reason.items())),
                  'diagnostics_truncated': ignored_count > len(ignored),
                  'scanned_entries': scanned, 'truncated': truncated,
                  'last_selected_name': last_selected,
                  'models_directory': str(directory), 'launch_options': lifecycle.launch_options(),
                  'scope': 'selected_local_models_directory', 'read_only': True}
        if scan_error:
            result['scan_error'] = scan_error
        return result

    def local_models(self):
        return _model_call(lambda: _ok(**self._local_model_inventory()))

    def set_local_models_directory(self, path: str):
        return _model_call(lambda: _ok(**self._model_lifecycle().set_models_directory(path)))

    def local_model_server_status(self):
        def read_status():
            lifecycle = self._model_lifecycle()
            result = lifecycle.status(getattr(self._manager, 'base_url', ''))
            if result.get('state') == 'running_owned' and result.get('model_name'):
                target = f"http://127.0.0.1:{result['port']}/v1"
                with self._manager.lock:
                    if (not self._manager.busy
                            and not getattr(self._manager, 'voice_busy', False)
                            and not getattr(self._manager, 'blender_busy', False)
                            and (self._manager.base_url != target or self._manager.model != result['model_name'])):
                        self._manager.set_local_connection(target, result['model_name'])
                        result['connection_updated'] = True
            return _ok(**result)
        return _model_call(read_status)

    def start_local_model(self, name: str, options: dict | None = None):
        def start():
            import pick_model
            lifecycle = self._model_lifecycle()
            if not self._safe_local_gguf_name(name) or Path(name).name != name:
                raise ValueError('Выберите модель из безопасного каталога GGUF.')
            with self._manager.lock:
                if (self._manager.busy
                        or getattr(self._manager, 'voice_busy', False)
                        or getattr(self._manager, 'blender_busy', False)):
                    raise RuntimeError('Дождитесь завершения чата, голоса или Blender.')
                inventory = self._local_model_inventory()
                if not any(item['name'] == name for item in inventory['models']):
                    raise ValueError('Модель не найдена в выбранной папке; обновите каталог.')
                model_path = lifecycle.models_directory() / name
                result = lifecycle.start(model_path, options, current_base_url=self._manager.base_url)
            return _ok(**result)
        return _model_call(start)

    def stop_local_model(self):
        def stop():
            with self._manager.lock:
                if (self._manager.busy
                        or getattr(self._manager, 'voice_busy', False)
                        or getattr(self._manager, 'blender_busy', False)):
                    raise RuntimeError('Дождитесь завершения чата, голоса или Blender.')
                return _ok(**self._model_lifecycle().stop())
        return _model_call(stop)

    def plan_local_model(self, name: str, context_tokens: int):
        def calculate():
            import pick_model

            if not self._safe_local_gguf_name(name) or Path(name).name != name:
                raise ValueError('invalid model name')
            if (not isinstance(context_tokens, int) or isinstance(context_tokens, bool)
                    or not pick_model.CTX_MIN <= context_tokens <= pick_model.CTX_MAX
                    or context_tokens % pick_model.CTX_STEP):
                raise ValueError('invalid context')
            inventory = self._local_model_inventory()
            model = next((item for item in inventory['models'] if item['name'] == name), None)
            if model is None:
                raise ValueError('model is not in the local GGUF directory')
            model_path = self._model_lifecycle().models_directory() / name
            planned_context = pick_model.parse_context(
                str(context_tokens), pick_model.model_kv_kb_per_token(model_path))
            result = pick_model.plan(model_path, planned_context,
                                     models_directory=model_path.parent)
            number = lambda key: (round(float(result[key]), 4)
                                  if isinstance(result.get(key), (int, float))
                                  and not isinstance(result.get(key), bool)
                                  and math.isfinite(float(result[key])) else None)
            return _ok(model=name, context_tokens=planned_context, plan={
                'memory_verdict': str(result.get('verdict', ''))[:200],
                'gpu_layers_auto': int(result.get('layers', 0)),
                'gpu_blocks_auto': int(result.get('gpu_blocks', 0)),
                'gpu_blocks_total': int(result.get('n', 0)),
                'gpu_vram_gib': number('gpu_part'),
                'cpu_ram_gib': number('cpu_part'),
                'ram_required_with_reserve_gib': number('ram_need'),
                'ram_available_gib': number('ram') if result.get('ram_known') else None,
                'vram_available_gib': number('vram') if result.get('vram_known') else None,
                'kv_cache_gib': number('kv_total'),
                'kv_vram_gib': number('kv_vram'),
                'kv_ram_gib': number('kv_ram'),
                'vram_reserve_gib': number('vram_reserve'),
                'vram_measured': bool(result.get('vram_known')),
                'ram_measured': bool(result.get('ram_known')),
                'exact_weight_profile': bool(result.get('exact_layers')),
                'vision_projector_in_ram': bool(result.get('mmproj_cpu')),
                'scope': 'read_only_host_memory_estimate',
            }, read_only=True,
                       note='Расчёт не запускает модель и не гарантирует успешный запуск; память и нагрузка могут измениться.')
        return _model_call(calculate)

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
                if (self._manager.busy
                        or getattr(self._manager, "voice_busy", False)
                        or getattr(self._manager, "blender_busy", False)):
                    raise RuntimeError("permission policy cannot change during an active operation")
                policy = agent.update_user_permission_policy(action, effect, rule)
            return _ok(permission_policy=policy, scope="global_installation",
                       editable_operations=["add_ask", "add_deny", "revoke_allow"])
        return _call(update)

    def set_session_interaction_mode(self, session_id: str, mode: str):
        return _call(lambda: _ok(session_id=session_id,
                                 interaction_mode=self._manager.set_session_interaction_mode(session_id, mode)))

    def set_default_interaction_mode(self, mode: str):
        return _call(lambda: _ok(default_interaction_mode=self._manager.set_default_interaction_mode(mode)))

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

    def set_session_archived(self, session_id: str, archived: bool):
        return _call(lambda: _ok(state=self._manager.set_session_archived(session_id, archived)))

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
                    if event.get('type') in {'reasoning_delta', 'reasoning_full'}:
                        # Only request-scoped provider text is exposed; discard all
                        # provider-specific metadata and non-text values.
                        text = event.get('text')
                        if isinstance(text, str) and text:
                            selected.append({'sequence': seq, 'type': event['type'],
                                             'session_id': session_id, 'request_id': request_id,
                                             'text': text[:24000]})
                        continue
                    clean = dict(event)
                    if clean.get('type') in ('turn_error', 'model_error'):
                        # Provider exception text is not a safe place for credentials.
                        clean['error'] = 'Ошибка выполнения запроса; подробности доступны только в доверенной диагностике.'
                    selected.append({'sequence': seq, **clean})
                return _ok(events=selected, cursor=hub.sequence)
        return _call(read)

"""Side-effect-free program and data path planning; no automatic migration."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class RuntimePaths:
    program: Path
    data: Path
    settings: Path
    chats: Path
    workspaces: Path
    models: Path
    logs: Path
    skills: Path
    temp: Path
    snapshots: Path
    modules: Path

    @classmethod
    def plan(cls, program: Path, *, data: Path | None = None,
             environ: Mapping[str, str] | None = None, platform: str | None = None):
        """Plan only. No mkdir, migration, deletion, or access to file contents.

        With no explicit data path preserve legacy layout and env precedence. The
        AI_DATA_DIR is explicit opt-in; per-path environment overrides win.
        """
        env = os.environ if environ is None else environ
        platform = os.name if platform is None else platform
        program = Path(program).expanduser().resolve()
        data_value = data if data is not None else str(env.get('AI_DATA_DIR', '')).strip() or None
        data_dir = Path(data_value).expanduser().resolve() if data_value is not None else program
        chat_override = str(env.get('AI_CHAT_DIR', '')).strip()
        workspace_override = str(env.get('AGENT_WORKSPACE_DIR', '')).strip()
        chats = Path(chat_override).expanduser().resolve() if chat_override else data_dir / 'chats'
        if workspace_override:
            workspaces = Path(workspace_override).expanduser().resolve()
        elif data_value is None and platform == 'nt' and not (program / '.workspace_in_install_dir').is_file():
            # Keep the historic D: layout when it exists. If Windows has no D:
            # drive, do not create an invalid path or migrate old data silently.
            if os.name == 'nt' and not Path('D:/').is_dir():
                fallback = str(env.get('LOCALAPPDATA', '')).strip()
                workspaces = (Path(fallback).expanduser() / 'Ai-lokai' if fallback else Path.home() / 'Ai-lokai') / 'agent_workspace'
            else:
                workspaces = Path(r'D:\AI\agent_workspace')
        else:
            workspaces = data_dir / 'agent_workspace'
        return cls(program=program, data=data_dir, settings=data_dir, chats=chats,
                   workspaces=workspaces, models=data_dir / 'models', logs=data_dir / 'server_logs',
                   skills=data_dir / 'skills', temp=data_dir / 'tmp', snapshots=data_dir / 'snapshots',
                   modules=program / 'modules')

    def legacy_file(self, name: str) -> Path:
        """Existing inter-process/config files remain beside the program.

        Do not silently relocate permissions or IPC when AI_DATA_DIR changes:
        old deny rules and cooperating legacy launchers must not be bypassed.
        """
        allowed = {
            'agent_work_mode.txt', 'vision_mode.txt', 'primary_server.conf',
            'agent.pid', 'agent_activity.txt', 'agent_restart.request', 'agent_restart.ack',
            'agent_reviewer.conf', 'permissions.json', 'voice_models.conf', 'last_model.txt',
            'last_reviewer_model.txt', 'blender_path.txt', 'primary_server.pid',
            'reviewer_server.pid', 'picker_setup.request', 'picker_setup.status',
        }
        if name not in allowed:
            raise ValueError('unknown legacy runtime file')
        return self.program / name

    def permissions_file(self, environ: Mapping[str, str] | None = None) -> Path:
        env = os.environ if environ is None else environ
        override = str(env.get('AI_PERMISSIONS', '')).strip()
        return Path(override) if override else self.legacy_file('permissions.json')

    def preview(self):
        """Report existing destinations and basic conflicts; do not inspect contents."""
        result = []
        for name, path in vars(self).items():
            try:
                state = 'directory' if path.is_dir() else 'file' if path.exists() else 'missing'
            except OSError:
                state = 'unknown'
            result.append({'kind': name, 'path': str(path), 'state': state,
                           'conflict': state == 'file'})
        return result

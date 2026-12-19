import json
import os
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

import agent
from desktop_modules import DesktopModuleManager
from windows_app.backend.arena_provider import (
    ArenaRequestBlocked, DesktopArenaProvider,
)


class FakeCredentialStore:
    available = True

    def __init__(self):
        self.value = None

    def get(self):
        return self.value

    def set(self, value):
        self.value = value

    def delete(self):
        self.value = None


class DesktopArenaProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.credentials = FakeCredentialStore()
        self.provider = DesktopArenaProvider(self.root, credential_store=self.credentials)

    def tearDown(self):
        self.tmp.cleanup()

    def configure(self, *, consent=True):
        return self.provider.configure(
            enabled=True, model='arena-auto', max_requests_per_day=5,
            max_output_tokens_per_request=512, max_output_tokens_per_day=1024,
            usd_reservation_per_request='0.01', usd_limit_per_turn='0.02',
            usd_limit_per_day='0.10', consent_to_external_data=consent,
        )

    def test_default_off_and_explicit_consent_are_required(self):
        status = self.provider.status()
        self.assertFalse(status['selected'])
        self.assertFalse(status['ready'])
        self.assertFalse(status['key_configured'])
        with self.assertRaisesRegex(ValueError, 'подтвердите'):
            self.configure(consent=False)
        self.assertFalse(self.provider.config_file.exists())

    def test_module_gate_blocks_before_ledger_reservation(self):
        self.provider.save_key('synthetic-secret', confirmed=True)
        self.configure()
        self.assertTrue(self.provider.status(module_enabled=True)['ready'])
        self.assertFalse(self.provider.status(module_enabled=False)['ready'])
        with self.assertRaises(ArenaRequestBlocked):
            self.provider.reserve_request(
                'arena-auto', {'max_tokens':128, 'messages':[]},
                chat_id='chat-1', turn_id='turn-1', module_enabled=False,
            )
        self.assertEqual(self.provider.ledger.snapshot()['requests_today'], 0)

    def test_reservation_caps_tokens_tracks_exact_usage_and_never_stores_prompt_or_key(self):
        self.provider.save_key('synthetic-secret', confirmed=True)
        self.configure()
        payload = {'model':'arena-auto', 'max_tokens':4096,
                   'messages':[{'role':'user', 'content':'private synthetic prompt'}]}
        reservation = self.provider.reserve_request(
            'arena-auto', payload, chat_id='chat-1', turn_id='turn-1', module_enabled=True,
        )
        self.assertEqual(reservation['max_output_tokens'], 512)
        self.assertEqual(self.provider.ledger.snapshot()['pending_requests'], 1)
        self.provider.finish_request(
            reservation['id'],
            {'prompt_tokens':20, 'completion_tokens':12, 'total_tokens':32,
             'cost':Decimal('0.012345')},
            returned_model='arena-router', finish_reason='stop',
        )
        status = self.provider.status()
        self.assertEqual(status['ledger']['exact_cost_usd_today'], '0.012345')
        self.assertEqual(status['ledger']['recent'][0]['usage']['completion_tokens'], 12)
        self.assertNotIn('synthetic-secret', self.provider.config_file.read_text(encoding='utf-8'))
        with sqlite3.connect(self.root / 'arena_usage_ledger.sqlite3') as db:
            rows = db.execute('SELECT requested_model, usage_json FROM requests').fetchall()
        self.assertNotIn('private synthetic prompt', repr(rows))
        self.assertNotIn('synthetic-secret', repr(rows))
        # The completed provider-reported amount counts against the same chat turn.
        with self.assertRaises(ArenaRequestBlocked):
            self.provider.reserve_request(
                'arena-auto', {'max_tokens':128, 'messages':[]},
                chat_id='chat-1', turn_id='turn-1', module_enabled=True,
            )


class DesktopModuleManagerTests(unittest.TestCase):
    def test_global_toggle_requires_confirmation_and_persists(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = DesktopModuleManager(tmp)
            self.assertTrue(manager.is_enabled('arena'))
            with self.assertRaises(ValueError):
                manager.set_enabled('arena', False, confirmed=False)
            self.assertFalse(manager.state_file.exists())
            status = manager.set_enabled('arena', False, confirmed=True)
            arena = next(item for item in status['modules'] if item['id'] == 'arena')
            self.assertFalse(arena['enabled'])
            self.assertFalse(arena['available'])
            self.assertFalse(manager.is_enabled('arena'))

    def test_corrupt_state_fails_closed_and_only_explicit_restore_replaces_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = DesktopModuleManager(tmp)
            manager.state_file.write_text('{bad json', encoding='utf-8')
            self.assertFalse(manager.is_enabled('coding'))
            before = manager.state_file.read_bytes()
            with self.assertRaises(RuntimeError):
                manager.set_enabled('coding', True, confirmed=True)
            with self.assertRaises(ValueError):
                manager.restore_defaults(confirmed=False)
            self.assertEqual(manager.state_file.read_bytes(), before)
            restored = manager.restore_defaults(confirmed=True)
            self.assertTrue(restored['state_valid'])
            self.assertTrue(all(item['enabled'] for item in restored['modules']))


class DesktopArenaRequestGuardTests(unittest.TestCase):
    def test_missing_guard_fails_closed_before_plain_or_stream_transport(self):
        official = 'https://api.arena.ai/v1'
        env = {'AI_DESKTOP_B1':'1'}
        with mock.patch.object(agent, 'WEB_MODE', True), \
             mock.patch.object(agent, 'DESKTOP_GENERATION_OPTIONS', None), \
             mock.patch.object(agent, 'DESKTOP_ARENA_KEY_PROVIDER', lambda:'synthetic-key'), \
             mock.patch.object(agent, 'DESKTOP_ARENA_REQUEST_GUARD', None), \
             mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(agent.WEB_CANCEL_EVENT, 'is_set', return_value=False), \
             mock.patch.object(agent, '_open_model_json') as plain, \
             mock.patch.object(agent, '_stream_chat_read') as stream:
            with self.assertRaisesRegex(agent.ModelError, 'не настроена'):
                agent._call_model_plain(official, 'arena-auto', [])
            with self.assertRaisesRegex(agent.ModelError, 'не настроена'):
                agent._stream_chat(official, 'arena-auto', [], 10, mock.Mock(), with_tools=False)
        plain.assert_not_called()
        stream.assert_not_called()

    def test_plain_request_is_clamped_and_finished_under_the_scoped_turn(self):
        identity = ('chat-synthetic', 'request-synthetic')
        observed = {}
        finish_calls = []

        def reserve(payload, base_url, request_identity):
            observed['pre_cap'] = payload.get('max_tokens')
            observed['base_url'] = base_url
            observed['identity'] = request_identity
            return {'id':'a' * 32, 'max_output_tokens':64}

        def send(request, timeout):
            observed['request'] = request
            observed['timeout'] = timeout
            return {
                'model':'arena-router',
                'choices':[{'message':{'content':'synthetic answer'}, 'finish_reason':'stop'}],
                'usage':{'prompt_tokens':4, 'completion_tokens':3, 'total_tokens':7,
                         'cost':Decimal('0.001')},
            }

        with mock.patch.object(agent, 'WEB_MODE', False), \
             mock.patch.object(agent, 'MAX_ANSWER_TOKENS', 512), \
             mock.patch.object(agent, 'DESKTOP_ARENA_KEY_PROVIDER', lambda:'synthetic-key'), \
             mock.patch.object(agent, 'DESKTOP_ARENA_REQUEST_GUARD', reserve), \
             mock.patch.object(agent, 'DESKTOP_ARENA_FINISH_HOOK',
                               lambda *args: finish_calls.append(args)), \
             mock.patch.object(agent, '_open_model_json', side_effect=send):
            with agent.web_request_scope(identity):
                answer = agent._call_model_plain(
                    'https://api.arena.ai/v1', 'arena-auto',
                    [{'role':'user', 'content':'private synthetic prompt'}],
                    max_tokens=200,
                )

        self.assertEqual(answer, 'synthetic answer')
        self.assertEqual(observed['pre_cap'], 200)
        self.assertEqual(observed['identity'], identity)
        self.assertEqual(observed['base_url'], 'https://api.arena.ai/v1')
        request_payload = json.loads(observed['request'].data)
        self.assertEqual(request_payload['max_tokens'], 64)
        self.assertEqual(observed['request'].get_header('Authorization'), 'Bearer synthetic-key')
        self.assertEqual(len(finish_calls), 1)
        reservation_id, usage, error, returned_model, finish_reason = finish_calls[0]
        self.assertEqual(reservation_id, 'a' * 32)
        self.assertEqual(usage['completion_tokens'], 3)
        self.assertIsNone(error)
        self.assertEqual(returned_model, 'arena-router')
        self.assertEqual(finish_reason, 'stop')


if __name__ == '__main__':
    unittest.main()

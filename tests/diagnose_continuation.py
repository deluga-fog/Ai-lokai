#!/usr/bin/env python3
"""Standalone synthetic KoboldCpp continuation diagnostic; never executes model output."""
import argparse
import ast
import ipaddress
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SYSTEM = 'You are a test generator. Follow the user instructions precisely. Do not call tools.'
LIMIT = 32
TIMEOUT = 180


def endpoint(base):
    parsed = urllib.parse.urlsplit(base)
    try:
        local = parsed.hostname == 'localhost' or ipaddress.ip_address(parsed.hostname or '').is_loopback
    except ValueError:
        local = False
    if parsed.scheme != 'http' or not local or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('Only an HTTP loopback URL is allowed, for example http://127.0.0.1:5001')
    return base.rstrip('/')


def get_json(url):
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.load(response)


def _collect(choice, result):
    if choice.get('finish_reason') is not None:
        result['finish_reason'] = choice['finish_reason']
    part = choice.get('delta') or choice.get('message') or {}
    result['content'] += part.get('content') or ''
    result['reasoning'] += part.get('reasoning_content') or part.get('reasoning') or ''
    if part.get('tool_calls'):
        result['unexpected_tool_calls'] = True


def request_chat(base, messages, stream, timeout=TIMEOUT, max_tokens=LIMIT, thinking=False):
    payload = {'model': 'local-model', 'messages': messages, 'stream': stream,
               'max_tokens': max_tokens, 'temperature': 0, 'cache_prompt': True,
               'chat_template_kwargs': {'enable_thinking': thinking}}
    if stream:
        payload['stream_options'] = {'include_usage': True}
    request = urllib.request.Request(base + '/v1/chat/completions',
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Accept': 'text/event-stream' if stream else 'application/json'})
    result = {'stream': stream, 'max_tokens_requested': max_tokens, 'messages': messages,
              'content': '', 'reasoning': '', 'finish_reason': None, 'usage': None, 'thinking_requested': thinking,
              'server_stats': {}, 'done_marker': False, 'unexpected_tool_calls': False}
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result['http_status'] = response.status
            result['content_type'] = response.headers.get('Content-Type', '')
            if stream:
                if 'text/event-stream' not in result['content_type'].lower():
                    raise ValueError('Server did not return an SSE stream')
                for raw in response:
                    line = raw.decode('utf-8', 'replace').strip()
                    if not line.startswith('data:'):
                        continue
                    data = line[5:].strip()
                    if data == '[DONE]':
                        result['done_marker'] = True
                        break
                    obj = json.loads(data)
                    if obj.get('usage') is not None:
                        result['usage'] = obj['usage']
                    for key in ('timings', 'prompt_eval_count', 'prompt_eval_duration', 'tokens_cached'):
                        if key in obj:
                            result['server_stats'][key] = obj[key]
                    for choice in obj.get('choices') or []:
                        _collect(choice, result)
            else:
                obj = json.load(response)
                result['usage'] = obj.get('usage')
                for key in ('timings', 'prompt_eval_count', 'prompt_eval_duration', 'tokens_cached'):
                    if key in obj:
                        result['server_stats'][key] = obj[key]
                for choice in obj.get('choices') or []:
                    _collect(choice, result)
        if stream and not result['done_marker']:
            result['error'] = 'SSE stream ended without [DONE]; incomplete transport'
        elif result['finish_reason'] is None:
            result['error'] = 'No finish_reason returned'
    except (OSError, ValueError, TypeError, KeyError, urllib.error.URLError) as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
    result['elapsed_seconds'] = round(time.monotonic() - started, 3)
    result['prompt_tokens'] = (result['usage'] or {}).get('prompt_tokens') if isinstance(result['usage'], dict) else None
    result['completion_tokens'] = (result['usage'] or {}).get('completion_tokens') if isinstance(result['usage'], dict) else None
    return result


def initial_messages(task):
    return [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': task}]


def continuation_messages(task, prefix):
    return initial_messages(task) + [{'role': 'assistant', 'content': prefix}]


def check_length(result):
    if result.get('error'):
        return 'INCONCLUSIVE', 'Transport/protocol error: ' + result['error']
    if isinstance(result.get('completion_tokens'), int) and result['completion_tokens'] > result['max_tokens_requested']:
        return 'FAIL', 'API usage reported more completion tokens than the requested limit.'
    if result['finish_reason'] == 'length':
        return 'PASS', 'The API reported finish_reason=length; generated count is recorded if available.'
    return 'INCONCLUSIVE', 'The generation stopped before a confirmed length limit: ' + str(result['finish_reason'])


def check_syntax(text):
    try:
        ast.parse(text)
        return 'valid'
    except (SyntaxError, ValueError, TypeError):
        return 'invalid_or_incomplete'


def report_test(report, name, status, detail, calls=(), **extra):
    item = {'name': name, 'status': status, 'detail': detail, 'calls': list(calls), **extra}
    report['tests'].append(item)
    print(f'[{status}] {name}: {detail}', flush=True)


def run(report, base, timeout):
    def call(task, stream, prefix=None, thinking=False):
        messages = initial_messages(task) if prefix is None else continuation_messages(task, prefix)
        print(f'  Запрос {len(report["requests"])+1}: {"stream" if stream else "обычный"}, max_tokens=32...', flush=True)
        item = request_chat(base, messages, stream, timeout, thinking=thinking)
        report['requests'].append(item)
        print(f"  finish={item['finish_reason']}, prompt_tokens={item['prompt_tokens']}, "
              f"completion_tokens={item['completion_tokens']}, время={item['elapsed_seconds']}с", flush=True)
        if item.get('error'):
            print('  Ошибка:', item['error'], flush=True)
        return len(report['requests']) - 1, item

    # Long deterministic request is intended to hit the cap; early model stop remains inconclusive.
    long_task = ('Write the integers from 1 to 200 in order, separated by commas. '
                 'Write only the list, without explanation or tools.')
    for stream in (False, True):
        index, result = call(long_task, stream)
        status, detail = check_length(result)
        report_test(report, 'length_' + ('stream' if stream else 'plain'), status, detail, [index])
        if result.get('error'):
            print('  Ошибка API; следующие проверки продолжаются отдельно.', flush=True)

    # Deliberately supplied prefix: a successful continuation is evidence, not proof of exact backend state.
    task = 'Complete the assistant text with the next numbers, as a comma-separated sequence. Do not explain.'
    prefix = '1, 2, 3, 4, 5,'
    for stream in (False, True):
        index, result = call(task, stream, prefix)
        text = result['content'].strip()
        # A syntactically plausible next number is a narrow behavioral check, not proof
        # of exact prompt rendering or preservation of the sampling/KV state.
        numbers = re.findall(r'\d+', text)
        status = ('PASS' if numbers[0] == '6' else 'FAIL') if numbers and not result.get('error') and not result['reasoning'] else 'INCONCLUSIVE'
        detail = ('The first generated number is the expected 6 after the supplied prefix. '
                  'This is behavioral evidence, not proof that the exact prefix or KV state was preserved.'
                  if status == 'PASS' else 'No expected numerical continuation observed; inspect output and errors.')
        report_test(report, 'text_prefill_' + ('stream' if stream else 'plain'), status, detail, [index])

    code_task = 'Continue the incomplete Python source code directly. Return code only, without Markdown.'
    code_prefix = 'def square(x):\n    return x *'
    index, result = call(code_task, False, code_prefix)
    combined = code_prefix + result['content']
    syntax = check_syntax(combined)
    status = ('PASS' if syntax == 'valid' else 'FAIL') if (not result.get('error') and result['content'] and not result['reasoning'] and result['finish_reason'] == 'stop') else 'INCONCLUSIVE'
    report_test(report, 'python_prefill_no_execution', status,
                'Only ast.parse was used; valid syntax is not proof of correct behavior or faithful prefill.',
                [index], syntax=syntax, combined_code=combined)

    generated_code_task = ('Write a Python function named square_table that takes n and returns a list '
                           'of squares from zero through n, including a short docstring. Code only.')
    gen_idx, gen = call(generated_code_task, False)
    if gen.get('error') or gen['finish_reason'] != 'length' or not gen['content'] or gen['reasoning']:
        report_test(report, 'generated_python_truncation', 'INCONCLUSIVE',
                    'No confirmed code-only length truncation; actual generated continuation was not attempted.', [gen_idx])
    else:
        cont_idx, cont = call(generated_code_task, False, gen['content'])
        code = gen['content'] + cont['content']
        syntax = check_syntax(code)
        status = ('PASS' if syntax == 'valid' else 'FAIL') if (not cont.get('error') and cont['content'] and not cont['reasoning'] and cont['finish_reason'] == 'stop') else 'INCONCLUSIVE'
        report_test(report, 'generated_python_truncation', status,
                    'A length-truncated generated prefix was sent as assistant prefill. Only ast.parse '
                    'was used; valid syntax does not prove execution safety or exact continuation.',
                    [gen_idx, cont_idx], syntax=syntax, combined_code=code)

    # Generate actual truncated reasoning, then reconstruct a possible open think prefill. This
    # cannot establish the original raw token stream: the server strips tags and may add its own.
    think_task = 'Think carefully through the arithmetic steps for 17 times 19, then answer with the number.'
    first_index, first = call(think_task, True, thinking=True)
    if first.get('error') or first['finish_reason'] != 'length' or not first['reasoning'] or first['content']:
        report_test(report, 'unfinished_reasoning', 'INCONCLUSIVE',
                    'No confirmed reasoning-only length truncation was returned; continuation not attempted.', [first_index])
    else:
        think_prefix = '<think>\n' + first['reasoning']
        next_index, nxt = call(think_task, True, think_prefix, thinking=True)
        report_test(report, 'unfinished_reasoning', 'INCONCLUSIVE',
                    'Reconstructed <think> prefix sent; inspect both channels. The API stripped original markers, '
                    'so exact token-level continuation and channel correctness are not proven.', [first_index, next_index],
                    reconstructed_prefix=True, continuation_has_error=bool(nxt.get('error')))

    # Use successive full prefixes without intervening user messages.
    task = 'Continue the numbered sequence from the assistant prefix. Only write comma-separated numbers.'
    prefix = '1, 2, 3, 4, 5,'
    indices = []
    for _ in range(3):
        index, result = call(task, True, prefix)
        indices.append(index)
        if result.get('error') or not result['content'] or result['reasoning']:
            break
        prefix += result['content']
    status = 'INCONCLUSIVE'  # Nonempty text across calls does not prove prefix continuity.
    report_test(report, 'three_successive_prefills', status,
                'Full accumulated assistant text was sent on each request; inspect outputs and prompt_tokens. '
                'Repeated prefill acceptance alone does not prove exact continuation.', indices)

    report_test(report, 'kv_cache_reuse', 'INCONCLUSIVE',
                'Wall time and prompt token counts are not cache-hit evidence. Inspect server_stats or the '
                'KoboldCpp SmartCache log for actual matched token counts; no cache claim is inferred.',
                list(range(len(report['requests']))))
    report_test(report, 'input_context_accounting',
                'PASS' if all(r.get('prompt_tokens') is not None for r in report['requests']) else 'INCONCLUSIVE',
                'prompt_tokens comes from API usage only; null means not reported. It may not include '
                'reserved generation tokens or indicate actual KV-cache reuse.', list(range(len(report['requests']))))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:5001')
    parser.add_argument('--timeout', type=int, default=TIMEOUT, help='socket timeout per request in seconds')
    parser.add_argument('--output', type=Path, default=None, help='JSON report path (default: diagnostics/ with timestamp)')
    args = parser.parse_args(argv)
    try:
        base = endpoint(args.base_url)
        if args.timeout < 1:
            raise ValueError('Timeout must be positive')
    except ValueError as exc:
        parser.error(str(exc))
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    path = args.output or Path(__file__).resolve().parent.parent / 'diagnostics' / f'continuation_{stamp}.json'
    report = {'created_utc': datetime.now(timezone.utc).isoformat(), 'base_url': base,
              'model_info': None, 'backend_version': None, 'tests': [], 'requests': [],
              'safety': 'Synthetic prompts only. No chat history, Blender or execution of generated code.',
              'interpretation': 'PASS is a limited observation, not proof of exact token or KV-cache continuity. FAIL is a failed behavioral check, not necessarily a backend defect. Thinking is requested via chat_template_kwargs; the model may ignore it.'}
    exit_code = 0
    try:
        report['backend_version'] = get_json(base + '/api/extra/version')
        report['model_info'] = get_json(base + '/api/v1/model')
        print('KoboldCpp:', report['backend_version'].get('version', '?'),
              '| Модель:', report['model_info'].get('result', '?'), flush=True)
        run(report, base, args.timeout)
    except (KeyboardInterrupt, OSError, ValueError, TypeError, urllib.error.URLError) as exc:
        report['interrupted_or_error'] = f'{type(exc).__name__}: {exc}'
        print('Диагностика остановлена:', report['interrupted_or_error'], flush=True)
        exit_code = 1
    finally:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('x', encoding='utf-8') as file:
                json.dump(report, file, ensure_ascii=False, indent=2)
            print('JSON-отчёт:', path.resolve(), flush=True)
        except OSError as exc:
            print('Не удалось сохранить отчёт:', exc, file=sys.stderr, flush=True)
            exit_code = 1
    return exit_code


if __name__ == '__main__':
    raise SystemExit(main())

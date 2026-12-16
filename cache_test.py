"""Проверка кэша промпта на сервере (запускать на ПК при запущенной модели).
Шлёт два запроса с одинаковым длинным префиксом и разными хвостами.
Если кэш работает, второй запрос заметно быстрее и prompt_tokens обрабатываются частично.
Использование: python cache_test.py [base_url] [model]
"""
import json, sys, time, urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5001/v1"
MODEL = sys.argv[2] if len(sys.argv) > 2 else "local-model"

PREFIX = ("Ты тестовый помощник. Отвечай одним словом. " +
          "Это фиксированный длинный текст для проверки кэша префикса. " * 300)

def ask(tail: str):
    body = {"model": MODEL, "stream": False, "max_tokens": 5, "cache_prompt": True,
            "messages": [{"role": "system", "content": PREFIX},
                         {"role": "user", "content": tail}]}
    req = urllib.request.Request(BASE.rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    t = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        data = json.loads(r.read().decode("utf-8"))
    return time.time() - t, (data.get("usage") or {}).get("prompt_tokens")

for n, tail in enumerate(["раз", "два", "раз"], 1):
    secs, ptok = ask(tail)
    print(f"запрос {n} ({tail}): {secs:.1f} с, prompt_tokens={ptok}")
print("Если запросы 2 и 3 заметно быстрее запроса 1 - кэш работает.")
print("Если все три одинаковые по времени - сервер пересчитывает префикс каждый раз.")

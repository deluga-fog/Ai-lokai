"""Built-in tool adapter; effects are delegated to the core service.

The context is a one-shot capability supplied by the core only after its
availability checks. The final operation, path validation and consent remain
inside core-owned services.
"""

def handle(context, args):
    if not isinstance(args, dict) or not isinstance(args.get("query"), str) or not args["query"].strip():
        return "Нужна непустая строка query; поиск не выполнен."
    payload = {"query": args["query"]}
    if isinstance(args.get("read"), str):
        payload["read"] = args["read"]
    return context.execute(payload)

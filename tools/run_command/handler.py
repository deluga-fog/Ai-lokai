"""Built-in tool adapter; effects are delegated to the core service.

The context is a one-shot capability supplied by the core only after its
availability checks. The final operation, path validation and consent remain
inside core-owned services.
"""

def handle(context, args):
    if not isinstance(args, dict) or not isinstance(args.get("command"), str) or not args["command"].strip():
        return "Нужна непустая строка command; команда не выполнена."
    return context.execute({"command": args["command"]})

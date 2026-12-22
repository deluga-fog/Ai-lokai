"""Built-in tool adapter; effects are delegated to the core service.

The context is a one-shot capability supplied by the core only after its
availability checks. The final operation, path validation and consent remain
inside core-owned services.
"""

def handle(context, args):
    if not isinstance(args, dict) or not isinstance(args.get("action"), str):
        return "Нужно строковое поле action; Blender не запущен."
    return context.execute(dict(args))

"""Built-in tool adapter; effects are delegated to the core service.

The context is a one-shot capability supplied by the core only after its
availability checks. The final operation, path validation and consent remain
inside core-owned services.
"""

def handle(context, args):
    if not isinstance(args, dict) or not isinstance(args.get("path"), str) or not isinstance(args.get("content"), str):
        return "Нужны строковые поля path и content; файл не изменён."
    mode = args.get("mode", "overwrite")
    if not isinstance(mode, str):
        return "Неверный режим записи; файл не изменён."
    return context.execute({"path": args["path"], "content": args["content"], "mode": mode})

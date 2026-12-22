"""Built-in tool adapter; effects are delegated to the core service.

The context is a one-shot capability supplied by the core only after its
availability checks. The final operation, path validation and consent remain
inside core-owned services.
"""

def handle(context, args):
    if not isinstance(args, dict) or not isinstance(args.get("url"), str) or not isinstance(args.get("path"), str):
        return "Нужны строковые поля url и path; файл не скачан."
    return context.execute({"url": args["url"], "path": args["path"]})

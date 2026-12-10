import importlib


def load_dynamically(name: str) -> object:
    mod_a = importlib.import_module("app.targets")
    mod_b = __import__("app.targets")
    exec("import app.targets")
    mod_c = eval("__import__('app.targets')")
    return (mod_a, mod_b, mod_c, name)

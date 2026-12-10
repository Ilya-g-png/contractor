def sync_fn() -> None:
    import os
    from app.targets import Alpha


async def async_fn() -> None:
    from . import targets


class Container:
    import json

    def method(self) -> None:
        from app.targets import Beta


def control_flow(flag: bool, items: list[int], ctx: object) -> None:
    if flag:
        import math
    else:
        import statistics

    for _ in items:
        import itertools
    else:
        import functools

    while False:
        import time

    with ctx:
        import contextlib

    try:
        import pathlib
    except RuntimeError:
        import traceback
    else:
        import logging
    finally:
        import sys

    match flag:
        case True:
            import re
        case _:
            import string

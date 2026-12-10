import typing
import typing as t
from typing import TYPE_CHECKING, TYPE_CHECKING as TC
import typing_extensions as te
from typing_extensions import TYPE_CHECKING as TE_TC

from app.targets import Alpha

if TYPE_CHECKING:
    from app.targets import Alpha
    if True:
        import decimal
    def nested_in_tc() -> None:
        import fractions
else:
    import csv

if TC:
    import uuid

if typing.TYPE_CHECKING:
    import datetime

if t.TYPE_CHECKING:
    import collections

if TE_TC:
    import zoneinfo

if te.TYPE_CHECKING:
    import enum

if not TYPE_CHECKING:
    import bisect

if TYPE_CHECKING and True:
    import heapq

if TYPE_CHECKING or False:
    import array


def shadowed_param(TYPE_CHECKING: bool) -> None:
    if TYPE_CHECKING:
        import pickle


def shadowed_assign() -> None:
    TYPE_CHECKING = True
    if TYPE_CHECKING:
        import shelve

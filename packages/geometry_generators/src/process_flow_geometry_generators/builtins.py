"""Explicit registration of the generators shipped with Process Flow."""

from __future__ import annotations

from .dram import DramGenerator
from .hbm import HbmGenerator
from .lsi import LsiGenerator
from .registry import GeometryGeneratorRegistry
from .soc import SocGenerator
from .substrate import SubstrateGenerator
from .support import FrameGenerator, PanelCarrierGenerator, WaferCarrierGenerator
from .vrm import VrmGenerator
from .wafer_dmy import WaferDmyGenerator


def register_builtin_generators(registry: GeometryGeneratorRegistry) -> None:
    for generator in (
        HbmGenerator(), DramGenerator(),
        WaferCarrierGenerator(), PanelCarrierGenerator(), LsiGenerator(), SocGenerator(),
        WaferDmyGenerator(), VrmGenerator(), FrameGenerator(), SubstrateGenerator(),
    ):
        registry.register(generator)

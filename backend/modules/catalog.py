"""Explicit list of Engineering OS modules (no directory scanning)."""
from __future__ import annotations

from .graph.module import MODULE as GRAPH
from .mathlab.module import MODULE as MATHLAB
from .research.module import MODULE as RESEARCH
from .robotics.module import MODULE as ROBOTICS
from .university.module import MODULE as UNIVERSITY

MODULES: list = [UNIVERSITY, MATHLAB, ROBOTICS, GRAPH, RESEARCH]

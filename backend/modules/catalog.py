"""Explicit list of Engineering OS modules (no directory scanning)."""
from __future__ import annotations

from .assistant.module import MODULE as ASSISTANT
from .career.module import MODULE as CAREER
from .graph.module import MODULE as GRAPH
from .hardware.module import MODULE as HARDWARE
from .mathlab.module import MODULE as MATHLAB
from .mentor.module import MODULE as MENTOR
from .projects.module import MODULE as PROJECTS
from .research.module import MODULE as RESEARCH
from .robotics.module import MODULE as ROBOTICS
from .today.module import MODULE as TODAY
from .university.module import MODULE as UNIVERSITY
from .venture.module import MODULE as VENTURE

MODULES: list = [UNIVERSITY, MATHLAB, ROBOTICS, GRAPH, RESEARCH, HARDWARE, PROJECTS, MENTOR, VENTURE, CAREER, TODAY, ASSISTANT]

"""Engine registry. The control plane only needs adapters and package metadata."""

from .openmm_engine import openmm_task
from .tmol_engine import tmol_task

ENGINES = {"openmm": openmm_task, "tmol": tmol_task}

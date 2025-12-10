from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..config.models import Case, ModelEntry


@dataclass
class Task:
    case: Case
    model: ModelEntry


@dataclass
class RunPlan:
    """执行计划：将通过本地检查的用例与所选模型组合成任务。"""

    tasks: list[Task] = field(default_factory=list)
    requests_per_task: int = 1

    @property
    def expected_requests(self) -> int:
        return len(self.tasks) * self.requests_per_task

    def summary(self) -> dict[str, Any]:
        models: list[str] = []
        for task in self.tasks:
            if task.model.alias not in models:
                models.append(task.model.alias)
        return {
            "task_count": len(self.tasks),
            "case_count": len({task.case.id for task in self.tasks}),
            "models": models,
            "expected_requests": self.expected_requests,
        }


def build_plan(cases: list[Case], models: list[ModelEntry]) -> RunPlan:
    """默认每个用例与模型组合只运行一次，顺序执行。"""
    return RunPlan(tasks=[Task(case=case, model=model) for case in cases for model in models])

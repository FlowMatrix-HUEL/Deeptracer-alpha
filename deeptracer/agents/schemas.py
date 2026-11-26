from pydantic import BaseModel, Field


class StructureAgentResult(BaseModel):
    summary: str = Field(description="用简体中文写一段结构摘要。")
    focus_function: str = Field(description="学习者应优先阅读的函数名（保持代码中的原始标识符）。")
    points: list[str] = Field(description="用简体中文写三条简洁的结构要点。")


class PerformanceAgentResult(BaseModel):
    summary: str = Field(description="用简体中文写一段简短的性能说明。")
    hottest_function: str = Field(description="最相关的热点函数名（保持代码中的原始标识符）。")
    points: list[str] = Field(description="用简体中文写三条简洁的性能要点。")


class MemoryAgentResult(BaseModel):
    summary: str = Field(description="用简体中文写一段简短的内存说明。")
    focus_area: str = Field(description="最相关的内存热点位置，用简体中文描述。")
    points: list[str] = Field(description="用简体中文写三条简洁的内存要点。")


class SuggestionItem(BaseModel):
    id: str = Field(description="Stable suggestion id in kebab-case.")
    title: str = Field(description="用简体中文写的简短标题。")
    priority: str = Field(description="用简体中文写的优先级标签，沿用本地建议里的中文标签。")
    confidence: str = Field(description="用简体中文写的置信度标签。")
    impact: str = Field(description="用简体中文写的预期影响。")
    risk: str = Field(description="用简体中文写的风险标签。")
    file: str = Field(description="Display file label.")
    note: str = Field(description="用简体中文写的一行说明。")
    explanation: str = Field(description="用简体中文写的详细解释。")
    diff: list[list] = Field(description="Diff preview rows as [line, marker, text, kind].")
    based_on_suggestion_id: str = Field(
        default="",
        description="Exact local suggestion id this item is based on, if applicable.",
    )
    anchor_ids: list[str] = Field(
        default_factory=list,
        description="Exact local code-anchor ids relevant to this suggestion.",
    )


class RefactorAgentResult(BaseModel):
    suggestions: list[SuggestionItem] = Field(description="One to three concrete suggestions.")


class TeachingAgentResult(BaseModel):
    overview: str = Field(description="用简体中文写给初学者的整体说明。")
    beginner_tip: str = Field(description="用简体中文写给初学者的实用提示。")
    next_step: str = Field(description="用简体中文写的最合适的下一步操作。")

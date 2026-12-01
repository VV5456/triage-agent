"""Structured outputs the LLM must return. LangChain turns these into a function schema."""

from pydantic import BaseModel, Field


class SearchPlan(BaseModel):
    """Search queries for finding duplicate issues and the code involved."""

    issue_queries: list[str] = Field(
        description="2-3 short keyword queries (3-6 words each) to find similar existing issues"
    )
    code_queries: list[str] = Field(
        description="1-2 code identifiers (function/class names) to search the source code for"
    )


class DuplicateCandidate(BaseModel):
    number: int = Field(description="Issue number of a likely duplicate, taken from the candidates")
    reason: str = Field(description="One sentence: why it is the same problem")
    confidence: float = Field(ge=0, le=1, description="0-1, how sure you are it is a duplicate")


class FileRef(BaseModel):
    path: str = Field(description="File path from the code search results")
    reason: str = Field(description="One sentence: why this file is involved")


class TriageResult(BaseModel):
    """The triage of one GitHub issue."""

    summary: str = Field(description="One or two sentences restating the problem")
    duplicates: list[DuplicateCandidate] = Field(
        description="Likely duplicates, most likely first. Empty if none really match."
    )
    labels: list[str] = Field(description="Labels to apply, chosen ONLY from the repo's label list")
    files: list[FileRef] = Field(description="Up to 3 source files probably involved")
    reply: str = Field(description="A short, friendly reply to the issue author (markdown)")
    needs_more_search: bool = Field(
        description="True only if the candidates look unrelated and different queries could find a duplicate"
    )
    follow_up_queries: list[str] = Field(
        default_factory=list, description="New keyword queries to try if needs_more_search is true"
    )

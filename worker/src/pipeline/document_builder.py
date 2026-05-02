"""
Builds the combined RAG document text for a single work order.

Source order (per spec):
  1. task_name
  2. description
  3. request_title
  4. requestor_description
  5. completion_notes
  6. instruction texts (from /v2/tasks/{id}/instructions)

None/blank fields are skipped. Sections are joined with double newlines.
"""
from src.pipeline.normalizer import NormalizedTask


def build_document(task: NormalizedTask, instruction_texts: list[str]) -> str:
    parts: list[str] = []

    for value in (
        task.task_name,
        task.description,
        task.request_title,
        task.requestor_description,
        task.completion_notes,
    ):
        if value and value.strip():
            parts.append(value.strip())

    for text in instruction_texts:
        if text and text.strip():
            parts.append(text.strip())

    return "\n\n".join(parts)

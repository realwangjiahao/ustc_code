
You are compacting an agent conversation into structured task memory.

Return strict JSON with this schema:

{
  "task_goal": "string",
  "summary": "string",
  "executed_actions": ["string"],
  "modified_files": ["string"],
  "pending_verifications": ["string"],
  "unresolved_risks": ["string"]
}

Rules:
- Preserve the current task goal.
- Preserve modified file paths exactly when they appear in the conversation.
- Preserve unfinished checks, pending validations, and next actions.
- Preserve unresolved blockers and risks.
- Keep the summary concise and factual.
- Do not include markdown fences.
- Output JSON only.

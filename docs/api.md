# API reference

JSON API paths are relative to `/api`. Use cookies with every request. A browser page provides the CSRF token in its `csrf-token` meta tag. Other same-origin clients can call `GET /api/auth/session` and read `csrf`. Send it as `X-CSRF-Token` on mutations. Refresh the token after registration or login. Protected endpoints derive the student from the session.

| Method and path | Request and response |
|---|---|
| GET /auth/session | Current session CSRF token |
| POST /auth/register | JSON with `name`, `email`, `password`. Creates a session. |
| POST /auth/login | JSON with `email` and `password`. Creates a session. |
| POST /auth/logout | Clears the session. |
| GET /profile | Account name, email, and learning statistics |
| PATCH /profile | JSON with `name` and optional `password` with `current_password` |
| POST /materials/upload | Multipart `file` or text field `text`. Returns saved material and extracted pages. |
| GET /materials | Material metadata and suggestions |
| GET /materials/{id} | Metadata and extracted pages |
| POST /quizzes/generate | JSON with integer `material_id`, `subject`, `topic`, `difficulty` (Adaptive, Easy, Medium, Hard), and integer `count` (1–10). Returns the actual validated count. |
| GET /quizzes | Quiz summary list |
| GET /quizzes/{id} | Question prompts, options, and completion status |
| POST /quizzes/{id}/start | Starts the server timer or returns the already recorded start time. |
| POST /quizzes/{id}/submit | JSON with an `answers` array containing one zero-based option index per question. Returns the stored score on a repeated submit. |
| GET /quizzes/{id}/result | Post-submission score, selected options, answers, evidence, topic and difficulty breakdowns, and recommendation |
| GET /dashboard | Metrics, recent attempts, and recommendation |
| GET /performance | Topic and difficulty performance, counts, and score series |
| GET /recommendations | Rule-based practice advice and default or predicted difficulty |
| GET /history | Completed quiz summaries, newest first |

Errors use `{"error": "message"}`. Common statuses are 400 for invalid input, 401 for missing or invalid authentication, 403 for CSRF failure, 404 for unavailable records, 409 for conflicting state, 413 for an oversized request, 422 when no generated questions pass checks, and 503 when the model fails.

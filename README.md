# Recall

Recall turns study notes into multiple-choice quizzes and uses saved results to suggest what to practise next. The website uses Flask, Jinja, Bootstrap, JavaScript, Chart.js, SQLite, and SQLAlchemy. The AI pipeline uses NLTK, TF-IDF, PyTorch, FLAN-T5, and a trained scikit-learn model.

## Run locally

Use Python 3.11–3.13. From this folder, run:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
HF_HOME="$PWD/.model-cache" .venv/bin/flask --app quizsite:create_app run --host=0.0.0.0 --port=8765
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`, set `$env:HF_HOME = "$PWD/.model-cache"`, then run `python -m flask --app quizsite:create_app run --host=0.0.0.0 --port=8765`. Open [the local website](http://127.0.0.1:8765), create a student account, and add study material. Choose **Generate quiz** to run the real Transformer. The first run downloads model weights and may take longer than later requests. The app caches the model in memory per process. The SQLite database starts empty in `instance/quiz.db`.

Keep the Flask process running while using the preview. On macOS, Apple's AirPlay receiver can occupy port 5000 and return HTTP 403. If 8765 is occupied, choose a free port and use the same port in both the command and preview URL. The development server binds to all interfaces for preview support. Use `--host=127.0.0.1` for direct local-only access if forwarding is unnecessary.

Open [the health endpoint](http://127.0.0.1:8765/health) to verify that Flask can query the database. The health check does not load model weights.

To try a first quiz, paste this passage and request one question about photosynthesis:

> Chlorophyll is the green pigment that absorbs light energy for photosynthesis in plants. Photosynthesis converts carbon dioxide and water into glucose and releases oxygen. Stomata are small openings on leaves that regulate gas exchange. Chloroplasts are organelles that carry out photosynthesis. Glucose stores chemical energy and can be converted into starch. The vascular tissue called xylem transports water from the roots to the leaves.

For offline use, download the model once with `python -c 'from quizsite.generation import load_model; load_model()'`. Set `HF_HOME` to the same writable cache directory each time if you set a custom cache path. After prefetching, set `HF_HUB_OFFLINE=1` to use cached files. `QUIZ_MODEL` and `QUIZ_MODEL_REVISION` can set the Hugging Face checkpoint and revision. Compatible settings require an encoder–decoder model distributed with safetensors.

## Test and train

```sh
python -m pytest -q
python train_difficulty.py
```

The tests cover auth, CSRF, account ownership, TXT/PDF extraction, errors, and quiz grading. The default quiz test substitutes model outputs so it can run without downloading weights. Run `LIVE_MODEL_TEST=1 python -m pytest -q` to also verify real FLAN-T5 inference through quiz generation, grading, and dashboard updates. Train with `python train_difficulty.py --csv your_responses.csv --output artifacts/difficulty-real.joblib` and set `DIFFICULTY_MODEL` to that trusted artifact path to use it. The CSV requires pseudonymous `student_id`, `topic`, `difficulty`, binary `correct`, and ISO 8601 `completed_at`. Give responses from one quiz the same completion time so its other answers cannot leak into its features. Never load artifacts from untrusted sources. Restart the app after replacing a model.

The included model was trained on simulated responses. See the [measured experiment output](artifacts/difficulty-v1.json) and [academic notes](docs/project.md).

## Deployment

Use a Python host or VM with a persistent writable volume, TLS termination, and enough RAM for the model and an inference request. Run one process initially to avoid loading multiple copies of the weights. Set `SECRET_KEY` to a stable random deployment secret, `COOKIE_SECURE=1` when serving over HTTPS, `DATABASE_URL=sqlite:////absolute/persistent/path/quiz.db`, and `HF_HOME` to a persistent model cache directory. Set the database directory before starting. Generate a secret with `python -c 'import secrets; print(secrets.token_hex(32))'` and keep it out of the repository.

```sh
gunicorn --workers 1 --threads 4 --timeout 180 --bind 0.0.0.0:8000 'quizsite:create_app()'
```

Prefetch the model and measure request time and peak memory on the host before opening the service to users. Place it behind a reverse proxy with login and inference rate limits, a bounded upload limit, and an upstream timeout suited to measured generation time. For public uploads, isolate PDF parsing and impose CPU and memory limits. Keep SQLite backups and use migrations as the schema evolves. PostgreSQL can replace SQLite when shared storage or write concurrency warrants it, with the corresponding database driver and a migration plan.

See the [API reference](docs/api.md) for routes and request formats.

### Atlas and Vercel

For MongoDB, set `MONGODB_URI` to the Atlas database connection URI and, optionally, set `MONGODB_DATABASE` to the target database name. Use a database user with access scoped to that database. Run `flask --app quizsite:create_app init-mongo` once with those variables to create unique indexes. Switching storage starts with the collections in the selected MongoDB database. Existing SQLite records stay in SQLite.

Import this project in Vercel using Flask. Configure `MONGODB_URI` and a stable random `SECRET_KEY` as server-side environment variables. Configure Atlas network access for the deployment. Use Fluid compute and verify Large Functions support for the CPU PyTorch bundle. First inference downloads FLAN-T5 into temporary function storage, so test cold-start latency, memory, and bundle size on the target plan before relying on the deployment. Hosted uploads are capped at 4 MiB to fit the standard request limit.

If a topic has too few usable passages, choose **Whole document** on the Generate page to practise across the uploaded material. The generation notice reports when fill-in-the-blank questions supplement validated Transformer drafts.

### Render

Create a Python Web Service from the GitHub repository. Use `pip install -r requirements.txt` as the build command and the following start command:

```sh
flask --app quizsite:create_app init-mongo && gunicorn --workers 1 --threads 4 --timeout 180 --bind "0.0.0.0:$PORT" app:app
```

Set the health check path to `/health`. Enter `MONGODB_URI` and `SECRET_KEY` as server-side environment variables. The database user needs access to the configured database and permission to create its indexes. Add the Render service's outbound IP ranges to the Atlas project access list. Render's filesystem is ephemeral on free instances, so Atlas holds accounts, materials, quizzes, and results. Test FLAN-T5 generation on the selected compute plan before sharing the service URL.


The Render deployment can use an internal managed PostgreSQL URL in `DATABASE_URL` with the existing `SECRET_KEY`. In PostgreSQL mode, omit the `init-mongo` prefix from the start command. Quiz generation on Render defaults to source-based questions to fit the Free instance. Set `QUIZ_ENABLE_TRANSFORMER=1` on a deployment with sufficient compute to enable local FLAN-T5 inference. Render's Free PostgreSQL plan expires after 30 days.

#### Move existing Render data to Atlas

Deploy with `RECALL_READ_ONLY=1` on PostgreSQL and wait for that release to go
live before taking a backup and copying data. Keep the source `DATABASE_URL`
and `SECRET_KEY`, and configure `MONGODB_URI` with a dedicated
Atlas database user's driver connection string and `MONGODB_DATABASE` with a
new database name. The user needs read/write and index permissions on that
database. Use the following start command with `RECALL_DATABASE_BACKEND=mongodb`:

```sh
python -m quizsite.migrate_postgres && gunicorn --workers 1 --threads 4 --timeout 180 --bind "0.0.0.0:$PORT" app:app
```

The migration copies account hashes, study materials, quizzes, and attempts,
preserves their IDs, and verifies the copied documents before recording
completion. Check `/health`, sign in with an existing account, and verify its
history before setting `RECALL_READ_ONLY=0` and redeploying. Subsequent restarts use the completion record.
Keep the PostgreSQL backup for rollback.

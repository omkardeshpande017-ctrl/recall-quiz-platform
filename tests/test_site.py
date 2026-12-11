import os
from io import BytesIO

import pytest
from pypdf import PdfWriter

from quizsite import create_app, generation
from quizsite.personalization import estimate
from train_difficulty import historical_features, simulate

NOTES = (
    "Chlorophyll absorbs sunlight during photosynthesis. Plants use carbon dioxide and water "
    "to make glucose. Oxygen is released through stomata. Chloroplasts contain chlorophyll."
)


@pytest.fixture
def app():
    return create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "test-only"})


def request(client, path, method="GET", payload=None, **kwargs):
    headers = {}
    if method != "GET":
        headers["X-CSRF-Token"] = client.get("/api/auth/session").json["csrf"]
    if payload is not None:
        kwargs["json"] = payload
    return client.open("/api" + path, method=method, headers=headers, **kwargs)


def register(client, email="learner@example.org"):
    return request(client, "/auth/register", "POST", {
        "name": "Learner", "email": email, "password": "test-password-1",
    })


def data_for_generation(client):
    response = request(client, "/materials/upload", "POST", data={"text": NOTES})
    assert response.status_code == 201
    assert response.json["topics"]
    return {"material_id": response.json["id"], "topic": "Photosynthesis", "subject": "Biology",
            "difficulty": "Adaptive", "count": 1}


def test_accounts_pages_and_csrf(app):
    client = app.test_client()
    for path in ("/", "/login", "/register"):
        assert client.get(path).status_code == 200
    assert client.get("/dashboard").status_code == 302
    assert client.get("/api/dashboard").status_code == 401
    assert client.post("/api/auth/register", json={}).status_code == 403
    assert register(client).status_code == 201
    for path in ("/dashboard", "/materials", "/generate", "/learning", "/history", "/profile", "/attempt/1", "/results/1"):
        assert client.get(path).status_code == 200
    assert request(client, "/profile", "PATCH", {
        "name": "Learner 2", "current_password": "test-password-1", "password": "test-password-2",
    }).status_code == 200
    assert request(client, "/auth/logout", "POST").status_code == 200
    assert request(client, "/auth/login", "POST", {
        "email": "learner@example.org", "password": "test-password-1",
    }).status_code == 401
    assert request(client, "/auth/login", "POST", {
        "email": "learner@example.org", "password": "test-password-2",
    }).status_code == 200


def test_read_only_allows_existing_students_to_sign_in(app):
    client = app.test_client()
    assert register(client).status_code == 201
    app.config["RECALL_READ_ONLY"] = True
    assert register(app.test_client(), "new@example.org").status_code == 503
    assert request(client, "/materials/upload", "POST", data={"text": NOTES}).status_code == 503
    assert request(client, "/auth/logout", "POST").status_code == 200
    assert request(client, "/auth/login", "POST", {
        "email": "learner@example.org", "password": "test-password-1",
    }).status_code == 200


def test_quiz_end_to_end_and_isolation(app, monkeypatch):
    client = app.test_client()
    register(client)
    assert request(client, "/dashboard").json["stats"]["quizzes"] == 0
    data = data_for_generation(client)
    # Replace only model inference. Extraction, ranking, validation, and grading are real.
    monkeypatch.setattr(generation, "ask", lambda *_: "Which pigment absorbs sunlight during photosynthesis?")
    monkeypatch.setattr(generation, "answer_question", lambda *_: "chlorophyll")
    created = request(client, "/quizzes/generate", "POST", data)
    assert created.status_code == 201
    quiz = "/quizzes/" + str(created.json["id"])
    detail = request(client, quiz).json
    assert len(detail["questions"]) == 1
    question = detail["questions"][0]
    assert set(question) == {"prompt", "options"}
    answer = question["options"].index("chlorophyll")
    other = app.test_client()
    register(other, "other@example.org")
    assert request(other, quiz).status_code == 404
    assert request(other, "/materials/" + str(data["material_id"])).status_code == 404
    assert request(client, quiz + "/result").status_code == 404
    assert request(client, quiz + "/submit", "POST", {"answers": [answer]}).status_code == 409
    assert request(client, quiz + "/start", "POST").status_code == 200
    assert request(client, quiz + "/submit", "POST", {"answers": [True]}).status_code == 400
    graded = request(client, quiz + "/submit", "POST", {"answers": [answer]})
    assert graded.json["percentage"] == 100
    assert request(client, quiz + "/submit", "POST", {"answers": [(answer + 1) % 4]}).json == graded.json
    saved_result = request(client, quiz + "/result").json
    assert saved_result["responses"][0]["is_correct"]
    assert saved_result["breakdown"]["topics"]["Photosynthesis"]["accuracy"] == 100
    assert saved_result["breakdown"]["difficulty"]["Medium"]["accuracy"] == 100
    assert request(client, "/dashboard").json["stats"]["answered"] == 1
    assert len(request(client, "/history").json) == 1


def test_uploads_and_generation_error(app, monkeypatch):
    client = app.test_client()
    register(client)
    assert request(client, "/materials/upload", "POST", data={"text": "short"}).status_code == 400
    assert request(client, "/materials/upload", "POST", data={"file": (BytesIO(b"bad"), "bad.pdf")}).status_code == 400
    assert request(client, "/materials/upload", "POST", data={"file": (BytesIO(NOTES.encode()), "notes.txt")}).status_code == 201
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=700, height=300)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 10 Tf 20 200 Td ({NOTES}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = BytesIO()
    writer.write(buffer)
    buffer.seek(0)
    pdf = request(client, "/materials/upload", "POST", data={"file": (buffer, "notes.pdf")})
    assert pdf.status_code == 201
    assert "Chlorophyll" in pdf.json["pages"][0]
    data = data_for_generation(client)

    def unavailable(*_):
        raise OSError("model offline")

    monkeypatch.setattr(generation, "generate", unavailable)
    assert request(client, "/quizzes/generate", "POST", data).status_code == 503
    assert request(client, "/quizzes").json == []


def test_difficulty_artifact_and_features():
    rows = historical_features(simulate())
    assert rows.prior_attempts.min() == 5
    assert rows.prior_accuracy.between(0, 1).all()
    stats = {"answered": 10, "correct": 7, "topics": {"Biology": {"accuracy": 70, "correct": 7, "count": 10}}}
    prediction = estimate(stats, "Biology")
    assert set(prediction["probabilities"]) == {"Easy", "Medium", "Hard"}
    assert prediction["method"].endswith("simulated responses")


@pytest.mark.skipif(os.getenv("LIVE_MODEL_TEST") != "1", reason="requires cached or downloadable FLAN-T5")
def test_live_transformer_quiz(app):
    client = app.test_client()
    assert register(client).status_code == 201
    notes = (
        "Chlorophyll is the green pigment that absorbs light energy for photosynthesis in plants. "
        "Photosynthesis converts carbon dioxide and water into glucose and releases oxygen. "
        "Stomata are small openings on leaves that regulate gas exchange. "
        "Chloroplasts are organelles that carry out photosynthesis. "
        "Glucose stores chemical energy and can be converted into starch. "
        "The vascular tissue called xylem transports water from the roots to the leaves."
    )
    material = request(client, "/materials/upload", "POST", data={"text": notes}).json
    generated = request(client, "/quizzes/generate", "POST", {
        "subject": "Biology", "topic": "Photosynthesis", "difficulty": "Medium",
        "count": 1, "material_id": material["id"],
    })
    assert generated.status_code == 201, generated.json
    quiz = "/quizzes/" + str(generated.json["id"])
    question = request(client, quiz).json["questions"][0]
    assert question["prompt"].endswith("?")
    assert "chlorophyll" in question["options"]
    assert request(client, quiz + "/start", "POST").status_code == 200
    assert request(client, quiz + "/submit", "POST", {
        "answers": [question["options"].index("chlorophyll")],
    }).json["percentage"] == 100
    assert request(client, "/dashboard").json["stats"]["answered"] == 1


def test_health_reports_database_without_loading_model(app, monkeypatch):
    def unexpected_load():
        pytest.fail("A health check must not load the Transformer")

    monkeypatch.setattr(generation, "load_model", unexpected_load)
    response = app.test_client().get("/health")
    assert response.status_code == 200
    assert response.json == {"status": "ok", "database": "reachable"}


def test_rejected_transformer_draft_uses_source_completion(app, monkeypatch):
    client = app.test_client()
    assert register(client).status_code == 201
    data = data_for_generation(client)
    monkeypatch.setattr(generation, "ask", lambda *_: "invalid draft")
    response = request(client, "/quizzes/generate", "POST", data)
    assert response.status_code == 201
    assert response.json["source_completions"] == 1
    quiz = "/quizzes/" + str(response.json["id"])
    question = request(client, quiz).json["questions"][0]
    assert "____" in question["prompt"]
    assert len(set(question["options"])) == 4
    assert "correct" not in question


@pytest.mark.parametrize("topic", ["Whole document", "unmatched-topic"])
def test_whole_document_with_rejected_model_drafts(app, monkeypatch, topic):
    client = app.test_client()
    assert register(client).status_code == 201
    data = data_for_generation(client)
    data["topic"] = topic
    monkeypatch.setattr(generation, "ask", lambda *_: "invalid draft")
    response = request(client, "/quizzes/generate", "POST", data)
    assert response.status_code == 201
    assert response.json["topic"] == "Whole document"
    assert response.json["used_whole_document"] == (topic != "Whole document")
    assert response.json["source_completions"] == 1


@pytest.mark.skipif(not os.getenv("TEST_MONGODB_URI"), reason="requires a disposable MongoDB server")
def test_mongo_storage_roundtrip(monkeypatch):
    from uuid import uuid4

    from quizsite import storage

    app = create_app({
        "TESTING": True, "SECRET_KEY": "test-only",
        "MONGODB_URI": os.environ["TEST_MONGODB_URI"],
        "MONGODB_DATABASE": "recall_test_" + uuid4().hex,
    })
    with app.app_context():
        database = storage.mongo_database()
        storage.ensure_mongo_indexes(database)
    try:
        test_quiz_end_to_end_and_isolation(app, monkeypatch)
        assert app.test_client().get("/health").status_code == 200
    finally:
        database.client.drop_database(database.name)
        database.client.close()


def test_render_uses_source_questions_without_starting_transformer(app, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("QUIZ_ENABLE_TRANSFORMER", raising=False)

    def unexpected_inference(*_):
        pytest.fail("The Render fallback must not load the Transformer")

    monkeypatch.setattr(generation, "transformer_questions", unexpected_inference)
    client = app.test_client()
    assert register(client).status_code == 201
    response = request(client, "/quizzes/generate", "POST", data_for_generation(client))
    assert response.status_code == 201
    assert response.json["source_completions"] == 1


@pytest.mark.skipif(not os.getenv("TEST_MONGODB_URI"), reason="requires a disposable MongoDB database")
def test_migration_preserves_account_and_quiz_history(app, monkeypatch):
    from uuid import uuid4

    from quizsite import storage
    from quizsite.migrate_postgres import migrate
    from quizsite.models import db

    test_quiz_end_to_end_and_isolation(app, monkeypatch)
    target_app = create_app({
        "TESTING": True, "SECRET_KEY": "test-only",
        "MONGODB_URI": os.environ["TEST_MONGODB_URI"],
        "MONGODB_DATABASE": "recall_test_" + uuid4().hex,
    })
    with target_app.app_context():
        target = storage.mongo_database()
    try:
        with app.app_context(), db.engine.connect() as connection:
            expected = {"student": 2, "material": 1, "quiz": 1, "attempt": 1}
            assert migrate(connection, target) == expected
            assert migrate(connection, target) == expected
        client = target_app.test_client()
        assert request(client, "/auth/login", "POST", {
            "email": "learner@example.org", "password": "test-password-1",
        }).status_code == 200
        assert request(client, "/quizzes/1/result").json["percentage"] == 100
        assert request(client, "/dashboard").json["stats"]["answered"] == 1
        assert register(target_app.test_client(), "new@example.org").status_code == 201
        assert target.student.find_one({"email": "new@example.org"})["_id"] == 3
    finally:
        target.client.drop_database(target.name)
        target.client.close()
